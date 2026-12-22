import datetime as dt
import textwrap

import pytest

from app.cli import main
from app.fetch import fetch_source
from app.ingest import IngestError, heading_path, ingest_corpus, ingest_source
from app.providers import HashEmbedder, ProviderError
from app.sources import SourceEntry
from app.store import SQLiteStore

EMBED = HashEmbedder(dim=64)
ENTRY = SourceEntry(id="demo", title="Demo page", url="https://example.test/demo", licence="OGL v3.0", licence_verified=True)
PAGE = "<main><h1>Luggage</h1>" + "".join(f"<p>Rule {i}: you may bring item number {i} on the train.</p>" for i in range(60)) + "</main>"


def download(raw_dir, entry=ENTRY, body=PAGE, day=dt.date(2027, 1, 4)):
    return fetch_source(entry, raw_dir, opener=lambda url: (body.encode(), "text/html"), today=day, refresh=True)


@pytest.fixture
def store():
    s = SQLiteStore(":memory:", EMBED.model_name)
    yield s
    s.close()


def test_ingest_stores_chunks_with_citation_metadata(tmp_path, store):
    download(tmp_path)
    count = ingest_source(ENTRY, tmp_path, store, EMBED, chunk_size=300, chunk_overlap=40)
    assert count > 3 and store.count() == count
    (info,) = store.list_sources()
    assert info.source_id == "demo"
    meta = info.metadata
    assert meta["title"] == "Demo page" and meta["url"] == ENTRY.url and meta["licence"] == "OGL v3.0"
    assert meta["retrieved_on"] == "2027-01-04" and meta["licence_verified"] is True
    hit = store.search(EMBED.embed_query("item number 42 on the train"), k=1)[0]
    assert "42" in hit.text and hit.metadata["end"] > hit.metadata["start"]


def test_reingest_replaces_and_does_not_duplicate(tmp_path, store):
    download(tmp_path)
    first = ingest_source(ENTRY, tmp_path, store, EMBED, 300, 40)
    download(tmp_path, body="<main><p>Short new page.</p></main>", day=dt.date(2027, 2, 1))
    second = ingest_source(ENTRY, tmp_path, store, EMBED, 300, 40)
    assert first > second == 1 == store.count()
    assert store.list_sources()[0].metadata["retrieved_on"] == "2027-02-01"


def test_failed_embedding_leaves_the_index_unchanged(tmp_path, store):
    download(tmp_path)
    ingest_source(ENTRY, tmp_path, store, EMBED, 300, 40)
    before = store.count()

    class Broken:
        model_name = EMBED.model_name

        def embed_documents(self, texts):
            raise ProviderError("server down")

    with pytest.raises(ProviderError):
        ingest_source(ENTRY, tmp_path, store, Broken(), 300, 40)
    assert store.count() == before


def test_missing_download_and_empty_text_are_ingest_errors(tmp_path, store):
    with pytest.raises(IngestError, match="fetch first"):
        ingest_source(ENTRY, tmp_path, store, EMBED)
    download(tmp_path, body="<html><body><script>app()</script></body></html>")
    with pytest.raises(IngestError, match="no text"):
        ingest_source(ENTRY, tmp_path, store, EMBED)


def test_heading_path_follows_the_nesting():
    text = "intro\n\n# Spain\n\n## Entry\n\n### Visas\n\nvisa rule\n\n## Driving\n\ndriving rule"
    assert heading_path(text, 0) == []
    assert heading_path(text, text.index("visa rule")) == ["Spain", "Entry", "Visas"]
    assert heading_path(text, text.index("driving rule")) == ["Spain", "Driving"]
    assert heading_path(text, text.index("## Driving")) == ["Spain"]  # the chunk already starts with this heading


def test_add_headings_changes_what_is_embedded_but_not_what_is_stored(tmp_path, store):
    class WithHeadings(HashEmbedder):
        add_headings = True

        def embed_documents(self, texts):
            self.seen = list(texts)
            return super().embed_documents(texts)

    download(tmp_path)
    embedder = WithHeadings(dim=64)
    ingest_source(ENTRY, tmp_path, store, embedder, 300, 40)
    stored = [hit.text for hit in sorted(store.search([1.0] * 64, k=99), key=lambda hit: hit.chunk_index)]
    assert embedder.seen[0].startswith("Demo page\n\n# Luggage")
    assert embedder.seen[1].startswith("Demo page > Luggage\n\n")
    assert [text.split("\n\n", 1)[1] for text in embedder.seen] == stored


def make_corpus(tmp_path):
    corpus = tmp_path / "demo-corpus"
    corpus.mkdir()
    (corpus / "sources.yaml").write_text(
        textwrap.dedent(
            """\
            sources:
              - {id: one, title: One, url: 'https://example.test/one', licence: L}
              - {id: two, title: Two, url: 'https://example.test/two', licence: L}
            """
        ),
        encoding="utf-8",
    )
    return corpus


def test_ingest_corpus_reports_failures_without_stopping(tmp_path, store):
    corpus = make_corpus(tmp_path)
    data = tmp_path / "data"
    from app.sources import corpus_raw_dir, load_sources

    one = load_sources(corpus / "sources.yaml")[0]
    download(corpus_raw_dir(corpus, data), entry=one)
    report = ingest_corpus(corpus, store, EMBED, 300, 40, data_root=data)
    assert list(report.ingested) == ["one"] and report.total_chunks == store.count()
    assert "fetch first" in report.failed["two"]


def test_cli_fetch_then_dry_run_ingest(tmp_path, capsys):
    corpus = make_corpus(tmp_path)
    data = str(tmp_path / "data")
    opener = lambda url: (PAGE.encode(), "text/html")
    assert main(["fetch", str(corpus), "--data-root", data], opener=opener) == 0
    assert main(["ingest", str(corpus), "--data-root", data, "--embedder", "hash"]) == 0
    out = capsys.readouterr().out
    assert "ok      one:" in out and "2 sources" in out and "hash-embedder-256" in out
    assert (tmp_path / "data" / "demo-corpus" / "index-hash.sqlite").exists()


def test_cli_ingest_without_config_explains_the_fix(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    corpus = make_corpus(tmp_path)
    assert main(["ingest", str(corpus)]) == 1
    assert "config.example.yaml" in capsys.readouterr().err
