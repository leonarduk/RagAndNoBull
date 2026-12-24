import os
import uuid
from contextlib import suppress

import pytest

from app.store import SQLiteStore


@pytest.fixture(params=["sqlite", pytest.param("pgvector", marks=pytest.mark.service)])
def store_factory(request, tmp_path):
    """Returns make(embedding_model) -> a store on a fixed location, so reopening sees earlier data.

    The "pgvector" tests need a PostgreSQL server with pgvector: set RAG_TEST_POSTGRES_URL to its address and run
    `pytest -m service`. Each test uses its own schema and deletes it. A plain `pytest` leaves them out, because of addopts
    in pyproject.toml. Without an address they fail and are not skipped, so the CI job cannot pass without testing anything.
    """
    created, name = [], f"test_{uuid.uuid4().hex}"
    if request.param == "pgvector":
        url = os.environ.get("RAG_TEST_POSTGRES_URL") or pytest.fail("set RAG_TEST_POSTGRES_URL to run these tests")

    def make(embedding_model: str = "test-model"):
        if request.param == "sqlite":
            store = SQLiteStore(tmp_path / "index.sqlite", embedding_model)
        else:
            from app.store_pgvector import PgVectorStore, PostgresIndex

            store = PgVectorStore(PostgresIndex(url, name), embedding_model)
        created.append(store)
        return store

    yield make
    for store in created:
        with suppress(Exception):
            store.close()
    if request.param == "pgvector":
        import psycopg

        with psycopg.connect(url) as db:
            db.execute(f"DROP SCHEMA IF EXISTS rag_{name} CASCADE")
