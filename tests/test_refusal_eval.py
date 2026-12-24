import json

import pytest

from app.answer import ANSWERED, LIVE_DATA, NOT_COVERED, REJECTED, Answer
from app.cli import main as app_main
from app.providers import FakeGenerator
from app.rag import RetrievedChunk
from app.trace import ALLOWED, REFUSED, WARNED, TraceStore, Tracing
from evals.__main__ import _refusal_details, main
from evals.refusal import ANSWER, REFUSE, RefusalResult, summarise
from evals.trace_check import differences, outcome


def result(expected, status, model="m", tokens=100):
    return RefusalResult("1", "?", True, expected, Answer(status, "", model), 2.0, tokens if model else None)


def test_both_kinds_of_mistake_are_counted():
    summary = summarise([
        result(REFUSE, LIVE_DATA, model=""), result(REFUSE, NOT_COVERED), result(REFUSE, ANSWERED), result(REFUSE, REJECTED),
        result(ANSWER, ANSWERED), result(ANSWER, NOT_COVERED), result(ANSWER, REJECTED),
    ])
    counts = {key: (summary[key]["count"], summary[key]["total"]) for key in ("refusal_recall", "refusal_precision", "false_refusals")}
    assert counts == {"refusal_recall": (2, 4), "refusal_precision": (2, 3), "false_refusals": (1, 3)}
    assert summary["rejected"] == 2 and summary["model_calls"] == 6
    assert summary["mean_seconds_per_model_call"] == 2.0 and summary["total_tokens"] == 600


def test_refusing_everything_scores_badly_and_empty_groups_have_no_interval():
    refuse_all = summarise([result(REFUSE, NOT_COVERED), result(ANSWER, NOT_COVERED), result(ANSWER, NOT_COVERED)])
    assert refuse_all["refusal_recall"]["count"] == 1 and refuse_all["false_refusals"]["count"] == 2
    answered = summarise([result(ANSWER, ANSWERED)])
    assert answered["refusal_recall"] == {"count": 0, "total": 0, "interval": None}


def test_outcome_says_which_step_refused():
    assert result(REFUSE, NOT_COVERED, model="").outcome == "not covered (relevance)"
    assert result(REFUSE, NOT_COVERED).outcome == "not covered (model)"
    assert result(REFUSE, LIVE_DATA, model="").outcome == "live data"
    assert not result(ANSWER, REJECTED).correct and not result(REFUSE, REJECTED).correct


def test_best_score_is_the_highest_score_wherever_its_chunk_is():
    # answer_question moves community chunks to the end, so the best one can be last
    chunks = [RetrievedChunk(rank=rank, score=score, source_id=f"s{rank}", chunk_index=0, text="", start=0, end=0,
                             title="", url="", licence="", retrieved_on="", content_sha256="")
              for rank, score in ((2, 0.2), (3, 0.5), (1, 0.9))]
    answered = RefusalResult("1", "?", True, ANSWER, Answer(ANSWERED, "", "m", chunks=chunks), 2.0, 100)
    assert _refusal_details(answered)["best_score"] == 0.9


GOLDEN = (
    "id,question,answerable,verified,held_out,expected_snippet\n"
    "1,How many suitcases on the train?,yes,yes,,luggage: three suitcases\n"
    "2,Any seats left?,no,yes,,\n"
    "3,Can I bring a dog?,no,no,,\n"
    "4,Lost suitcase?,unclear,yes,,\n"
    "5,Held-out suitcases?,yes,yes,yes,luggage: three suitcases\n"
)


@pytest.fixture
def run(tmp_path):
    corpus, data, output = tmp_path / "demo", str(tmp_path / "data"), tmp_path / "output"
    corpus.mkdir()
    (corpus / "sources.yaml").write_text("sources:\n  - {id: luggage, title: L, url: 'https://example.test/l', licence: L}\n", encoding="utf-8")
    (corpus / "settings.yaml").write_text("live_data: {message: Ask the operator., always: [seats left]}\n", encoding="utf-8")
    (corpus / "golden.csv").write_text(GOLDEN, encoding="utf-8")
    opener = lambda url: (b"Each passenger may carry three suitcases on the train.", "text/plain")
    for command in (["fetch"], ["snapshot"], ["ingest", "--embedder", "hash"]):
        assert app_main([command[0], str(corpus), "--data-root", data, *command[1:]], opener=opener) == 0

    def evals(generator, *extra):
        code = main([str(corpus), "refusal", "--data-root", data, "--output", str(output), "--embedder", "hash", *extra], generator)
        return code, [json.loads(p.read_text(encoding="utf-8")) for p in sorted(output.rglob("refusal-*.json"))]

    return evals


def test_only_verified_clear_development_questions_are_asked(run, capsys):
    generator = FakeGenerator(["Three [1]."])
    code, (saved,) = run(generator)
    assert code == 0 and [(r["id"], r["outcome"]) for r in saved["results"]] == [("1", "answered"), ("2", "live data")]
    assert len(generator.calls) == 1 and saved["unverified_skipped"] == 1
    assert saved["refusal_recall"]["count"] == 1 and saved["false_refusals"]["count"] == 0
    assert saved["generation_model"] == "fake-model" and saved["k"] == 10 and len(saved["prompt_sha256"]) == 12
    assert len(saved["settings_sha256"]) == 12
    assert saved["publishable"] is False and "DEBUG RUN" in capsys.readouterr().out


def test_wrong_outcomes_are_marked(run, capsys):
    code, (saved,) = run(FakeGenerator(["NOT_COVERED", "Yes [1]."]), "--include-unverified", "-k", "1")
    assert code == 0 and [r["correct"] for r in saved["results"]] == [False, True, False]
    out = capsys.readouterr().out
    assert "Q1: should answer, not covered (model)   <-- wrong" in out and "Q3: should refuse, answered   <-- wrong" in out


def test_the_refusal_eval_takes_one_k(run):
    with pytest.raises(SystemExit):
        run(FakeGenerator(), "-k", "5", "10")


@pytest.mark.parametrize("generator, outcomes", [
    (FakeGenerator(["Three [1]."]), ["answered", "live data"]), (FakeGenerator(["NOT_COVERED"]), ["not covered (model)", "live data"]),
    (FakeGenerator(["Three."]), ["rejected", "live data"])])
def test_each_trace_says_the_same_as_the_eval(run, tmp_path, capsys, generator, outcomes):
    code, (saved,) = run(generator)
    assert code == 0 and [r["outcome"] for r in saved["results"]] == outcomes and saved["traces_agree"] == 2
    assert "traces that say the same as this eval: 2 of 2" in capsys.readouterr().out
    [path] = (tmp_path / "output").rglob("*.traces.sqlite")
    traces, total = TraceStore(path).recent(9)
    assert total == 2 and [(trace["golden_id"], trace["entry"]) for trace in traces] == [("2", "eval"), ("1", "eval")]
    assert not list((tmp_path / "data").rglob("traces.sqlite"))  # not among the owner's own questions
    assert b"suitcases" not in path.read_bytes()


def test_a_disagreement_is_counted_and_printed(run, capsys, monkeypatch):
    monkeypatch.setattr("evals.trace_check.outcome", lambda trace: "blocked" if trace["golden_id"] == "1" else "live data")
    code, (saved,) = run(FakeGenerator(["Three [1]."]))
    out = capsys.readouterr().out
    assert code == 0 and saved["traces_agree"] == 1 and "traces that say the same as this eval: 1 of 2" in out
    assert "Q1: the eval says answered, the trace says blocked" in out


def trace_of(store, *decisions, golden_id="1"):
    with Tracing(store).question(golden_id=golden_id) as trace:
        for check, decision in decisions:
            trace.guardrail(check, decision, "x")
        trace.set(status="answered")  # must not be believed


def test_a_trace_that_disagrees_or_is_missing_is_reported(tmp_path):
    store = TraceStore(tmp_path / "t.sqlite")
    asked = [result(ANSWER, ANSWERED)]
    assert differences(store, asked) == ["Q1: 0 traces instead of 1"]
    trace_of(store, ("live_data", ALLOWED), ("relevance", REFUSED))
    assert differences(store, asked) == ["Q1: the eval says answered, the trace says not covered (relevance)"]
    assert differences(store, [result(REFUSE, NOT_COVERED, model="")]) == []
    trace_of(store, ("citations", ALLOWED))
    assert differences(store, asked) == ["Q1: 2 traces instead of 1"]


@pytest.mark.parametrize("decisions, expected", [
    ([], "unknown: no check was recorded"),
    ([("hosted_model", REFUSED)], "blocked"), ([("citations", ALLOWED), ("community_warning", WARNED)], "answered"),
    ([("live_data", ALLOWED)], "unknown: no check stopped it, and the last one did not run")])
def test_the_outcome_comes_from_the_decisions_alone(tmp_path, decisions, expected):
    store = TraceStore(tmp_path / "t.sqlite")
    trace_of(store, *decisions)
    assert outcome(store.recent(1)[0][0]) == expected
