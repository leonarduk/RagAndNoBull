import datetime as dt

import pytest

from app.cli import main
from app.fetch import fetch_source
from app.ingest import ingest_source
from app.providers import HashEmbedder
from app.rag import RetrievalError, retrieve
from app.sources import SourceEntry
from app.store import SQLiteStore

EMBED = HashEmbedder()
PAGES = {
    "luggage": "Each passenger may carry three suitcases on the train.",
    "passport": "Your passport must be valid for three months after you leave.",
    "money": "Declare cash worth ten thousand euros or more at customs.",
}


@pytest.fixture
def store(tmp_path):
    s = SQLiteStore(":memory:", EMBED.index_name)
    for name, text in PAGES.items():
        entry = SourceEntry(id=name, title=name.title(), url=f"https://example.test/{name}", licence="OGL v3.0")
        fetch_source(entry, tmp_path, opener=lambda url, t=text: (t.encode(), "text/plain"), today=dt.date(2027, 1, 4))
        ingest_source(entry, tmp_path, s, EMBED)
    yield s
    s.close()


def test_best_match_comes_first_with_its_citation_details(store):
    results = retrieve("How long must my passport be valid?", store, EMBED, k=2)
    assert [r.rank for r in results] == [1, 2] and results[0].score > results[1].score
    top = results[0]
    assert (top.source_id, top.title, top.url) == ("passport", "Passport", "https://example.test/passport")
    assert top.licence == "OGL v3.0" and top.retrieved_on == "2027-01-04" and len(top.content_sha256) == 64
    assert PAGES["passport"][top.start : top.end] == top.text


def test_k_and_filters_limit_the_results(store):
    assert len(retrieve("train", store, EMBED, k=1)) == 1
    assert len(retrieve("train", store, EMBED, k=50)) == 3
    assert [r.source_id for r in retrieve("train", store, EMBED, filters={"source_id": "money"})] == ["money"]
    assert retrieve("train", store, EMBED, filters={"source_id": "nowhere"}) == []


def test_the_question_is_embedded_as_a_query(store):
    class Recorder(HashEmbedder):
        def embed_query(self, text):
            self.asked = text
            return super().embed_query(text)

    embedder = Recorder()
    retrieve("  suitcases?\n", store, embedder)
    assert embedder.asked == "suitcases?"


def test_hybrid_search_lifts_an_exact_word_the_vectors_miss(store):
    class Blind(HashEmbedder):
        def embed_query(self, text):  # points at the luggage page whatever is asked
            return super().embed_query(PAGES["luggage"])

    plain = retrieve("customs?", store, Blind(), k=3)
    assert plain[0].source_id == "luggage" and plain[-1].score == min(r.score for r in plain)
    mixed = retrieve("customs?", store, Blind(), k=3, hybrid=True)
    assert mixed[0].source_id == "money" and [r.rank for r in mixed] == [1, 2, 3]
    assert {r.source_id: r.score for r in mixed} == {r.source_id: r.score for r in plain}  # still the cosine similarity
    assert [r.source_id for r in retrieve("customs?", store, Blind(), hybrid=True, filters={"source_id": "passport"})] == ["passport"]


@pytest.mark.parametrize("question, k, message", [("  ", 5, "empty"), ("train", 0, "at least 1")])
def test_bad_requests_are_errors(store, question, k, message):
    with pytest.raises(RetrievalError, match=message):
        retrieve(question, store, EMBED, k)


def test_an_empty_or_mismatched_index_is_an_error(store):
    with pytest.raises(RetrievalError, match="built with"):
        retrieve("train", store, HashEmbedder(dim=8))
    empty = SQLiteStore(":memory:", EMBED.index_name)
    with pytest.raises(RetrievalError, match="run ingest"):
        retrieve("train", empty, EMBED)
    empty.close()


def test_cli_search(tmp_path, capsys):
    corpus, data = tmp_path / "demo", str(tmp_path / "data")
    corpus.mkdir()
    (corpus / "sources.yaml").write_text(
        "sources:\n" + "".join(f"  - {{id: {n}, title: {n}, url: 'https://example.test/{n}', licence: L}}\n" for n in PAGES),
        encoding="utf-8",
    )
    search = ["search", str(corpus), "three suitcases on the train", "--data-root", data, "--embedder", "hash"]
    assert main(search) == 1
    assert "run ingest" in capsys.readouterr().err
    assert not (tmp_path / "data").exists()  # a failed search must not leave an empty index behind
    opener = lambda url: (PAGES[url.rsplit("/", 1)[1]].encode(), "text/plain")
    assert main(["fetch", str(corpus), "--data-root", data], opener=opener) == 0
    assert main(["ingest", str(corpus), "--data-root", data, "--embedder", "hash"]) == 0
    capsys.readouterr()
    assert main([*search, "-k", "2"]) == 0
    out = capsys.readouterr().out
    assert out.index("1. ") < out.index("2. ") and "3. " not in out
    assert "luggage" in out.splitlines()[1] and "https://example.test/luggage" in out and "retrieved " in out
