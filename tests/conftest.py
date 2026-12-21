import pytest

from app.store import SQLiteStore


@pytest.fixture(params=["sqlite"])
def store_factory(request, tmp_path):
    """Returns make(embedding_model) -> a store on a fixed location, so reopening sees earlier data.

    Week 2 adds a "pgvector" param (marked `service`) so the same contract tests run against it.
    """
    created = []

    def make(embedding_model: str = "test-model"):
        if request.param == "sqlite":
            store = SQLiteStore(tmp_path / "index.sqlite", embedding_model)
        else:  # pragma: no cover
            raise AssertionError(request.param)
        created.append(store)
        return store

    yield make
    for store in created:
        try:
            store.close()
        except Exception:
            pass
