"""Text from a source marked local_only must never reach a model on another computer.

These tests use the real clients with a transport that records every request, so they check what would leave the machine.
"""
import json

import pytest

from app.answer import ANSWERED, BLOCKED, LIVE_DATA, NOT_COVERED, REJECTED, Answer, answer_question
from app.cli import main as app_main
from app.ingest import ingest_corpus
from app.providers import (
    FakeGenerator,
    HashEmbedder,
    OpenAIEmbedder,
    OpenAIGenerator,
    Profile,
    RoleAssignment,
    _urllib_transport,
    is_hosted,
    on_this_computer,
)
from app.rag import RetrievedChunk
from app.sources import SourceError, load_sources, shareable_ids
from app.store import SQLiteStore
from evals.__main__ import main as evals_main
from evals.answers import expected_sources, judge_answer
from evals.compare import compare
from evals.refusal import ANSWER, REFUSE, RefusalResult

HOSTED, LOCAL = "https://api.example.test", "http://127.0.0.1:11434/v1"
SECRET = "RESTRICTED"
PAGES = {"trains": f"{SECRET} rule: three suitcases on the train.", "visa": "A visa lasts ninety days in Spain."}
GOLDEN = ("id,question,answerable,verified,held_out,expected_source,expected_snippet,expected_answer_notes\n"
          f"1,How many suitcases on the train?,yes,yes,,trains,trains: three suitcases,{SECRET} three\n"
          "2,How long is a visa for Spain?,yes,yes,,visa,visa: ninety days,Ninety days\n"
          f"3,Is a visa for Spain ninety days?,yes,yes,,visa; trains,visa: ninety days,Yes and {SECRET}\n")


class Network:
    """Stands in for the network: answers like a server and keeps every request."""

    def __init__(self, reply="Fine [1]."):
        self.reply, self.sent = reply, []

    def __call__(self, url, headers, payload):
        self.sent.append(json.dumps([url, payload]))
        if url.endswith("/embeddings"):
            return {"data": [{"index": i, "embedding": [1.0, 0.0]} for i in range(len(payload["input"]))]}
        text = self.reply(payload) if callable(self.reply) else self.reply
        return {"choices": [{"message": {"content": text}}], "usage": {}}

    @property
    def leaked(self):
        return any(SECRET in request for request in self.sent)


def role(url, model="m"):
    return RoleAssignment("generate", Profile("p", url, api_key_fallback="k"), model)


def judge_reply(payload):
    if payload["messages"][0]["content"].startswith("You grade"):
        return '{"reason": "r", "verdict": "correct", "relevant": true}'
    return '{"claims": [{"claim": "c", "supported": true, "citation": true}]}'


@pytest.fixture
def corpus(tmp_path):
    folder, data = tmp_path / "demo", str(tmp_path / "data")
    folder.mkdir()
    (folder / "sources.yaml").write_text(
        "sources:\n  - {id: trains, title: T, url: 'https://example.test/trains', licence: None stated, local_only: true}\n"
        "  - {id: visa, title: V, url: 'https://example.test/visa', licence: OGL}\n", encoding="utf-8")
    (folder / "golden.csv").write_text(GOLDEN, encoding="utf-8")
    opener = lambda url: (PAGES[url.rsplit("/", 1)[1]].encode(), "text/plain")
    for command in (["fetch"], ["snapshot"], ["ingest", "--embedder", "hash"]):
        assert app_main([command[0], str(folder), "--data-root", data, *command[1:]], opener=opener) == 0
    return folder


def run_answers(corpus, tmp_path, generator, judge, name):
    output = tmp_path / name
    args = [str(corpus), "answers", "-k", "1", "--data-root", str(tmp_path / "data"), "--output", str(output), "--embedder", "hash"]
    assert evals_main(args, generator, judge) == 0
    (saved,) = output.rglob("answers-*.json")
    return json.loads(saved.read_text(encoding="utf-8"))


@pytest.mark.parametrize("url, here", [
    (LOCAL, True), ("http://localhost:1234/v1", True), ("http://[::1]:11434/v1", True),
    (HOSTED, False), ("http://192.168.1.20:11434/v1", False), ("http://0.0.0.0:11434", False), ("http://my-pc:11434", False),
    ("https://localhost.example.test", False), ("http://127.0.0.1@example.test/v1", False), ("127.0.0.1:11434", False), ("", False),
])
def test_only_a_certain_local_address_counts_as_local(url, here):
    assert on_this_computer(url) is here
    assert is_hosted(OpenAIGenerator(role(url))) is not here


def test_an_unclear_client_counts_as_hosted():
    assert is_hosted(object()) and not is_hosted(FakeGenerator()) and not is_hosted(HashEmbedder())
    assert is_hosted(OpenAIGenerator(role(LOCAL, "big:120b-cloud"))) and is_hosted(OpenAIGenerator(role(LOCAL, "big:cloud")))


def test_calls_to_this_computer_ignore_proxies(monkeypatch):
    used = []

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self): return b"{}"

    class Opener:
        def open(self, request, timeout): return Reply()

    monkeypatch.setattr("urllib.request.build_opener", lambda *handlers: used.append(handlers) or Opener())
    _urllib_transport(f"{LOCAL}/models", {}, None)
    _urllib_transport(f"{HOSTED}/models", {}, None)
    assert [getattr(handler, "proxies", None) for handler in used[0]] == [{}] and used[1] == ()


def test_a_hosted_judge_never_gets_local_only_text(corpus, tmp_path, capsys):
    network = Network(judge_reply)
    generator = FakeGenerator(lambda messages: f"{SECRET} three [1]." if SECRET in messages[1]["content"] else "Ninety [1].")
    saved = run_answers(corpus, tmp_path, generator, OpenAIGenerator(role(HOSTED), network), "hosted")
    assert len(network.sent) == 2 and not network.leaked  # only question 2, checked twice
    # Question 3 found only the open page, but its notes draw on the restricted one.
    assert [(r["id"], r["withheld"], r["correct"]) for r in saved["results"]] == [
        ("1", ["trains"], None), ("2", [], True), ("3", ["trains"], None)]
    assert saved["withheld"] == 2 and all(saved[key]["total"] == 1 for key in ("correct", "relevant", "supported", "cited"))
    assert "2 questions not sent to the hosted judge" in capsys.readouterr().out

    network = Network(judge_reply)
    before = run_answers(corpus, tmp_path, generator, OpenAIGenerator(role(LOCAL), network), "local")
    assert before["withheld"] == 0 and before["correct"]["total"] == 3 and network.leaked  # a local judge gets everything
    result = compare(before, saved)
    assert (result["questions"], result["worse"], result["left_out"]) == (1, [], ["1", "3"])


def test_a_refused_local_only_question_is_left_out_too(corpus, tmp_path):
    network = Network(judge_reply)
    saved = run_answers(corpus, tmp_path, FakeGenerator(["NOT_COVERED"]), OpenAIGenerator(role(HOSTED), network), "refused")
    assert network.sent == [] and saved["withheld"] == 2
    assert saved["not_answered"] == saved["correct"]["total"] == 1  # only question 2 counts as wrongly refused


@pytest.mark.parametrize("status", [BLOCKED, LIVE_DATA, NOT_COVERED, REJECTED])
@pytest.mark.parametrize("expected", [ANSWER, REFUSE])
def test_a_question_without_an_answer_is_never_sent_to_the_judge(expected, status):
    chunk = RetrievedChunk(1, 0.9, "trains", 0, SECRET, 0, 9, "T", "u", "L", "2030-01-01", "x")
    asked = RefusalResult("1", "?", True, expected, Answer(status, "", "", chunks=[chunk]), 1.0, None)
    network = Network(judge_reply)
    result = judge_answer(asked, SECRET, set(), lambda: OpenAIGenerator(role(HOSTED), network), {"visa"}, {"trains"})
    assert network.sent == [] and result.verdict is None and result.claims is None
    assert result.withheld == (["trains"] if expected == ANSWER and status != BLOCKED else [])


def test_a_hosted_generator_never_gets_local_only_text(corpus, tmp_path, capsys):
    network = Network()
    generator = OpenAIGenerator(role(HOSTED), network)
    common = ["--data-root", str(tmp_path / "data"), "--embedder", "hash", "-k", "1"]
    assert app_main(["ask", str(corpus), "How many suitcases on the train?", *common], generator=generator) == 1
    error = capsys.readouterr().err
    assert "use a local model" in error and SECRET not in error and network.sent == []
    assert app_main(["ask", str(corpus), "How long is a visa for Spain?", *common], generator=generator) == 0
    assert len(network.sent) == 1 and not network.leaked

    saved = run_answers(corpus, tmp_path, generator, FakeGenerator(judge_reply_list()), "generator")
    assert not network.leaked and saved["blocked"] == 1
    assert saved["results"][0]["outcome"] == "blocked" and saved["results"][0]["correct"] is None
    assert saved["correct"]["total"] == saved["false_refusals"]["total"] == 2 and saved["not_answered"] == 0


def judge_reply_list():
    return lambda messages: judge_reply({"messages": messages})


def test_a_hosted_embedder_never_gets_local_only_text(corpus, tmp_path):
    network = Network()
    embedder = OpenAIEmbedder(role(HOSTED), network)
    store = SQLiteStore(":memory:", embedder.index_name)
    report = ingest_corpus(corpus, store, embedder, data_root=tmp_path / "data")
    store.close()
    assert list(report.ingested) == ["visa"] and "local_only" in report.failed["trains"]
    assert len(network.sent) == 1 and not network.leaked


def test_forgetting_to_say_what_may_leave_blocks_everything(corpus, tmp_path):
    embedder, network = HashEmbedder(), Network()
    store = SQLiteStore(":memory:", embedder.index_name)
    ingest_corpus(corpus, store, embedder, data_root=tmp_path / "data")
    assert answer_question("visa for Spain", store, embedder, OpenAIGenerator(role(HOSTED), network), k=1).status == BLOCKED
    assert network.sent == []
    assert answer_question("visa for Spain", store, embedder, OpenAIGenerator(role(LOCAL), network), k=1).status == ANSWERED
    store.close()


def test_the_mark_is_read_strictly(corpus):
    assert shareable_ids(corpus) == {"visa"}
    path = corpus / "sources.yaml"
    for value in ("'false'", "", "yes please"):
        path.write_text(f"sources:\n  - id: a\n    title: A\n    url: u\n    licence: L\n    local_only: {value}\n", encoding="utf-8")
        with pytest.raises(SourceError, match="local_only must be true or false"):
            load_sources(path)


def test_a_bad_mark_is_a_clear_error_on_the_command_line(corpus, tmp_path, capsys):
    path = corpus / "sources.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("local_only: true", "local_only: maybe"), encoding="utf-8")
    common = ["--data-root", str(tmp_path / "data"), "--embedder", "hash"]
    assert app_main(["ask", str(corpus), "?", *common], generator=FakeGenerator()) == 1
    assert evals_main([str(corpus), "answers", *common], FakeGenerator(), FakeGenerator()) == 1
    assert capsys.readouterr().err.count("local_only must be true or false") == 2


def test_every_source_behind_the_notes_counts():
    assert expected_sources({"expected_source": "a: part; b", "expected_snippet": "c: text || d: @1-2 sha256:0123456789ab"}) == set("abcd")
    assert expected_sources({"expected_source": "none"}) == set()
