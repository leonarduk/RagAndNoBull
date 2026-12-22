"""Reranking: the setting, the client, the new order, and what must not change because of it."""
import datetime as dt

import pytest

from app.answer import ANSWERED, NOT_COVERED, answer_question
from app.fetch import fetch_source
from app.ingest import ingest_source
from app.providers import ConfigError, FakeGenerator, HashEmbedder, ProviderError, build_reranker, parse_config
from app.rag import RetrievalError, depth, rerank, retrieve
from app.sources import SourceEntry
from app.store import SQLiteStore
from evals.common import describe_search

EMBED = HashEmbedder()
PAGES = {
    "luggage": "Each passenger may carry three suitcases on the train.",
    "passport": "Your passport must be valid for three months after you leave.",
    "money": "Declare cash worth ten thousand euros or more at customs.",
}
QUESTION = "How many suitcases may each passenger carry?"


class Prefers:
    """Gives the text containing `word` the top score, and records what it was asked to score."""

    model_name = "fake-reranker"

    def __init__(self, word, candidates=3):
        self.word, self.candidates, self.calls = word, candidates, []

    def score(self, question, texts):
        self.calls.append((question, list(texts)))
        return [1.0 if self.word in text else 0.0 for text in texts]


@pytest.fixture
def store(tmp_path):
    s = SQLiteStore(":memory:", EMBED.index_name)
    for name, text in PAGES.items():
        entry = SourceEntry(id=name, title=name.title(), url=f"https://example.test/{name}", licence="OGL v3.0")
        fetch_source(entry, tmp_path, opener=lambda url, t=text: (t.encode(), "text/plain"), today=dt.date(2027, 1, 4))
        ingest_source(entry, tmp_path, s, EMBED)
    yield s
    s.close()


def config(rerank=20, url="http://127.0.0.1:8081/v1"):
    return parse_config({"providers": {"p": {"base_url": url, "api_key_fallback": "none"}},
                         "roles": {"rerank": {"provider": "p", "model": "m"}}, "search": {"rerank": rerank}})


def test_the_reranker_sets_the_order_and_keeps_the_similarity(store):
    found = retrieve(QUESTION, store, EMBED, k=3)
    assert found[0].source_id == "luggage"
    reranker = Prefers("customs")
    best = rerank(f" {QUESTION} ", found, reranker, k=2)
    assert [(c.rank, c.source_id) for c in best] == [(1, "money"), (2, "luggage")]  # a tie keeps the search order
    assert best[0].score == next(c.score for c in found if c.source_id == "money")
    assert reranker.calls == [(QUESTION, [c.text for c in found])]


def test_without_a_reranker_nothing_changes(store):
    found = retrieve(QUESTION, store, EMBED, k=3)
    assert rerank(QUESTION, found, None, k=2) == found[:2] and depth(5, None) == 5


def test_chunks_past_the_limit_are_not_scored_and_come_last(store):
    found = retrieve(QUESTION, store, EMBED, k=3)
    reranker = Prefers(found[1].text, candidates=2)
    best = rerank(QUESTION, found, reranker, k=3)
    assert [c.source_id for c in best] == [found[1].source_id, found[0].source_id, found[2].source_id]
    assert len(reranker.calls[0][1]) == 2


def test_a_k_below_one_is_still_an_error(store):
    with pytest.raises(RetrievalError, match="at least 1"):
        retrieve(QUESTION, store, EMBED, depth(0, Prefers("x")))


def test_answers_use_the_new_order_but_the_relevance_check_does_not(store):
    generator = FakeGenerator(["Declare it [1]."])
    best_score = retrieve(QUESTION, store, EMBED, k=1)[0].score
    answer = answer_question(QUESTION, store, EMBED, generator, k=1, min_score=best_score, reranker=Prefers("customs"))
    assert answer.status == ANSWERED and answer.citations[0].chunk.source_id == "money"
    assert answer.citations[0].chunk.score < best_score  # would have been refused if checked after reranking

    unused = Prefers("customs")
    refused = answer_question(QUESTION, store, EMBED, generator, k=1, min_score=best_score + 0.01, reranker=unused)
    assert refused.status == NOT_COVERED and len(refused.chunks) == 1 and unused.calls == []


def test_the_relevance_check_is_the_same_with_hybrid_search(store):
    class Blind(HashEmbedder):
        def embed_query(self, text):  # points at the luggage page whatever is asked
            return super().embed_query(PAGES["luggage"])

    first = retrieve("customs?", store, Blind(), k=1, hybrid=True)[0]
    closest = retrieve("customs?", store, Blind(), k=1)[0]
    assert first.score < closest.score  # keywords put another chunk first, so the closest one is outside the top 1
    for reranker in (None, Prefers("customs")):
        answer = answer_question("customs?", store, Blind(), FakeGenerator(["Yes [1]."]), k=1, min_score=closest.score,
                                 hybrid=True, reranker=reranker)
        assert answer.status == NOT_COVERED


def test_the_client_puts_scores_back_in_the_order_given():
    sent = []

    def transport(url, headers, payload):
        sent.append((url, payload))
        return {"results": [{"index": 1, "relevance_score": 4.1}, {"index": 0, "relevance_score": -11}]}

    reranker = build_reranker(config(), transport)
    assert reranker.candidates == 20 and reranker.score("q", ["a", "b"]) == [-11.0, 4.1]
    assert sent == [("http://127.0.0.1:8081/v1/rerank", {"model": "m", "query": "q", "documents": ["a", "b"]})]
    assert reranker.score("q", []) == [] and len(sent) == 1


@pytest.mark.parametrize("reply, message", [
    ({"results": [{"index": 0, "relevance_score": 1}]}, "1 scores for 2 texts"),
    ({"error": "no"}, "unexpected reply"),
])
def test_an_incomplete_reply_is_an_error(reply, message):
    with pytest.raises(ProviderError, match=message):
        build_reranker(config(), lambda *args: reply).score("q", ["a", "b"])


def test_reranking_is_off_unless_set_and_needs_a_local_model():
    assert parse_config({}).rerank == 0 and build_reranker(config(rerank=0)) is None and build_reranker(None) is None
    with pytest.raises(ConfigError, match="must run on this computer"):
        build_reranker(config(url="https://api.example.test/v1"))
    with pytest.raises(ConfigError, match="no provider assigned to role 'rerank'"):
        build_reranker(parse_config({"search": {"rerank": 20}}))
    for bad in (True, -1, 2.5, "20"):
        with pytest.raises(ConfigError, match="search: rerank must be a whole number"):
            config(rerank=bad)


def test_saved_results_say_how_the_chunks_were_found():
    assert describe_search(False, None) == "vector" and describe_search(True, None) == "hybrid"
    assert describe_search(False, Prefers("x", 20)) == "vector, top 20 reranked by fake-reranker"
