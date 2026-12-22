import json

import pytest

from evals.common import EvalError
from evals.compare import compare, main, sign_test


def run(ranks, **changes):
    results = [{"id": i, "passages": [{"rank": r} for r in rs]} for i, rs in ranks.items()]
    return {"suite": "retrieval", "corpus": "demo", "snapshot": "s", "golden_sha256": "g", "mrr_depth": 10, "results": results, **changes}


def test_sign_test_needs_six_changes_in_one_direction():
    assert sign_test(0, 0) == 1
    assert sign_test(5, 0) == pytest.approx(0.0625)
    assert sign_test(6, 0) == sign_test(0, 6) == pytest.approx(0.03125)
    assert sign_test(3, 3) == 1


def test_a_question_counts_only_when_every_passage_is_in_the_top_k():
    before = run({"1": [1], "2": [2, 7], "3": [4], "4": [None]})
    after = run({"1": [1], "2": [2, 5], "3": [6], "4": [None]})
    result = compare(before, after, 5)
    assert (result["before"], result["after"], result["better"], result["worse"]) == (2, 2, ["2"], ["3"])
    assert compare(before, after, 10)["better"] == []


def test_a_character_budget_replaces_the_rank():
    def sized(*characters):
        results = [{"id": str(i), "passages": [{"rank": 1, "characters": c}]} for i, c in enumerate(characters)]
        return run({}, results=results, characters_searched=5000)

    result = compare(sized(3900, 4100, None), sized(4000, 3000, 4500), characters=4000)
    assert (result["before"], result["after"], result["better"], result["worse"]) == (1, 2, ["1"], [])
    with pytest.raises(EvalError, match="did not search"):
        compare(sized(1), sized(1), characters=6000)


def test_refusal_runs_compare_the_outcome():
    def refusal(*correct):
        return run({}, suite="refusal", results=[{"id": str(i), "correct": c} for i, c in enumerate(correct)])

    assert compare(refusal(True, False), refusal(True, True))["better"] == ["1"]


@pytest.mark.parametrize("after", [run({"1": [1]}, golden_sha256="other"), run({"2": [1]}), run({"1": [1]}, mrr_depth=3)])
def test_runs_that_are_not_comparable_are_rejected(after):
    with pytest.raises(EvalError):
        compare(run({"1": [1]}), after)


def test_command_line(tmp_path, capsys):
    for name, data in (("a", run({"1": [6]})), ("b", run({"1": [1]}))):
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    assert main([str(tmp_path / "a"), str(tmp_path / "b"), "-k", "5", "10"]) == 0
    out = capsys.readouterr().out
    assert "0/1 -> 1/1" in out and "better: Q1" in out and "no clear effect" in out
    assert main([str(tmp_path / "a"), str(tmp_path / "missing")]) == 1
