import pytest

from app.providers import (
    ConfigError,
    FakeGenerator,
    HashEmbedder,
    OpenAIEmbedder,
    OpenAIGenerator,
    ProviderError,
    ToolCall,
    build_generator,
    check_role,
    load_config,
    parse_config,
)

CONFIG = {
    "providers": {
        "local": {"base_url": "http://localhost:11434/v1/", "api_key_env": "TEST_LOCAL_KEY", "api_key_fallback": "ollama"},
        "hosted": {"base_url": "https://api.example.test", "api_key_env": "TEST_HOSTED_KEY"},
    },
    "roles": {
        "embed": {"provider": "local", "model": "embed-model"},
        "generate": {"provider": "local", "model": "gen-model"},
        "judge": {"provider": "hosted", "model": "judge-model"},
    },
    "chunking": {"size": 500, "overlap": 50},
}


def test_parse_config_builds_roles_and_strips_trailing_slash():
    config = parse_config(CONFIG)
    assert config.role("judge").profile.name == "hosted"
    assert config.role("embed").profile.base_url == "http://localhost:11434/v1"
    assert (config.chunk_size, config.chunk_overlap) == (500, 50)


def test_unknown_provider_or_role_is_a_config_error():
    with pytest.raises(ConfigError, match="unknown provider"):
        parse_config({"providers": {}, "roles": {"embed": {"provider": "nope", "model": "m"}}})
    with pytest.raises(ConfigError, match="unknown role"):
        parse_config({"providers": CONFIG["providers"], "roles": {"summarise": {"provider": "local", "model": "m"}}})


def test_missing_config_file_explains_the_fix(tmp_path):
    with pytest.raises(ConfigError, match="config.example.yaml"):
        load_config(tmp_path / "config.yaml")


def test_key_comes_from_environment_then_fallback(monkeypatch):
    config = parse_config(CONFIG)
    monkeypatch.delenv("TEST_LOCAL_KEY", raising=False)
    assert config.providers["local"].api_key() == "ollama"
    monkeypatch.setenv("TEST_LOCAL_KEY", "from-env")
    assert config.providers["local"].api_key() == "from-env"


def test_missing_key_without_fallback_names_the_variable(monkeypatch):
    monkeypatch.delenv("TEST_HOSTED_KEY", raising=False)
    config = parse_config(CONFIG)
    with pytest.raises(ConfigError, match="TEST_HOSTED_KEY"):
        check_role(config.role("judge"))


def test_check_role_probe_reports_unreachable_server():
    config = parse_config(CONFIG)

    def down(url, headers, payload):
        raise ProviderError("connection refused")

    with pytest.raises(ProviderError, match="not reachable"):
        check_role(config.role("embed"), probe=True, transport=down)
    assert "provider=local model=embed-model" in check_role(config.role("embed"))


def test_openai_embedder_batches_and_orders_by_index():
    config = parse_config(CONFIG)
    calls = []

    def transport(url, headers, payload):
        calls.append((url, headers["Authorization"], payload["input"]))
        data = [{"index": i, "embedding": [float(len(t)), 1.0]} for i, t in enumerate(payload["input"])]
        return {"data": list(reversed(data))}  # out of order on purpose

    embedder = OpenAIEmbedder(config.role("embed"), transport, batch_size=2)
    vectors = embedder.embed_documents(["a", "bb", "ccc"])
    assert vectors.shape == (3, 2)
    assert vectors[:, 0].tolist() == [1.0, 2.0, 3.0]
    assert [c[2] for c in calls] == [["a", "bb"], ["ccc"]]
    assert calls[0][0] == "http://localhost:11434/v1/embeddings"
    assert embedder.model_name == "embed-model"


def test_openai_embedder_rejects_wrong_count():
    config = parse_config(CONFIG)
    embedder = OpenAIEmbedder(config.role("embed"), lambda u, h, p: {"data": []})
    with pytest.raises(ProviderError, match="0 embeddings for 1 inputs"):
        embedder.embed_documents(["x"])


def test_openai_generator_returns_text_and_rejects_bad_shape():
    config = parse_config(CONFIG)
    ok = OpenAIGenerator(config.role("generate"), lambda u, h, p: {"choices": [{"message": {"content": "hi"}}]})
    assert ok.generate([{"role": "user", "content": "x"}]) == "hi"
    bad = OpenAIGenerator(config.role("generate"), lambda u, h, p: {"nope": 1})
    with pytest.raises(ProviderError, match="unexpected reply"):
        bad.generate([])


def test_hash_embedder_is_deterministic_normalised_and_prefers_shared_words():
    embedder = HashEmbedder()
    a, b, c = embedder.embed_documents(["train luggage limit", "luggage limit on the train", "passport validity rules"])
    assert embedder.embed_documents(["train luggage limit"])[0].tolist() == a.tolist()
    assert abs(float(a @ a) - 1.0) < 1e-5
    assert float(a @ b) > float(a @ c)


def test_hash_embedder_handles_empty_text():
    vectors = HashEmbedder().embed_documents([""])
    assert vectors.shape == (1, 256) and not vectors.any()


def test_fake_generator_scripts_replies_and_records_calls():
    fake = FakeGenerator(["first", "second"])
    assert [fake.generate([{"role": "user", "content": "q"}]) for _ in range(3)] == ["first", "second", "second"]
    assert len(fake.calls) == 3


def test_document_and_query_prefixes_are_sent_and_recorded_with_the_index():
    config = parse_config({
        "providers": {"local": {"base_url": "http://localhost:1/v1", "api_key_fallback": "x"}},
        "roles": {"embed": {"provider": "local", "model": "m", "document_prefix": "doc: ", "query_prefix": "query: "}},
    })
    sent = []

    def transport(url, headers, payload):
        sent.extend(payload["input"])
        return {"data": [{"index": i, "embedding": [1.0, 0.0]} for i in range(len(payload["input"]))]}

    embedder = OpenAIEmbedder(config.role("embed"), transport)
    assert embedder.embed_documents(["a", "b"]).shape == (2, 2)
    assert embedder.embed_query("c").shape == (2,)
    assert sent == ["doc: a", "doc: b", "query: c"]
    assert embedder.model_name == "m" and embedder.index_name != "m" and "doc: " in embedder.index_name


def test_add_headings_is_recorded_with_the_index_and_must_be_true_or_false():
    def embed_role(**extra):
        return parse_config({"providers": {"p": {"base_url": "http://p", "api_key_fallback": "x"}},
                             "roles": {"embed": {"provider": "p", "model": "m", **extra}}}).role("embed")

    plain, headed = OpenAIEmbedder(embed_role()), OpenAIEmbedder(embed_role(add_headings=True))
    assert not plain.add_headings and headed.add_headings and plain.index_name != headed.index_name
    with pytest.raises(ConfigError, match="add_headings"):
        embed_role(add_headings="yes please")


def test_hybrid_search_is_off_unless_set():
    assert parse_config({}).hybrid is False and parse_config({"search": {"hybrid": True}}).hybrid is True
    with pytest.raises(ConfigError, match="search: hybrid must be true or false"):
        parse_config({"search": {"hybrid": "on"}})


def _generate(reply, **role):
    config = parse_config({"providers": {"p": {"base_url": "http://p", "api_key_fallback": "x"}},
                           "roles": {"generate": {"provider": "p", "model": "m", **role}}})
    sent = []
    generator = build_generator(config, transport=lambda url, headers, payload: sent.append(payload) or reply)
    return generator.generate([{"role": "user", "content": "hi"}]), sent[0]


def test_reasoning_effort_is_sent_only_when_configured():
    reply = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}
    assert "reasoning_effort" not in _generate(reply)[1]
    assert _generate(reply, reasoning_effort="none")[1]["reasoning_effort"] == "none"


def test_a_reply_cut_off_by_the_token_limit_is_an_error():
    with pytest.raises(ProviderError, match="ran out of tokens"):
        _generate({"choices": [{"message": {"content": "Half an ans"}, "finish_reason": "length"}]})


def test_min_score_is_optional_and_must_be_a_number():
    def embed_role(**extra):
        return parse_config({"providers": {"p": {"base_url": "http://p"}},
                             "roles": {"embed": {"provider": "p", "model": "m", **extra}}}).role("embed")

    assert embed_role().min_score is None and embed_role(min_score=0).min_score == 0.0
    for bad in ("0.65", True):
        with pytest.raises(ConfigError, match="min_score must be a number"):
            embed_role(min_score=bad)


def test_the_generator_keeps_the_reported_token_counts():
    config = parse_config({"providers": {"p": {"base_url": "http://p", "api_key_fallback": "x"}},
                           "roles": {"generate": {"provider": "p", "model": "m"}}})
    reply = {"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 12}}
    generator = build_generator(config, transport=lambda url, headers, payload: reply)
    assert generator.last_usage is None
    generator.generate([{"role": "user", "content": "hi"}])
    assert generator.last_usage == {"total_tokens": 12}
    reply.clear()
    with pytest.raises(ProviderError):
        generator.generate([{"role": "user", "content": "hi"}])
    assert generator.last_usage is None


def _chooser(message, seen=None):
    def transport(url, headers, payload):
        if seen is not None:
            seen.append(payload)
        return {"choices": [{"message": message}], "usage": {"total_tokens": 5}}
    return OpenAIGenerator(parse_config(CONFIG).role("generate"), transport)


def test_choose_tools_sends_the_tools_and_reads_the_calls():
    seen, tools = [], [{"type": "function", "function": {"name": "look"}}]
    model = _chooser({"content": "My own words", "tool_calls": [
        {"id": "a", "function": {"name": "look", "arguments": '{"place": "Alba"}'}},
        {"function": {"name": "look", "arguments": "{broken"}},
        {"id": "c", "function": {"name": "look", "arguments": "[1]"}}]}, seen)
    assert model.choose_tools([{"role": "user", "content": "x"}], tools) == [
        ToolCall("a", "look", {"place": "Alba"}), ToolCall("", "look", None), ToolCall("c", "look", None)]
    assert seen[0]["tools"] == tools and seen[0]["model"] == "gen-model" and model.last_usage == {"total_tokens": 5}


@pytest.mark.parametrize("message", [{"content": "Done."}, {"content": None, "tool_calls": None}])
def test_choose_tools_returns_nothing_when_the_model_is_done(message):
    assert _chooser(message).choose_tools([], []) == []


@pytest.mark.parametrize("calls", [[{}], ["look"], [{"function": {"name": "look"}}]])
def test_choose_tools_rejects_a_malformed_call(calls):
    with pytest.raises(ProviderError, match="unexpected reply"):
        _chooser({"tool_calls": calls}).choose_tools([], [])


def _ollama(reply, seen=None, **role):
    config = parse_config({"providers": {"p": {"base_url": "http://p:1/v1", "api_key_fallback": "x", "api": "ollama"}},
                           "roles": {"generate": {"provider": "p", "model": "m", **role}}})

    def transport(url, headers, payload):
        if seen is not None:
            seen.append((url, payload))
        if isinstance(reply, Exception):
            raise reply
        return reply
    return build_generator(config, transport=transport)


def test_ollama_is_told_not_to_drop_the_start_of_a_prompt():
    seen = []
    generator = _ollama({"message": {"content": "ok"}, "done_reason": "stop", "prompt_eval_count": 9, "eval_count": 3}, seen,
                        reasoning_effort="none")
    messages = [{"role": "user", "content": "hi"}]
    assert generator.generate(messages) == "ok"
    assert generator.last_usage == {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}
    assert seen == [("http://p:1/api/chat", {"model": "m", "messages": messages, "stream": False, "think": False,
                                             "options": {"temperature": 0.0}, "truncate": False, "shift": False})]


def test_a_prompt_too_long_for_ollama_is_a_clear_error():
    too_long = ProviderError("HTTP 400: request (5436 tokens) exceeds the available context size (4096 tokens)")
    with pytest.raises(ProviderError, match="too long for m: use fewer chunks.*5436 tokens"):
        _ollama(too_long).generate([])
    with pytest.raises(ProviderError, match="^cannot reach"):  # other errors are passed on as they are
        _ollama(ProviderError("cannot reach it")).generate([])


@pytest.mark.parametrize("reply, message", [
    ({"message": {"content": "Half an ans"}, "done_reason": "length"}, "ran out of tokens"),
    ({"error": "no"}, "unexpected reply"),
])
def test_an_unfinished_or_odd_ollama_reply_is_an_error(reply, message):
    with pytest.raises(ProviderError, match=message):
        _ollama(reply).generate([])


def test_earlier_tool_calls_are_sent_in_the_form_ollama_expects():
    seen = []
    model = _ollama({"message": {"content": "", "tool_calls": [{"id": "b", "function": {"name": "look", "arguments": {"place": "Alba"}}}]},
                     "done_reason": "stop"}, seen)
    call = {"id": "a", "type": "function", "function": {"name": "look", "arguments": '{"place": "Faro"}'}}
    messages = [{"role": "assistant", "content": "", "tool_calls": [call]}, {"role": "tool", "tool_call_id": "a", "content": "{}"}]
    tools = [{"type": "function", "function": {"name": "look"}}]
    assert model.choose_tools(messages, tools) == [ToolCall("b", "look", {"place": "Alba"})]
    sent = seen[0][1]
    assert sent["tools"] == tools and sent["messages"][0]["tool_calls"][0]["function"]["arguments"] == {"place": "Faro"}
    assert sent["messages"][1]["tool_name"] == "look"
    assert call["function"]["arguments"] == '{"place": "Faro"}'  # the caller's messages are not changed


@pytest.mark.parametrize("messages", [
    [{"role": "tool", "tool_call_id": "a", "content": "{}"}],
    [{"role": "assistant", "tool_calls": [{"id": "a", "function": {"name": "look", "arguments": "not json"}}]}],
])
def test_a_broken_tool_history_is_a_clear_error(messages):
    with pytest.raises(ProviderError, match="cannot send the earlier tool calls"):
        _ollama({}).choose_tools(messages, [])


@pytest.mark.parametrize("address", ["http://p:1", "http://p:1/v1", "http://p:1/v1/"])
def test_ollama_is_found_with_or_without_v1_in_its_address(address):
    config = parse_config({"providers": {"p": {"base_url": address, "api_key_fallback": "x", "api": "ollama"}},
                           "roles": {"generate": {"provider": "p", "model": "m"}}})
    seen = []
    build_generator(config, transport=lambda url, *rest: seen.append(url) or {"message": {"content": "ok"}}).generate([])
    assert seen == ["http://p:1/api/chat"]


def test_ollama_without_the_setting_is_an_error_that_says_what_to_add():
    reply = {"system_fingerprint": "fp_ollama", "choices": [{"message": {"content": "ok"}}]}
    with pytest.raises(ProviderError, match="add 'api: ollama' to the provider 'p'"):
        _generate(reply)
    with pytest.raises(ConfigError, match="api must be one of openai, ollama"):
        parse_config({"providers": {"p": {"base_url": "http://p", "api": "olama"}}})


def test_a_failed_ollama_call_never_shows_an_earlier_calls_token_counts():
    replies = [{"message": {"content": "ok"}, "prompt_eval_count": 9, "eval_count": 3}, ProviderError("cannot reach it"),
               {"message": {"content": "Half"}, "done_reason": "length", "prompt_eval_count": 5, "eval_count": 2}]
    config = parse_config({"providers": {"p": {"base_url": "http://p", "api_key_fallback": "x", "api": "ollama"}},
                           "roles": {"generate": {"provider": "p", "model": "m"}}})

    def transport(url, headers, payload):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    generator = build_generator(config, transport=transport)
    generator.generate([])
    with pytest.raises(ProviderError, match="cannot reach"):
        generator.generate([])
    assert generator.last_usage is None
    with pytest.raises(ProviderError, match="ran out of tokens"):
        generator.generate([])
    assert generator.last_usage["total_tokens"] == 7  # its own counts, not the first call's 12


def test_tracing_is_on_for_30_days_unless_the_config_says_otherwise():
    settings = [parse_config({"tracing": section} if section else {}) for section in (None, {"enabled": False}, {"keep_days": 7})]
    assert [(config.tracing, config.keep_traces_days) for config in settings] == [(True, 30), (False, 30), (True, 7)]
    for section in ({"keep_days": 0}, {"keep_days": "30"}, {"enabled": "no"}):
        with pytest.raises(ConfigError, match="tracing: "):
            parse_config({"tracing": section})
