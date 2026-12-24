import json

import pytest

from app.answer import ANSWERED, NOT_COVERED, Answer
from app.cli import main as app_main
from app.providers import FakeGenerator
from evals.__main__ import main
from evals.answers import (
    CORRECT,
    PARTLY,
    WRONG,
    AnswerResult,
    JudgeError,
    correctness_prompt,
    judge_answer,
    read_correctness,
    read_support,
    summarise,
)
from evals.common import EvalError
from evals.refusal import ANSWER, REFUSE, RefusalResult


def asked(expected=ANSWER, status=ANSWERED):
    return RefusalResult("1", "How many?", True, expected, Answer(status, "Three [1].", "m"), 1.0, 10)


def grade(verdict="correct", relevant=True):
    return json.dumps({"reason": "r", "verdict": verdict, "relevant": relevant})


def support(*claims):
    return json.dumps({"claims": [{"claim": "c", "supported": s, "citation": c} for s, c in claims]})


def test_judge_replies_are_read_strictly():
    assert read_correctness(f"```json\n{grade()}\n```") == (CORRECT, True, "r")
    assert len(read_support(support((True, True), (False, False)))) == 2
    for bad in (None, "   ", "correct", '{"verdict": "fine", "relevant": true}', '{"verdict": "correct"}', '{"verdict": '):
        with pytest.raises(JudgeError):
            read_correctness(bad)
    for bad in ('{"claims": []}', "{}", '{"claims": [{"supported": "yes", "citation": true}]}'):
        with pytest.raises(JudgeError):
            read_support(bad)


def test_the_two_checks_see_only_what_they_should():
    judge = FakeGenerator([grade(), support((True, False))])
    result = judge_answer(asked(), "NOTES", set(), lambda: judge)
    first, second = (call[1]["content"] for call in judge.calls)
    assert "NOTES" in first and "Sources:" not in first
    assert "NOTES" not in second and "Sources:" in second
    assert result.correct and result.supported is True and result.cited is False


def test_the_judge_is_told_the_subject_of_the_corpus(tmp_path):
    first_line = lambda: correctness_prompt(tmp_path).splitlines()[0]
    assert first_line() == "You grade answers to questions."
    settings = tmp_path / "settings.yaml"
    settings.write_text("live_data: {message: Look}\n", encoding="utf-8")
    assert first_line() == "You grade answers to questions."
    settings.write_text("subject: bread baking\n", encoding="utf-8")
    assert first_line() == "You grade answers to questions about bread baking."
    for bad in ("subject: ''", "subject: [a, b]", 'subject: "one\\ntwo"'):
        settings.write_text(bad + "\n", encoding="utf-8")
        with pytest.raises(EvalError, match="subject must be"):
            correctness_prompt(tmp_path)
    settings.write_text("- a list\n", encoding="utf-8")
    with pytest.raises(EvalError, match="must hold named settings"):
        correctness_prompt(tmp_path)


def test_a_bad_judge_reply_is_tried_once_more_then_reported():
    assert judge_answer(asked(), "", set(), lambda: FakeGenerator(["", grade(), support((True, True))])).failures == []
    result = judge_answer(asked(), "", set(), lambda: FakeGenerator(["nonsense"]))
    assert result.verdict is None and result.claims is None and len(result.failures) == 2


def test_refusals_are_not_judged_and_unanswerable_questions_only_for_support():
    judge = FakeGenerator([support((True, True))])
    assert judge_answer(asked(status=NOT_COVERED), "", set(), lambda: judge).verdict is None and judge.calls == []
    result = judge_answer(asked(expected=REFUSE), "", set(), lambda: judge)
    assert len(judge.calls) == 1 and result.supported and result.verdict is None and not result.correct


def test_summary_counts_refusals_against_correct_and_leaves_out_judge_failures():
    good, bad = [{"supported": True, "citation": True}], [{"supported": False, "citation": False}]
    summary = summarise([
        AnswerResult(asked(), "", CORRECT, True, claims=good), AnswerResult(asked(), "", PARTLY, True, claims=good + bad),
        AnswerResult(asked(), "", WRONG, False, claims=bad), AnswerResult(asked(status=NOT_COVERED), ""),
        AnswerResult(asked(), "", failures=["x", "y"]), AnswerResult(asked(expected=REFUSE), "", claims=good),
    ])
    pick = lambda key: (summary[key]["count"], summary[key]["total"])
    assert pick("correct") == (1, 4) and pick("relevant") == (2, 3) and pick("supported") == pick("cited") == (2, 4)
    assert (summary["partly"], summary["wrong"], summary["not_answered"], summary["judge_failures"]) == (1, 1, 1, 2)
    assert (summary["claims"], summary["claims_unsupported"]) == (5, 2)


def test_command_line_never_sends_held_out_questions(tmp_path, capsys):
    corpus, data, output = tmp_path / "demo", str(tmp_path / "data"), tmp_path / "output"
    corpus.mkdir()
    (corpus / "sources.yaml").write_text("sources:\n  - {id: luggage, title: L, url: 'https://example.test/l', licence: L}\n", encoding="utf-8")
    (corpus / "golden.csv").write_text(
        "id,question,answerable,verified,held_out,expected_snippet,expected_answer_notes\n"
        "1,How many suitcases?,yes,yes,,luggage: three suitcases,Three\n"
        "2,SECRET question?,yes,yes,yes,luggage: three suitcases,SECRET\n", encoding="utf-8")
    opener = lambda url: (b"Each passenger may carry three suitcases on the train.", "text/plain")
    (corpus / "settings.yaml").write_text("subject: train luggage\nlive_data: {message: Ask., always: [seats left]}\n", encoding="utf-8")
    for command in (["fetch"], ["snapshot"], ["ingest", "--embedder", "hash"]):
        assert app_main([command[0], str(corpus), "--data-root", data, *command[1:]], opener=opener) == 0
    generator, judge = FakeGenerator(["Three [1]."]), FakeGenerator([grade("partly"), support((True, True))], "judge-model")
    args = [str(corpus), "answers", "--data-root", data, "--output", str(output), "--embedder", "hash"]
    assert main(args, generator, judge) == 0
    (saved,) = [json.loads(p.read_text(encoding="utf-8")) for p in output.rglob("answers-*.json")]
    assert [r["id"] for r in saved["results"]] == ["1"] and saved["judge_model"] == "judge-model" and saved["partly"] == 1
    assert "SECRET" not in json.dumps(generator.calls + judge.calls) and saved["publishable"] is False
    assert "questions about train luggage." in judge.calls[0][0]["content"]
    assert "Q1: partly, supported, cited" in capsys.readouterr().out
