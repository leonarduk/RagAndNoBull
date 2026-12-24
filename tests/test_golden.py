import pytest

from app.cli import main
from app.fetch import fetch_source
from app.golden import GoldenError, Passage, parse_passages, passage_hash
from app.sources import corpus_raw_dir, load_sources

PAGE = "# Rules\nBring a passport.\n- Valid for\n3 months\nPay the fee. Pay the fee."


def test_lines_are_needed_and_bars_are_alternatives():
    needed = parse_passages("a: one: two || b: one\n\nc: three\n")
    assert needed == [[Passage("a", "one: two"), Passage("b", "one")], [Passage("c", "three")]]
    assert parse_passages("") == []


def test_span_ignores_whitespace_differences_and_points_into_the_page():
    start, end = Passage("a", "- Valid for 3 months").span(PAGE)
    assert PAGE[start:end] == "- Valid for\n3 months"


@pytest.mark.parametrize("text, times", [("Bring a visa.", 0), ("Pay the fee.", 2)])
def test_missing_and_repeated_passages_are_errors(text, times):
    with pytest.raises(GoldenError, match=f"found {times} times"):
        Passage("a", text).span(PAGE)


def test_location_is_checked_against_the_page():
    ((passage,),) = parse_passages(f"a: @8-25 sha256:{passage_hash(PAGE[8:25])}")
    assert PAGE[slice(*passage.span(PAGE))] == "Bring a passport."
    with pytest.raises(GoldenError, match="has changed"):
        passage.span("x" + PAGE)


@pytest.mark.parametrize("cell", ["no source", "a: ", "a: @5-2 sha256:0123456789ab", "a: @1-2", "a: x || "])
def test_malformed_passages_are_errors(cell):
    with pytest.raises(GoldenError):
        parse_passages(cell)


def test_cli_writes_the_review_sheet_and_reports_problems(tmp_path, capsys):
    corpus, data = tmp_path / "demo", tmp_path / "data"
    corpus.mkdir()
    (corpus / "sources.yaml").write_text("sources:\n  - {id: a, title: A, url: 'https://example.test/a', licence: L}\n", encoding="utf-8")
    header = "id,question,expected_answer_notes,answerable,verified,expected_snippet\n"
    (corpus / "golden.csv").write_text(header + "1,Passport?,Yes,yes,no,a: Bring a passport.\n", encoding="utf-8")
    (entry,) = load_sources(corpus / "sources.yaml")
    fetch_source(entry, corpus_raw_dir(corpus, data), opener=lambda u: (PAGE.encode(), "text/plain"))
    assert main(["golden", str(corpus), "--data-root", str(data)]) == 0
    assert "> Bring a passport." in (data / "demo" / "golden-check.md").read_text(encoding="utf-8")
    (corpus / "golden.csv").write_text(header + "1,Passport?,Yes,yes,no,a: Bring a visa.\n", encoding="utf-8")
    assert main(["golden", str(corpus), "--data-root", str(data)]) == 1
    assert "Q1: a: found 0 times" in capsys.readouterr().err
