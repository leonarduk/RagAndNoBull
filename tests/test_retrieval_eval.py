import json

import pytest

from app.cli import main as app_main
from app.rag import RetrievedChunk
from evals import common
from evals.__main__ import main
from evals.retrieval import EvalError, PassageResult, QuestionResult, score_passage, summarise, wilson

DOCS = {"a": "Bring a passport. It must be valid.", "b": "Bring a valid passport."}


def chunk(rank, source_id, start, end):
    return RetrievedChunk(rank=rank, score=1 / rank, source_id=source_id, chunk_index=rank, text=DOCS[source_id][start:end],
                          start=start, end=end, title="", url="", licence="", retrieved_on="", content_sha256="")


def test_a_passage_is_found_only_when_all_of_it_is_covered():
    whole = [("a", 0, 35)]
    half = score_passage(whole, DOCS, [chunk(1, "a", 0, 17)])
    assert half.rank is None and 0.4 < half.coverage < 0.6
    # The space between the two chunks belongs to neither, and must not count as missing.
    assert score_passage(whole, DOCS, [chunk(1, "a", 0, 17), chunk(2, "b", 0, 23), chunk(3, "a", 18, 35)]) == PassageResult(3, 1)


def test_the_best_alternative_counts_but_two_halves_from_different_sources_do_not():
    either = [("a", 0, 35), ("b", 0, 23)]
    assert score_passage(either, DOCS, [chunk(1, "a", 0, 35), chunk(2, "b", 0, 23)]).rank == 1
    assert score_passage(either, DOCS, [chunk(1, "b", 0, 23), chunk(2, "a", 0, 35)]).rank == 1
    assert score_passage(either, DOCS, [chunk(1, "a", 0, 17), chunk(2, "b", 8, 23)]).rank is None
    assert score_passage(either, DOCS, []) == PassageResult(None, 0)


def question(*ranks):
    return QuestionResult("1", "?", True, [PassageResult(r, 1 if r else 0) for r in ranks], [chunk(1, "a", 0, 17)])


def test_recall_complete_questions_and_mrr():
    summary = summarise([question(1, 4), question(2), question(None)], [1, 5])
    first, fifth = summary["at_k"]
    assert (summary["questions"], summary["passages"], summary["mrr_depth"]) == (3, 4, 5)
    assert summary["mrr"] == pytest.approx((1 + 1 / 2 + 0) / 3)
    assert (first["recall"], first["complete"]) == (pytest.approx(0.5 / 3), 0)
    assert (fifth["recall"], fifth["complete"]) == (pytest.approx(2 / 3), 2)
    assert fifth["mean_characters"] == 17


def test_a_character_budget_counts_only_the_chunks_that_fit():
    chunks = [chunk(1, "a", 0, 17), chunk(2, "b", 0, 23)]  # 17 characters, then 40 in total
    result = QuestionResult("1", "?", True, [PassageResult(1, 1), PassageResult(2, 1)], chunks)
    assert not result.complete_within(39) and result.complete_within(40)
    summary = summarise([result], [2], [40, 17])
    assert [(row["characters"], row["complete"]) for row in summary["within_characters"]] == [(17, 0), (40, 1)]
    with pytest.raises(EvalError, match="raise -k"):  # a question is not a miss because the search stopped early
        summarise([result], [2], [41])


def test_shared_names_can_still_be_imported_from_the_retrieval_eval():
    assert EvalError is common.EvalError and wilson is common.wilson


def test_wilson_interval():
    assert wilson(20, 25) == pytest.approx((0.609, 0.911), abs=0.001)
    assert wilson(0, 10)[0] == 0 and wilson(10, 10)[1] == 1


PAGES = {
    "luggage": "Each passenger may carry three suitcases on the train.",
    "passport": "Your passport must be valid for three months after you leave.",
}
HEADER = "id,question,answerable,verified,held_out,expected_snippet\n"
ROWS = (
    "1,How long must my passport be valid?,yes,yes,,passport: valid for three months\n"
    "2,How many suitcases on the train?,yes,no,,luggage: three suitcases\n"
    "3,Held-out suitcases?,yes,yes,yes,luggage: three suitcases\n"
    "4,Is it raining?,no,yes,,\n"
)


@pytest.fixture
def run(tmp_path):
    corpus, data, output = tmp_path / "demo", str(tmp_path / "data"), tmp_path / "output"
    corpus.mkdir()
    (corpus / "sources.yaml").write_text(
        "sources:\n" + "".join(f"  - {{id: {n}, title: {n}, url: 'https://example.test/{n}', licence: L}}\n" for n in PAGES),
        encoding="utf-8",
    )
    (corpus / "golden.csv").write_text(HEADER + ROWS, encoding="utf-8")

    def app(command, *extra, pages=PAGES):
        opener = lambda url: (pages[url.rsplit("/", 1)[1]].encode(), "text/plain")
        assert app_main([command, str(corpus), "--data-root", data, *extra], opener=opener) == 0

    app("fetch")
    app("snapshot")
    app("ingest", "--embedder", "hash")

    def evals(*extra):
        code = main([str(corpus), "--data-root", data, "--output", str(output), "--embedder", "hash", *extra])
        return code, [json.loads(p.read_text(encoding="utf-8")) for p in sorted(output.rglob("*.json"))]

    evals.app, evals.corpus = app, corpus
    return evals


def test_only_verified_development_questions_are_scored(run, capsys):
    code, (saved,) = run("-k", "2", "1", "--characters", "60")
    assert code == 0 and [r["id"] for r in saved["results"]] == ["1"]
    assert saved["unverified_skipped"] == 1 and [row["k"] for row in saved["at_k"]] == [1, 2]
    assert saved["embedding_model"] == "hash-embedder-256" and len(saved["snapshot"]) == 12
    assert saved["within_characters"][0]["characters"] == 60 and "characters" in saved["results"][0]["passages"][0]
    assert saved["publishable"] is False  # the hash embedder is only a dry run
    assert "suitcases" not in json.dumps(saved) and "DEBUG RUN" in capsys.readouterr().out


def test_unverified_questions_need_the_debug_flag(run, capsys):
    code, (saved,) = run("--include-unverified")
    assert code == 0 and [r["id"] for r in saved["results"]] == ["1", "2"]
    (run.corpus / "golden.csv").write_text(HEADER + ROWS.replace("yes,yes,,", "yes,no,,"), encoding="utf-8")
    assert run()[0] == 1
    assert "no verified answerable questions" in capsys.readouterr().err


def test_an_index_that_does_not_match_the_snapshot_is_an_error(run, capsys):
    changed = {**PAGES, "passport": "Your passport must be valid for three months or more."}
    run.app("fetch", "--refresh", pages=changed)
    assert run()[0] == 1
    assert "downloads differ from snapshot" in capsys.readouterr().err
    run.app("snapshot")
    code, saved = run()
    assert code == 1 and saved == []
    assert "index does not match snapshot" in capsys.readouterr().err


def test_bad_k_is_an_error(run, capsys):
    assert run("-k", "0")[0] == 1
    assert "at least 1" in capsys.readouterr().err
