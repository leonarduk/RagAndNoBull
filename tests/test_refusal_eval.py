import json

import pytest

from app.answer import ANSWERED, LIVE_DATA, NOT_COVERED, REJECTED, Answer
from app.cli import main as app_main
from app.providers import FakeGenerator
from evals.__main__ import main
from evals.refusal import ANSWER, REFUSE, RefusalResult, summarise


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
