"""Contract tests every Store implementation must pass (SQLite, and pgvector with `pytest -m service`)."""
import numpy as np
import pytest

from app.providers import HashEmbedder
from app.store import NewChunk, StoreModelMismatch

EMBED = HashEmbedder(dim=64)


def chunk(source, index, text, **metadata):
    return NewChunk(source, index, text, EMBED.embed_query(text), metadata)


def seed(store):
    store.add_chunks(
        [
            chunk("renfe", 0, "regular trains allow three pieces of luggage per passenger", licence="all rights reserved", retrieved_on="2027-01-04"),
            chunk("renfe", 1, "avlo trains include one hand bag and one suitcase", licence="all rights reserved", retrieved_on="2027-01-04"),
            chunk("fcdo", 0, "passport must be valid for three months after you leave", licence="OGL", retrieved_on="2027-01-05"),
            chunk("fcdo", 1, "you can stay ninety days in any one hundred and eighty days", licence="OGL", retrieved_on="2027-01-05"),
        ]
    )


def query(text):
    return EMBED.embed_query(text)


def test_search_returns_best_match_first_with_metadata(store_factory):
    store = store_factory()
    seed(store)
    hits = store.search(query("how much luggage on regular trains"), k=2)
    assert hits[0].source_id == "renfe" and hits[0].chunk_index == 0
    assert hits[0].metadata["licence"] == "all rights reserved"
    assert hits[0].score >= hits[1].score
    assert 0.0 < hits[0].score <= 1.0 + 1e-6
    assert "luggage" in hits[0].text


def test_k_limits_results_and_nonpositive_k_is_empty(store_factory):
    store = store_factory()
    seed(store)
    assert len(store.search(query("train"), k=3)) == 3
    assert len(store.search(query("train"), k=100)) == 4
    assert store.search(query("train"), k=0) == []


def test_filters_by_source_and_metadata(store_factory):
    store = store_factory()
    seed(store)
    only_fcdo = store.search(query("luggage"), k=10, filters={"source_id": "fcdo"})
    assert {h.source_id for h in only_fcdo} == {"fcdo"}
    by_licence = store.search(query("passport"), k=10, filters={"licence": "OGL"})
    assert {h.source_id for h in by_licence} == {"fcdo"}
    either = store.search(query("passport"), k=10, filters={"source_id": ["fcdo", "renfe"]})
    assert len(either) == 4
    assert store.search(query("passport"), filters={"licence": "nope"}) == []


def test_filters_match_lists_missing_keys_and_several_conditions(store_factory):
    store = store_factory()
    store.add_chunks([chunk("a", 0, "one", year=2026), chunk("b", 0, "two", year=2027), chunk("c", 0, "three")])
    found = lambda **filters: {h.source_id for h in store.search(query("one"), k=10, filters=filters)}
    assert found(year=[2026, 2027]) == {"a", "b"} and found(year="2026") == set() and found(year=None) == {"c"}
    assert found(source_id=["a", "c"], year=2026) == {"a"} and found(source_id=[]) == found(source_id=None) == set()
    assert found(**{"it's %s": None}) == {"a", "b", "c"}


def test_equal_scores_keep_the_order_of_insertion(store_factory):
    store = store_factory()
    store.add_chunks([chunk(source, 0, "same words") for source in ("c", "a", "b")])
    assert [h.source_id for h in store.search(query("same words"), k=3)] == ["c", "a", "b"]


def test_nothing_is_kept_when_one_chunk_of_a_batch_is_refused(store_factory):
    store = store_factory()
    with pytest.raises(ValueError, match="delete the source"):
        store.add_chunks([chunk("a", 0, "one"), chunk("a", 0, "again")])
    assert store.count() == 0 and store.list_sources() == []


def test_empty_store_returns_no_hits(store_factory):
    assert store_factory().search(query("anything")) == []


def test_list_sources_counts_and_carries_first_chunk_metadata(store_factory):
    store = store_factory()
    seed(store)
    sources = store.list_sources()
    assert [(s.source_id, s.chunk_count) for s in sources] == [("fcdo", 2), ("renfe", 2)]
    assert sources[0].metadata["retrieved_on"] == "2027-01-05"
    assert store.count() == 4


def test_list_sources_uses_the_first_chunk_added_not_the_lowest_index(store_factory):
    store = store_factory()
    store.add_chunks([chunk("a", 5, "added first", year=2026), chunk("a", 0, "added second", year=2027)])
    assert store.list_sources()[0].metadata["year"] == 2026


def test_list_sources_puts_ids_in_the_same_order_in_every_store(store_factory):
    store = store_factory()
    store.add_chunks([chunk(source, 0, "text") for source in ("é", "b", "Z", "a-1", "a_1", "ß")])
    assert [s.source_id for s in store.list_sources()] == ["Z", "a-1", "a_1", "b", "ß", "é"]


def test_delete_source_removes_only_that_source(store_factory):
    store = store_factory()
    seed(store)
    assert store.delete_source("renfe") == 2
    assert store.delete_source("renfe") == 0
    assert store.count() == 2
    assert {h.source_id for h in store.search(query("luggage"), k=10)} == {"fcdo"}


def test_readding_an_existing_chunk_is_rejected_until_the_source_is_deleted(store_factory):
    store = store_factory()
    seed(store)
    with pytest.raises(ValueError, match="delete the source"):
        store.add_chunks([chunk("renfe", 0, "duplicate")])
    assert store.count() == 4
    store.delete_source("renfe")
    store.add_chunks([chunk("renfe", 0, "replacement text about bicycles")])
    assert store.search(query("bicycles"), k=1)[0].text == "replacement text about bicycles"


def test_wrong_dimension_is_rejected(store_factory):
    store = store_factory()
    seed(store)
    with pytest.raises(ValueError, match="dimensions"):
        store.add_chunks([NewChunk("x", 0, "t", np.ones(8))])
    with pytest.raises(ValueError, match="dimensions"):
        store.search(np.ones(8))


def test_data_and_embedding_model_persist_on_reopen(store_factory):
    store = store_factory("model-a")
    seed(store)
    store.close()
    reopened = store_factory("model-a")
    assert reopened.count() == 4 and reopened.embedding_model == "model-a"
    assert reopened.search(query("passport"), k=1)[0].source_id == "fcdo"


def test_opening_with_a_different_embedding_model_is_an_error(store_factory):
    store = store_factory("model-a")
    seed(store)
    store.close()
    with pytest.raises(StoreModelMismatch, match="model-a"):
        store_factory("model-b")


def test_adding_after_a_search_is_visible(store_factory):
    store = store_factory()
    seed(store)
    store.search(query("luggage"))
    store.add_chunks([chunk("wikivoyage", 0, "tipping in restaurants is not expected")])
    assert store.search(query("tipping in restaurants"), k=1)[0].source_id == "wikivoyage"


def test_zero_query_vector_does_not_crash(store_factory):
    store = store_factory()
    seed(store)
    hits = store.search(np.zeros(64), k=2)
    assert len(hits) == 2 and all(h.score == 0.0 for h in hits)
