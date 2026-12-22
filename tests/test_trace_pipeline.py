"""What each kind of answer or refusal leaves in its trace."""
import threading

import pytest

from app.answer import answer_question
from app.live_data import LiveDataRules
from app.providers import FakeGenerator, HashEmbedder, ProviderError, Reply, build_generator, parse_config
from app.store import NewChunk, SQLiteStore
from app.trace import ERROR_TYPE, INPUT_TOKENS, OUTPUT_TOKENS, TraceStore, Tracing, record_tokens

SOURCE = {"title": "T", "url": "u", "licence": "L", "retrieved_on": "2030-01-01", "start": 5, "end": 9}
SEARCHED = ["live_data", "embed", "search", "relevance"]
ASKED = [*SEARCHED, "hosted_model", "generate", "citations"]


class Counting(FakeGenerator):
    def reply(self, messages, temperature=0.0):
        return Reply(self.generate(messages), {"prompt_tokens": 20, "completion_tokens": 3, "note": "MARKER"})


class Hosted(FakeGenerator):
    hosted = True


class Reversed:
    model_name, candidates = "fake-reranker", 20

    def score(self, question, texts):
        return list(range(len(texts)))


def broken(messages):
    raise ProviderError("MARKER in the server's reply")


@pytest.fixture
def ask(tmp_path):
    """ask(question, generator, **options) returns the saved trace, whether or not there was an answer."""
    embedder = HashEmbedder()
    index = SQLiteStore(":memory:", embedder.index_name)
    index.add_chunks([NewChunk(name, 0, text, embedder.embed_query(text), {**SOURCE, "content_sha256": f"sha-{name}"})
                      for name, text in (("s1", "passport rules"), ("s2", "passport photo"), ("s3", "luggage"))])
    traces = TraceStore(tmp_path / "traces.sqlite")

    def run(question="passport rules", generator=None, min_score=0.1, **options):
        rules = LiveDataRules("Ask the operator.", always=("seats left",))
        try:
            with Tracing(traces).question() as trace:
                trace.finish(answer_question(question, index, embedder, generator or FakeGenerator(["Three months [2]."]), 2, rules,
                                             min_score, trace=trace, **options))
        except ProviderError:
            pass
        assert b"MARKER" not in traces.path.read_bytes()
        return traces.read(trace.id)

    yield run
    index.close()


def names(trace):
    return [step["name"] for step in trace["steps"]]


@pytest.mark.parametrize("options, status, steps, chunks", [
    ({}, "answered", ASKED, 2),
    ({"question": "Any seats left?"}, "live_data", ["live_data"], 0),
    ({"min_score": 1.1}, "not_covered", SEARCHED, 2),
    ({"generator": FakeGenerator(["NOT_COVERED"])}, "not_covered", ASKED, 2),
    ({"generator": Hosted()}, "blocked", ASKED[:-2], 2),
    ({"generator": FakeGenerator(["No citation."])}, "rejected", ASKED, 2),
    ({"generator": FakeGenerator(broken)}, "error", ASKED[:-1], 2),
], ids=["answered", "live data", "cut-off", "model says not covered", "blocked", "rejected", "error"])
def test_each_outcome_leaves_its_own_steps(ask, options, status, steps, chunks):
    trace = ask(**options)
    assert (trace["status"], names(trace), len(trace["chunks"])) == (status, steps, chunks)
    assert [step["status"] for step in trace["steps"]] == ["ok"] * (len(steps) - 1) + ["error" if status == "error" else "ok"]
    assert trace.get(ERROR_TYPE) == ("ProviderError" if status == "error" else None)


def test_chunks_are_listed_in_the_order_the_model_saw_with_what_it_cited(ask):
    trace = ask(community={"s1"})
    assert [(chunk["source_id"], chunk["rank"], chunk["cited"]) for chunk in trace["chunks"]] == [("s2", 2, False), ("s1", 1, True)]
    first = trace["chunks"][1]
    assert (first["start"], first["end"], first["content_sha256"]) == (5, 9, "sha-s1") and first["score"] == pytest.approx(1)


def test_reranking_and_missing_checks_show_in_the_steps(ask):
    trace = ask(reranker=Reversed(), hybrid=True)
    assert names(trace) == [*SEARCHED, "rerank", *ASKED[4:]] and trace["chunks"][0]["source_id"] == "s3"
    assert "relevance" not in names(ask(min_score=None))


def test_token_counts_are_on_the_generate_step(ask):
    [step] = [step for step in ask(generator=Counting(["Yes [1]."]))["steps"] if step["name"] == "generate"]
    assert (step[INPUT_TOKENS], step[OUTPUT_TOKENS]) == (20, 3)
    assert not any(INPUT_TOKENS in step for step in ask()["steps"])  # the server reported none


@pytest.mark.parametrize("api", ["openai", "ollama"])
def test_overlapping_requests_each_get_their_own_token_counts(tmp_path, api):
    traces = TraceStore(tmp_path / "traces.sqlite", timeout=30)
    tracing = Tracing(traces)
    config = parse_config({"providers": {"p": {"base_url": "http://127.0.0.1:1/v1", "api_key_fallback": "x", "api": api}},
                           "roles": {"generate": {"provider": "p", "model": "m"}}})
    all_answered, replies = threading.Barrier(8), {}

    def server(url, headers, payload):
        number = int(payload["messages"][0]["content"])
        if api == "ollama":
            return {"message": {"content": str(number)}, "prompt_eval_count": number, "eval_count": 1}
        return {"choices": [{"message": {"content": str(number)}}], "usage": {"prompt_tokens": number, "completion_tokens": 1}}

    class Overlapping(type(build_generator(config))):
        def generate(self, messages, temperature=0.0):
            text = super().generate(messages, temperature)
            all_answered.wait(10)  # every request has set its counts before any of them reads its own
            return text

    generator = Overlapping(config.role("generate"), server)

    def run(number):
        with tracing.question(k=number) as trace, trace.step("generate") as step:
            reply = generator.reply([{"role": "user", "content": str(number)}])
            record_tokens(step, reply.usage)
        [saved] = traces.read(trace.id)["steps"]
        replies[number] = reply.text, saved[INPUT_TOKENS], saved[OUTPUT_TOKENS]

    threads = [threading.Thread(target=run, args=(number,)) for number in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert replies == {n: (str(n), n, 1) for n in range(8)}
