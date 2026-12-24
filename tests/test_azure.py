"""Azure OpenAI through the existing client. A stand-in follows Microsoft's documented rules; nothing here contacts Azure.

Checked against the v1 API documentation on 23 December 2026: see docs/azure.md.
"""
import json

import pytest

from app import providers
from app.cli import main
from app.providers import (
    ConfigError,
    ProviderError,
    build_embedder,
    build_generator,
    check_role,
    is_hosted,
    load_config,
    parse_config,
    require_local,
)

BASE = "https://sample.openai.azure.com/openai/v1"
CONFIG = f"""
providers:
  azure: {{api: azure, base_url: {BASE}/, api_key_env: TEST_AZURE_KEY}}
roles:
  embed: {{provider: azure, model: sample-embed}}
  generate: {{provider: azure, model: sample-reasoner, send_temperature: false}}
  judge: {{provider: azure, model: sample-chat}}
"""
MESSAGES = [{"role": "user", "content": "Hi"}]


class Azure:
    """Answers like the v1 API, and rejects what it rejects. Reply shapes follow the REST reference; the values are invented."""

    def __init__(self, reply="Fine [1].", finish_reason="stop"):
        self.reply, self.finish_reason, self.sent = reply, finish_reason, []

    def __call__(self, url, headers, payload):
        self.sent.append((url, payload))
        if headers.get("api-key") != "test-key" or "Authorization" in headers:
            raise ProviderError(f"{url} returned HTTP 401: Access denied due to invalid subscription key")
        path = url.removeprefix(BASE)
        if path == "/models" and payload is None:
            return {"object": "list", "data": [{"id": "sample-model", "object": "model"}]}
        if path == "/embeddings" and payload["model"] == "sample-embed" and len(payload["input"]) <= 2048:
            return {"object": "list", "model": "sample-model", "usage": {"prompt_tokens": 1, "total_tokens": 1},
                    "data": [{"object": "embedding", "index": i, "embedding": [1.0, 0.0]} for i in range(len(payload["input"]))]}
        if path == "/chat/completions" and payload["model"] in ("sample-reasoner", "sample-chat"):
            if payload["model"] == "sample-reasoner" and "temperature" in payload:
                raise ProviderError(f"{url} returned HTTP 400: Unsupported parameter: 'temperature'")
            return {"id": "chatcmpl-1", "object": "chat.completion", "created": 1, "model": "sample-model",
                    "prompt_filter_results": [{"prompt_index": 0, "content_filter_results": {}}],
                    "choices": [{"index": 0, "finish_reason": self.finish_reason, "content_filter_results": {},
                                 "message": {"role": "assistant", "content": self.reply, "refusal": None}}],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}}
        raise ProviderError(f"{url} returned HTTP 404: DeploymentNotFound")


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "test-key")


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    return path


@pytest.fixture
def azure(monkeypatch):
    server = Azure()
    monkeypatch.setattr(providers, "_urllib_transport", server)
    return server


def test_all_three_roles_work_with_the_documented_address_and_key_header(config, azure):
    loaded = load_config(config)
    assert build_embedder(loaded).embed_documents(["a", "b"]).shape == (2, 2)
    assert build_generator(loaded).reply(MESSAGES).usage["total_tokens"] == 9
    assert build_generator(loaded, "judge").generate(MESSAGES) == "Fine [1]."
    assert "provider=azure" in check_role(loaded.role("generate"), probe=True)
    assert [url for url, _ in azure.sent] == [f"{BASE}{path}" for path in (
        "/embeddings", "/chat/completions", "/chat/completions", "/models")]


def test_temperature_is_sent_unless_the_role_says_not_to(config, azure):
    loaded = load_config(config)
    build_generator(loaded).generate(MESSAGES)
    build_generator(loaded, "judge").generate(MESSAGES)
    assert ["temperature" in payload for _, payload in azure.sent] == [False, True]


def test_choosing_tools_also_leaves_the_temperature_out(config, azure):
    assert build_generator(load_config(config)).choose_tools(MESSAGES, []) == []


@pytest.mark.parametrize("reply, finish_reason, message", [
    ("", "content_filter", "content filter"), (None, "content_filter", "content filter"), (None, "stop", "unexpected reply shape"),
])
def test_a_filtered_or_empty_reply_is_a_clear_error(config, azure, reply, finish_reason, message):
    azure.reply, azure.finish_reason = reply, finish_reason
    with pytest.raises(ProviderError, match=message):
        build_generator(load_config(config)).generate(MESSAGES)


def test_a_missing_key_names_the_variable(config, azure, monkeypatch):
    monkeypatch.delenv("TEST_AZURE_KEY")
    with pytest.raises(ConfigError, match="TEST_AZURE_KEY"):
        build_generator(load_config(config)).generate(MESSAGES)
    assert azure.sent == []


@pytest.mark.parametrize("change", [
    {"base_url": "https://sample.openai.azure.com"}, {"base_url": "https://sample.openai.azure.com/openai/deployments/x"},
    {"base_url": f"{BASE}?api-version=preview"}, {"base_url": BASE.replace("https", "http")},
    {"api_key_env": None}, {"api_key_fallback": "a-key"},
])
def test_a_profile_that_cannot_work_or_holds_a_key_is_refused(change):
    profile = {"api": "azure", "base_url": BASE, "api_key_env": "TEST_AZURE_KEY", **change}
    with pytest.raises(ConfigError, match="provider 'azure'"):
        parse_config({"providers": {"azure": profile}})


def test_send_temperature_must_be_true_or_false():
    roles = {"generate": {"provider": "p", "model": "m", "send_temperature": 0}}
    with pytest.raises(ConfigError, match="send_temperature"):
        parse_config({"providers": {"p": {"base_url": "http://127.0.0.1/v1"}}, "roles": roles})


@pytest.mark.parametrize("address", [BASE, "https://127.0.0.1/openai/v1"])
def test_azure_always_counts_as_hosted(address):
    profile = {"api": "azure", "base_url": address, "api_key_env": "TEST_AZURE_KEY"}
    loaded = parse_config({"providers": {"azure": profile}, "roles": {role: {"provider": "azure", "model": "m"} for role in ("embed", "generate")}})
    assert is_hosted(build_embedder(loaded)) and is_hosted(build_generator(loaded))
    with pytest.raises(ConfigError, match="runs on this computer"):
        require_local(loaded.role("generate"))


def test_the_agent_refuses_azure_before_contacting_it(config, azure, tmp_path, capsys):
    pytest.importorskip("mcp.server", reason="needs the mcp extra")
    args = ["agent", "travel", "Madrid to Seville", "--config", str(config), "--data-root", str(tmp_path)]
    assert main(args) == 1
    assert "runs on this computer" in capsys.readouterr().err and azure.sent == []


@pytest.mark.parametrize("restricted", [False, True])
def test_a_small_corpus_is_ingested_and_answered_without_sending_restricted_text(config, azure, tmp_path, capsys, restricted):
    """The whole path on an invented corpus: ingest embeds with Azure, then ask embeds the question and writes the answer."""
    corpus, data = tmp_path / "demo", str(tmp_path / "data")
    corpus.mkdir()
    entries = ["{id: visa, title: V, url: 'https://example.test/visa', licence: OGL}"]
    if restricted:
        entries.append("{id: trains, title: T, url: 'https://example.test/trains', licence: None stated, local_only: true}")
    (corpus / "sources.yaml").write_text("sources:\n" + "".join(f"  - {entry}\n" for entry in entries), encoding="utf-8")
    pages = {"visa": b"A visa lasts ninety days.", "trains": b"RESTRICTED three suitcases."}
    assert main(["fetch", str(corpus), "--data-root", data], opener=lambda url: (pages[url.rsplit("/", 1)[1]], "text/plain")) == 0

    shared = ["--data-root", data, "--config", str(config)]
    assert main(["ingest", str(corpus), *shared]) == (1 if restricted else 0)
    assert main(["ask", str(corpus), "How long does a visa last?", *shared]) == 0
    assert "Fine [1]." in capsys.readouterr().out
    sent = json.dumps(azure.sent)
    assert "ninety days" in sent and "RESTRICTED" not in sent
