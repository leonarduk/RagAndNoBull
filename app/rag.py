"""Retrieval: a question in, the best-matching chunks out, each with what a citation needs.

Answers and refusals (Session 4) build on this.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from app.keywords import bm25, fuse
from app.providers import Embedder, Reranker
from app.store import Filters, SearchHit, Store
from app.trace import Trace


class RetrievalError(Exception):
    """The question or the index cannot be searched."""


@dataclass(frozen=True)
class RetrievedChunk:
    rank: int  # 1 is the best match
    score: float  # cosine similarity, also after reranking; only comparable within one embedding model
    source_id: str
    chunk_index: int
    text: str
    start: int  # offsets into the converted page, for scoring against golden passages
    end: int
    title: str
    url: str
    licence: str
    retrieved_on: str
    content_sha256: str  # the exact download this chunk came from


def retrieve(question: str, store: Store, embedder: Embedder, k: int = 5, filters: Filters | None = None,
             hybrid: bool = False, trace: Trace | None = None) -> list[RetrievedChunk]:
    """The k chunks closest to the question, best first. Fewer if the index (or the filter) holds fewer.

    `hybrid` merges in a keyword search. The order then no longer follows `score`, which stays the cosine similarity.

    Always returns the nearest chunks, however poor the match: deciding whether they are relevant enough is
    the caller's job.
    """
    question = question.strip()
    if not question:
        raise RetrievalError("the question is empty")
    if k < 1:
        raise RetrievalError(f"k must be at least 1, not {k}")
    if store.embedding_model != embedder.index_name:
        raise RetrievalError(f"the index was built with '{store.embedding_model}', not '{embedder.index_name}'")
    if not store.count():
        raise RetrievalError("the index is empty: run ingest first")
    trace = trace or Trace()
    with trace.step("embed"):
        query = embedder.embed_query(question)
    with trace.step("search"):
        hits = store.search(query, store.count() if hybrid else k, filters)
        if hybrid:
            hits = _merge_keywords(question, hits)[:k]
    return [_with_source(rank, hit) for rank, hit in enumerate(hits, start=1)]


def depth(k: int, reranker: Reranker | None) -> int:
    """How many chunks to retrieve so that rerank can return the best k."""
    return max(k, reranker.candidates) if reranker and k > 0 else k  # retrieve reports a k below 1


def rerank(question: str, chunks: Sequence[RetrievedChunk], reranker: Reranker | None, k: int,
           trace: Trace | None = None) -> list[RetrievedChunk]:
    """The best k of the retrieved chunks, in the reranker's order. Without a reranker, the first k as they are.

    Chunks past the reranker's limit are not scored and follow the others in their own order. `score` is unchanged.
    """
    if reranker is None:
        return list(chunks[:k])
    scored, rest = chunks[: reranker.candidates], chunks[reranker.candidates :]
    with (trace or Trace()).step("rerank"):
        scores = reranker.score(question.strip(), [chunk.text for chunk in scored])
    order = sorted(range(len(scored)), key=lambda i: -scores[i])  # a tie keeps the search order
    return [replace(chunk, rank=rank) for rank, chunk in enumerate([*(scored[i] for i in order), *rest][:k], start=1)]


def describe_search(hybrid: bool, reranker: Reranker | None) -> str:
    """How the chunks were found, for traces and saved results."""
    kind = "hybrid" if hybrid else "vector"
    return f"{kind}, top {reranker.candidates} reranked by {reranker.model_name}" if reranker else kind


def _merge_keywords(question: str, hits: list[SearchHit]) -> list[SearchHit]:
    """Reads every chunk's text for each question, which is fine for a few thousand chunks."""
    scores = bm25(question, [hit.text for hit in hits])
    by_keyword = sorted((i for i, score in enumerate(scores) if score > 0), key=lambda i: -scores[i])
    order = fuse(range(len(hits)), by_keyword)
    return [hits[i] for i in order + sorted(set(range(len(hits))) - set(order))]


def _with_source(rank: int, hit: SearchHit) -> RetrievedChunk:
    meta = hit.metadata
    return RetrievedChunk(
        rank=rank,
        score=hit.score,
        source_id=hit.source_id,
        chunk_index=hit.chunk_index,
        text=hit.text,
        start=meta["start"],
        end=meta["end"],
        title=meta["title"],
        url=meta["url"],
        licence=meta["licence"],
        retrieved_on=meta["retrieved_on"],
        content_sha256=meta["content_sha256"],
    )
