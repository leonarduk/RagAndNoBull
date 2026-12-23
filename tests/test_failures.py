"""Things that go wrong outside our code must end in a clear message or a refusal, never a stack trace or a made-up answer."""
import json
import socket
import sqlite3
import threading

import pytest

from app.answer import NOT_COVERED, answer_question
from app.cli import main
from app.ingest import IngestError, ingest_source
from app.providers import (FakeGenerator, HashEmbedder, OpenAIEmbedder, OpenAIGenerator, ProviderError, _urllib_transport,
                           parse_config)
from app.sources import SourceEntry
from app.store import NewChunk, SQLiteStore, StoreError

ENTRY = SourceEntry("page", "Page", "https://example.test/p", "OGL")


def role(name):
    return parse_config({"providers": {"p": {"base_url": "http://127.0.0.1:1/v1", "api_key_fallback": "none"}},
                         "roles": {name: {"provider": "p", "model": "m"}}}).role(name)


@pytest.fixture
def serve_once():
    """Answers one connection with the given bytes, or says nothing at all when given None."""
    sockets = []

    def serve(raw):
        listener = socket.create_server(("127.0.0.1", 0))
        sockets.append(listener)

        def answer():
            connection, _ = listener.accept()
            sockets.append(connection)
            request = b""
            while b'"q": 1}' not in request:  # closing before all of it is read would reset the connection
                request += connection.recv(65536)
            if raw is not None:
                connection.sendall(raw)
                connection.close()

        threading.Thread(target=answer, daemon=True).start()
        return f"http://127.0.0.1:{listener.getsockname()[1]}/v1"

    yield serve
    for item in sockets:
        item.close()


@pytest.mark.parametrize("raw", [
    b"HTTP/1.1 200 OK\r\nContent-Length: 13\r\n\r\n<html>oh dear",  # a proxy's error page sent as a success
    b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n{\"choices\": [",  # the connection drops half way
    b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]",
    b"not http at all\r\n\r\n",
])
def test_a_broken_model_server_reply_is_a_clear_error(serve_once, raw):
    with pytest.raises(ProviderError, match="127.0.0.1"):
        _urllib_transport(serve_once(raw), {}, {"q": 1}, timeout=5)


def test_a_model_server_that_never_answers_times_out(serve_once):
    with pytest.raises(ProviderError, match="cannot reach.*timed out"):
        _urllib_transport(serve_once(None), {}, {"q": 1}, timeout=0.2)


@pytest.mark.parametrize("item", [{}, {"embedding": None}, {"embedding": []}, {"embedding": ["x"]}, {"embedding": [1.0, float("nan")]}])
def test_a_broken_embedding_is_never_stored_or_searched_with(item):
    embedder = OpenAIEmbedder(role("embed"), lambda *_: {"data": [{"index": 0, **item}]})
    with pytest.raises(ProviderError, match="model=m.*embedding"):
        embedder.embed_query("q")


def test_embeddings_of_different_lengths_are_an_error():
    reply = {"data": [{"index": 0, "embedding": [1.0]}, {"index": 1, "embedding": [1.0, 2.0]}]}
    with pytest.raises(ProviderError, match="embedding"):
        OpenAIEmbedder(role("embed"), lambda *_: reply).embed_documents(["a", "b"])


def test_a_reply_that_is_not_text_is_an_error():
    generator = OpenAIGenerator(role("generate"), lambda *_: {"choices": [{"message": {"content": [{"text": "hi"}]}}]})
    with pytest.raises(ProviderError, match="unexpected reply"):
        generator.generate([])


def test_no_search_results_is_a_refusal_without_asking_the_model(monkeypatch):
    store, generator = SQLiteStore(":memory:", HashEmbedder().index_name), FakeGenerator(["Made up [1]."])
    store.add_chunks([NewChunk("a", 0, "t", HashEmbedder().embed_query("t"))])
    monkeypatch.setattr(store, "search", lambda *args: [])
    assert answer_question("anything?", store, HashEmbedder(), generator).status == NOT_COVERED and generator.calls == []


def download(raw_dir, name, body):
    raw_dir.mkdir(exist_ok=True)
    if body is not None:
        (raw_dir / name).write_bytes(body)
    meta = {"id": "page", "url": ENTRY.url, "file": name, "retrieved_on": "2027-01-01", "sha256": "0", "bytes": 1}
    (raw_dir / "page.meta.json").write_text(json.dumps(meta), encoding="utf-8")


@pytest.mark.parametrize("name, body", [("page.pdf", b"%PDF-1.7 broken"), ("page.pdf", b""), ("page.html", None)])
def test_a_document_that_cannot_be_read_fails_alone_and_keeps_the_old_chunks(tmp_path, name, body):
    pytest.importorskip("pypdf")
    store = SQLiteStore(":memory:", HashEmbedder().index_name)
    download(tmp_path, "page.txt", b"The old text.")
    ingest_source(ENTRY, tmp_path, store, HashEmbedder())
    download(tmp_path, name, body)
    with pytest.raises(IngestError, match=name):
        ingest_source(ENTRY, tmp_path, store, HashEmbedder())
    assert store.count() == 1


def test_odd_html_still_gives_its_text():
    from app.documents import html_to_text
    for page in ("<main><p>Keep this", "</div></main></p>Keep this", "<main><table><tr><td>Keep this</main>", "<p>Keep this<!-- never closed",
                 "<p>Keep this</p><![CDATA[ x"):
        assert "Keep this" in html_to_text(page).text


@pytest.fixture
def corpus(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "sources.yaml").write_text("sources:\n  - {id: page, title: P, url: 'https://example.test/p', licence: L}\n", encoding="utf-8")
    return folder


def test_a_damaged_index_is_a_clear_error(corpus, tmp_path, capsys):
    index = tmp_path / "data" / "demo" / "index-hash.sqlite"
    index.parent.mkdir(parents=True)
    index.write_bytes(b"this is not a database file" * 50)
    assert main(["search", str(corpus), "q", "--data-root", str(tmp_path / "data"), "--embedder", "hash"]) == 1
    assert "ingest" in capsys.readouterr().err


def test_an_index_damaged_part_way_through_is_a_clear_error(corpus, tmp_path, capsys):
    index, embedder = tmp_path / "data" / "demo" / "index-hash.sqlite", HashEmbedder()
    store = SQLiteStore(index, embedder.index_name)
    store.add_chunks([NewChunk("page", i, "text " * 300, embedder.embed_query("text")) for i in range(60)])
    store.close()
    whole = index.read_bytes()
    index.write_bytes(whole[:12288] + b"\xff" * (len(whole) - 12288))  # it still opens, because the start of the file is sound
    assert main(["search", str(corpus), "q", "--data-root", str(tmp_path / "data"), "--embedder", "hash"]) == 1
    assert "damaged: delete it" in capsys.readouterr().err


def test_a_locked_index_is_not_called_damaged(tmp_path):
    store, other = SQLiteStore(tmp_path / "i.sqlite", "m"), sqlite3.connect(tmp_path / "i.sqlite")
    store._db.execute("PRAGMA busy_timeout = 0")
    other.execute("BEGIN EXCLUSIVE")
    with pytest.raises(StoreError, match="locked.*no other program"):
        store.count()
    other.close()
    store.close()


def test_an_index_from_another_embedding_model_is_a_clear_error(corpus, tmp_path, capsys):
    index = tmp_path / "data" / "demo" / "index-hash.sqlite"
    index.parent.mkdir(parents=True)
    SQLiteStore(index, "another-model").close()
    assert main(["search", str(corpus), "q", "--data-root", str(tmp_path / "data"), "--embedder", "hash"]) == 1
    assert "another-model" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["config.yaml", "settings.yaml", "sources.yaml"])
def test_a_typing_mistake_in_a_yaml_file_is_a_clear_error(corpus, tmp_path, capsys, name):
    where = (tmp_path if name == "config.yaml" else corpus) / name
    where.write_text("live_data: [unclosed\nroles: }", encoding="utf-8")
    command = ["fetch", str(corpus)] if name == "sources.yaml" else ["ask", str(corpus), "q", "--config", str(tmp_path / "config.yaml")]
    assert main([*command, "--data-root", str(tmp_path / "data")]) == 1
    err = capsys.readouterr().err
    assert (name if name != "settings.yaml" else "a YAML file in") in err and "Traceback" not in err
