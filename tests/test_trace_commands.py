"""Every command that answers questions saves a trace, and no private text gets into it."""
import asyncio
import shutil
import threading

import pytest
from test_api import call

from app import cli
from app.api import AskServer
from app.providers import FakeGenerator, ProviderError, build_generator, parse_config
from app.trace import INPUT_TOKENS, MODEL, PROVIDER, TraceStore, Tracing

MARKERS = {name: f"zz{name}zz" for name in ("question", "chunk", "reply", "key", "address", "error", "usage", "title")}
QUESTION = f"How long must my passport be valid? {MARKERS['question']}"
ALWAYS = "live_data: {message: Ask the operator., always: [seats left]}\n"
EVERY = ["ask", "serve", "mcp", "agent"]


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # so a config.yaml in the repo is not read
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "sources.yaml").write_text(f"sources:\n  - {{id: passport, title: {MARKERS['title']}, url: 'https://example.test/p', licence: OGL}}\n",
                                         encoding="utf-8")
    (folder / "settings.yaml").write_text(ALWAYS, encoding="utf-8")
    opener = lambda url: (f"Your passport must be valid for three months. {MARKERS['chunk']}".encode(), "text/plain")
    assert cli.main(["fetch", str(folder)], opener=opener) == 0
    assert cli.main(["ingest", str(folder), "--embedder", "hash"]) == 0
    return folder


@pytest.fixture
def ask(corpus, monkeypatch):
    """ask(command, question, generator) sends one question through that command and returns what it gave back."""
    def run(command, question=QUESTION, generator=None):
        out = {}
        extra = ["--embedder", "hash"]
        if command == "ask":
            out["code"] = cli.main(["ask", str(corpus), question, *extra], generator=generator)
        elif command == "serve":
            def serve_forever(server):
                client = threading.Thread(target=lambda: out.update(zip(("code", "body"), call(server.server_port, {"question": question}))))
                client.start()
                server.handle_request()
                client.join()
                raise KeyboardInterrupt
            monkeypatch.setattr(AskServer, "serve_forever", serve_forever)
            cli.main(["serve", str(corpus), "--port", "0", *extra], generator=generator)
        else:
            mcp = pytest.importorskip("mcp", reason="needs the mcp extra")
            shutil.copy(cli.Path(__file__).parents[1] / "travel" / "live.yaml", corpus)

            def use(server):
                async def go():
                    async with mcp.Client(server) as client:
                        return await client.call_tool("ask_documents", {"question": question})
                out["body"] = asyncio.run(go()).structured_content
            if command == "mcp":
                monkeypatch.setattr("mcp.server.MCPServer.run", use)
                cli.main(["mcp", str(corpus), *extra], generator=generator)
            else:  # the agent asks its questions through the same server
                monkeypatch.setattr("app.agent_run.run", lambda request, corpus, data, model, server, ask, **rest: use(server))
                cli.main(["agent", str(corpus), "Alba to Brisa", *extra], generator=generator)
        return out
    return run


def model(reply):
    """A real client for a server that sends this reply, or fails with it."""
    config = parse_config({
        "providers": {"here": {"base_url": f"http://127.0.0.1:1/{MARKERS['address']}/v1", "api_key_fallback": MARKERS["key"]}},
        "roles": {"generate": {"provider": "here", "model": "m", "reasoning_effort": "none"}}})

    def server(url, headers, payload):
        assert MARKERS["address"] in url and MARKERS["key"] in str(headers) and MARKERS["chunk"] in str(payload)
        if isinstance(reply, Exception):
            raise reply
        return {"choices": [{"message": {"content": reply}}], "usage": {"prompt_tokens": 7, "completion_tokens": MARKERS["usage"]}}
    return build_generator(config, transport=server)


def saved(corpus):
    """The traces of questions, in the order they were made."""
    store = TraceStore(cli.Path("data") / corpus.name / "traces.sqlite")
    with store._open() as db:
        ids = [row[0] for row in db.execute("SELECT trace_id FROM traces ORDER BY rowid")]
    db.close()
    return [trace for trace in map(store.read, ids) if "about" not in trace]


@pytest.mark.parametrize("command", EVERY)
def test_no_private_text_is_saved_whatever_the_outcome(corpus, ask, command):
    replies = {"answered": f"Three months {MARKERS['reply']} [1].", "not_covered": f"NOT_COVERED {MARKERS['reply']}",
               "rejected": MARKERS["reply"], "error": ProviderError(f"{MARKERS['error']} {MARKERS['address']}")}
    for reply in replies.values():
        ask(command, generator=model(reply))
    ask(command, f"Any seats left? {MARKERS['question']}", model("unused"))
    traces = saved(corpus)
    assert [trace["status"] for trace in traces] == [*replies, "live_data"]
    assert {trace["entry"] for trace in traces} == {command}
    files = b"".join(path.read_bytes() for path in (cli.Path("data") / corpus.name).glob("traces.sqlite*"))
    assert [name for name, marker in MARKERS.items() if marker.encode() in files] == []


def test_a_trace_says_what_answered_the_question(corpus, ask):
    ask("ask", generator=model("Three months [1]."))
    [trace] = saved(corpus)
    assert trace["question_characters"] == len(QUESTION) and trace[PROVIDER] == "here" and trace[MODEL] == "m"
    assert (trace["corpus"], trace["k"], trace["search"], trace["reasoning_effort"]) == ("demo", 10, "vector", "none")
    assert len(trace["prompt_sha256"]) == len(trace["settings_sha256"]) == 12 and trace["embedding_model"]
    [step] = [step for step in trace["steps"] if step["name"] == "generate"]
    assert step[INPUT_TOKENS] == 7
    assert [(chunk["source_id"], chunk["cited"]) for chunk in trace["chunks"]] == [("passport", True)]


def test_only_post_ask_returns_the_trace_id(corpus, ask):
    body = ask("serve", generator=FakeGenerator(["Three months [1]."]))["body"]
    assert body["trace_id"] == saved(corpus)[0]["trace_id"]
    assert "trace_id" not in ask("mcp", generator=FakeGenerator(["Three months [1]."]))["body"]


def test_the_agents_questions_carry_the_id_of_their_run(corpus, ask):
    ask("agent", generator=FakeGenerator(["Three months [1]."]))
    ask("ask", generator=FakeGenerator(["Three months [1]."]))
    agent, plain = saved(corpus)
    assert len(agent["run_id"]) == 32 and "run_id" not in plain


def test_tracing_can_be_turned_off(corpus, ask):
    cli.Path("config.yaml").write_text("tracing: {enabled: false}", encoding="utf-8")
    result = ask("serve", generator=FakeGenerator(["Three months [1]."]))
    assert (result["code"], result["body"]["status"], result["body"]["trace_id"]) == (200, "answered", None)
    assert not (cli.Path("data") / corpus.name / "traces.sqlite").exists()


@pytest.mark.parametrize("command", EVERY)
@pytest.mark.parametrize("enabled", ["true", "false"])
def test_old_traces_are_deleted_when_a_command_starts(corpus, monkeypatch, command, enabled):
    cli.Path("config.yaml").write_text(f"tracing: {{enabled: {enabled}, keep_days: 7}}", encoding="utf-8")
    path = cli.Path("data") / corpus.name / "traces.sqlite"
    eight_days_ago = TraceStore(path).now() - 8 * 86_400 * 10**9
    with Tracing(TraceStore(path, now=lambda: eight_days_ago)).question() as old:
        pass
    assert TraceStore(path).read(old.id)
    monkeypatch.setattr(AskServer, "serve_forever", lambda server: None)
    if command in ("mcp", "agent"):
        pytest.importorskip("mcp", reason="needs the mcp extra")
        shutil.copy(cli.Path(__file__).parents[1] / "travel" / "live.yaml", corpus)
        monkeypatch.setattr("mcp.server.MCPServer.run", lambda server: None)  # no question is asked
        monkeypatch.setattr("app.agent_run.run", lambda *args, **rest: 0)
    words = {"ask": ["Any seats left?"], "agent": ["Alba to Brisa"], "serve": ["--port", "0"]}.get(command, [])
    cli.main([command, str(corpus), *words, "--embedder", "hash"], generator=FakeGenerator())
    assert TraceStore(path).read(old.id) is None


def test_an_answer_does_not_depend_on_its_trace(corpus, ask, capsys):
    (cli.Path("data") / corpus.name / "traces.sqlite").mkdir()  # so that it cannot be opened
    assert ask("ask", generator=FakeGenerator(["Three months [1]."])) == {"code": 0}
    captured = capsys.readouterr()
    assert "Three months [1]." in captured.out and "trace was not saved" in captured.err and "trace" not in captured.out
