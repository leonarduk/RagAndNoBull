import datetime as dt
import ssl
from pathlib import Path

import pytest

from app.fetch import FetchError, _ssl_context, fetch_source, read_meta
from app.sources import SourceEntry, SourceError, corpus_raw_dir, load_sources

ENTRY = SourceEntry(id="demo", title="Demo", url="https://example.test/page", licence="OGL v3.0")


def test_fetch_writes_file_and_retrieval_date(tmp_path):
    path = fetch_source(ENTRY, tmp_path, opener=lambda url: (b"<p>hi</p>", "text/html; charset=utf-8"), today=dt.date(2027, 1, 4))
    assert path.name == "demo.html" and path.read_bytes() == b"<p>hi</p>"
    meta = read_meta(tmp_path, "demo")
    assert meta["retrieved_on"] == "2027-01-04" and meta["url"] == ENTRY.url and meta["bytes"] == 9


def test_fetch_skips_existing_unless_refresh(tmp_path):
    calls = []

    def opener(url):
        calls.append(url)
        return b"v%d" % len(calls), "text/plain"

    first = fetch_source(ENTRY, tmp_path, opener=opener, today=dt.date(2027, 1, 4))
    again = fetch_source(ENTRY, tmp_path, opener=opener, today=dt.date(2027, 2, 1))
    assert first == again and len(calls) == 1 and read_meta(tmp_path, "demo")["retrieved_on"] == "2027-01-04"
    fetch_source(ENTRY, tmp_path, opener=opener, today=dt.date(2027, 2, 1), refresh=True)
    assert len(calls) == 2 and read_meta(tmp_path, "demo")["retrieved_on"] == "2027-02-01"


def test_certificates_are_always_verified():
    context = _ssl_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def test_fetch_picks_extension_from_content_type(tmp_path):
    assert fetch_source(ENTRY, tmp_path, opener=lambda u: (b"%PDF", "application/pdf")).suffix == ".pdf"


def test_fetch_rejects_empty_body_and_propagates_errors(tmp_path):
    with pytest.raises(FetchError, match="empty"):
        fetch_source(ENTRY, tmp_path, opener=lambda u: (b"", "text/html"))

    def boom(url):
        raise FetchError("HTTP 403")

    with pytest.raises(FetchError):
        fetch_source(ENTRY, tmp_path, opener=boom)
    assert not (tmp_path / "demo.meta.json").exists()


def write(tmp_path, text):
    path = tmp_path / "sources.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_sources_reads_entries(tmp_path):
    path = write(tmp_path, "sources:\n  - {id: a, title: A, url: 'https://x.test', licence: L, licence_verified: true}\n")
    (entry,) = load_sources(path)
    assert entry.id == "a" and entry.licence_verified and not entry.commit_text


@pytest.mark.parametrize(
    "text, message",
    [
        ("sources: []\n", "no 'sources'"),
        ("sources:\n  - {id: a, title: A, url: u}\n", "missing licence"),
        ("sources:\n  - {id: a, title: A, url: u, licence: L}\n  - {id: a, title: B, url: v, licence: L}\n", "duplicate"),
    ],
)
def test_load_sources_rejects_bad_manifests(tmp_path, text, message):
    with pytest.raises(SourceError, match=message):
        load_sources(write(tmp_path, text))


def test_raw_dir_is_per_corpus():
    assert corpus_raw_dir("travel") == Path("data/travel/raw")
    assert corpus_raw_dir("some/where/finance", "cache") == Path("cache/finance/raw")
