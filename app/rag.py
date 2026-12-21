"""Retrieval: a question in, the best-matching chunks out, each with what a citation needs.

Answers and refusals (Session 4) build on this.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.providers import Embedder
from app.store import Filters, SearchHit, Store


class RetrievalError(Exception):
    """The question or the index cannot be searched."""


@dataclass(frozen=True)
class RetrievedChunk:
    rank: int  # 1 is the best match
    score: float  # cosine similarity; only comparable within one embedding model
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


def retrieve(question: str, store: Store, embedder: Embedder, k: int = 5, filters: Filters | None = None) -> list[RetrievedChunk]:
    """The k chunks closest to the question, best first. Fewer if the index (or the filter) holds fewer.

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
    hits = store.search(embedder.embed_query(question), k, filters)
    return [_with_source(rank, hit) for rank, hit in enumerate(hits, start=1)]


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
