"""What can be checked about the pgvector store without a server. The contract tests cover the rest: see conftest.py."""
import sys

import pytest

from app.cli import index_location, open_index
from app.providers import ConfigError, HashEmbedder, parse_config
from app.store import SQLiteStore, StoreError
from app.store_pgvector import PostgresIndex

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
