"""Checks for the pgvector store only. Most need no server. The contract tests cover the rest: see conftest.py."""
import os
import sys
import threading
import uuid

import pytest

from app.cli import index_location, open_index
from app.providers import ConfigError, HashEmbedder, parse_config
from app.rag import RetrievalError
from app.store import NewChunk, SQLiteStore, StoreError
from app.store_pgvector import PgVectorStore, PostgresIndex

ADDRESS = "postgresql://reader:SECRET@127.0.0.1:1/x"


def test_sqlite_is_used_unless_postgres_is_configured(monkeypatch, tmp_path):
    location = index_location(parse_config({"store": {"path": str(tmp_path / "{corpus}.sqlite")}}), "demo")
    assert location == tmp_path / "demo.sqlite"
    store = open_index(location, HashEmbedder(), create=True)
    assert isinstance(store, SQLiteStore)
    store.close()
    config = parse_config({"store": {"postgres_url_env": "RAG_URL"}})
    monkeypatch.delenv("RAG_URL", raising=False)
    with pytest.raises(ConfigError, match="RAG_URL"):
        index_location(config, "demo")
    monkeypatch.setenv("RAG_URL", ADDRESS)
    assert index_location(config, "demo") == PostgresIndex(ADDRESS, "demo")


def test_the_address_is_never_printed():
    index = PostgresIndex(ADDRESS, "demo")
    assert "SECRET" not in f"{index} {index!r}"


def test_without_the_driver_the_error_says_what_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "psycopg", None)
    with pytest.raises(StoreError, match=r"\.\[pgvector\]"):
        open_index(PostgresIndex(ADDRESS, "demo"), HashEmbedder())


def test_a_server_that_is_not_there_is_a_clear_error_without_the_password():
    pytest.importorskip("psycopg")
    with pytest.raises(StoreError, match="PostgreSQL index failed") as error:
        open_index(PostgresIndex(ADDRESS, "demo"), HashEmbedder())
    assert "SECRET" not in str(error.value)


@pytest.fixture
def server_index():
    import psycopg

    index = PostgresIndex(os.environ.get("RAG_TEST_POSTGRES_URL") or pytest.fail("set RAG_TEST_POSTGRES_URL to run these tests"),
                          f"test_{uuid.uuid4().hex}")
    yield index
    with psycopg.connect(index.url) as db:
        db.execute(f"DROP SCHEMA IF EXISTS rag_{index.corpus} CASCADE")


@pytest.mark.service
@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_the_connection_is_closed_when_opening_fails(server_index, monkeypatch, error):
    opened = []

    def fail(self):
        opened.append(self._db)
        raise error

    monkeypatch.setattr(PgVectorStore, "_create_tables", fail)
    with pytest.raises(error):
        PgVectorStore(server_index, "m")
    assert opened[0].closed


@pytest.mark.service
def test_someone_who_may_only_read_can_search_but_not_add(server_index):
    import psycopg
    from psycopg.conninfo import make_conninfo

    store, reader, chunk = PgVectorStore(server_index, "m"), f"reader_{uuid.uuid4().hex}", NewChunk("a", 0, "text", [1.0, 0.0])
    store.add_chunks([chunk])
    store.close()
    schema = f"rag_{server_index.corpus}"
    with psycopg.connect(server_index.url) as db:
        db.execute(f"CREATE ROLE {reader} LOGIN PASSWORD 'test'")
        db.execute(f"GRANT USAGE ON SCHEMA {schema} TO {reader}")
        db.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {reader}")
    try:
        store = PgVectorStore(PostgresIndex(make_conninfo(server_index.url, user=reader, password="test"), server_index.corpus), "m")
        assert len(store.search([1.0, 0.0])) == store.count() == 1
        with pytest.raises(StoreError, match="permission denied"):
            store.add_chunks([NewChunk("b", 0, "text", [1.0, 0.0])])
        store.close()
    finally:
        with psycopg.connect(server_index.url) as db:
            db.execute(f"DROP OWNED BY {reader}")
            db.execute(f"DROP ROLE {reader}")


@pytest.mark.service
def test_an_ordinary_user_can_build_an_index_once_the_extension_exists(server_index):
    import psycopg
    from psycopg.conninfo import make_conninfo

    PgVectorStore(server_index, "m").close()  # as an administrator, which adds the extension
    builder = f"builder_{uuid.uuid4().hex}"
    with psycopg.connect(server_index.url) as db:
        db.execute(f"CREATE ROLE {builder} LOGIN PASSWORD 'test'")
        db.execute(f"GRANT CREATE ON DATABASE {db.info.dbname} TO {builder}")
    mine = PostgresIndex(make_conninfo(server_index.url, user=builder, password="test"), f"test_{uuid.uuid4().hex}")
    try:
        with pytest.raises(RetrievalError, match=f"rag_{mine.corpus} not found: run ingest first"):
            open_index(mine, HashEmbedder())
        store = open_index(mine, HashEmbedder(), create=True)
        assert store.add_chunks([NewChunk("a", 0, "text", [1.0, 0.0])]) == store.count() == 1
        store.close()
    finally:
        with psycopg.connect(server_index.url) as db:
            db.execute(f"DROP OWNED BY {builder} CASCADE")
            db.execute(f"DROP ROLE {builder}")


@pytest.mark.service
def test_someone_who_may_not_add_the_extension_is_told_what_to_ask_for(server_index):
    import psycopg
    from psycopg.conninfo import make_conninfo

    owner = f"owner_{uuid.uuid4().hex}"  # also the name of a new database, which has no extension yet
    with psycopg.connect(server_index.url, autocommit=True) as db:
        db.execute(f"CREATE ROLE {owner} LOGIN PASSWORD 'test'")
        db.execute(f"CREATE DATABASE {owner} OWNER {owner} TEMPLATE template0")
    try:
        mine = PostgresIndex(make_conninfo(server_index.url, user=owner, password="test", dbname=owner), "demo")
        with pytest.raises(StoreError, match="ask an administrator to run CREATE EXTENSION vector WITH SCHEMA public;"):
            PgVectorStore(mine, "m")
        with psycopg.connect(make_conninfo(server_index.url, dbname=owner)) as db:
            db.execute("CREATE EXTENSION vector WITH SCHEMA public")  # the advice works
        PgVectorStore(mine, "m").close()
    finally:
        with psycopg.connect(server_index.url, autocommit=True) as db:
            db.execute(f"DROP DATABASE {owner} WITH (FORCE)")
            db.execute(f"DROP ROLE {owner}")


@pytest.mark.service
def test_two_first_writers_cannot_save_different_vector_lengths(server_index):
    stores, results, start = [PgVectorStore(server_index, "m") for _ in range(2)], [], threading.Barrier(2)

    def write(store, size):
        start.wait()
        try:
            results.append(store.add_chunks([NewChunk(f"s{size}", i, "text", [1.0] * size) for i in range(200)]))
        except ValueError:
            results.append("refused")

    threads = [threading.Thread(target=write, args=pair) for pair in zip(stores, (3, 4))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results, key=str) == [200, "refused"]
    assert [store.count() for store in stores] == [200, 200]  # one shared index, so both see the winner's chunks
    for store in stores:
        store.close()
