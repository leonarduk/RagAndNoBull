"""Retrieval eval: does search return the passages that answer each golden question?

A passage counts as found at rank r when the top r chunks from one accepted source together cover all of it.
Part of a passage is not a hit, because half a rule is not an answer.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from app.documents import read_document
from app.fetch import read_meta
from app.golden import Passage, load_golden, parse_passages
from app.providers import Embedder
from app.rag import RetrievedChunk, retrieve
from app.snapshot import check_manifest
from app.sources import corpus_raw_dir
from app.store import Store

Span = tuple[str, int, int]  # source_id, start, end


class EvalError(Exception):
    """The eval cannot give a trustworthy result."""


@dataclass(frozen=True)
class PassageResult:
    rank: int | None  # how many chunks it takes to cover the whole passage; None if the results never do
    coverage: float  # best share of the passage covered by all retrieved chunks, 0 to 1


@dataclass(frozen=True)
class QuestionResult:
    id: str
    question: str
    verified: bool
    passages: list[PassageResult]
    chunks: list[RetrievedChunk]

    def recall(self, k: int) -> float:
        """Share of the needed passages found in the top k."""
        return sum(p.rank is not None and p.rank <= k for p in self.passages) / len(self.passages)

    @property
    def reciprocal_rank(self) -> float:
        """1 / the rank at which the first needed passage is complete, 0 if none is."""
        ranks = [p.rank for p in self.passages if p.rank is not None]
        return 1 / min(ranks) if ranks else 0.0


def score_passage(alternatives: Sequence[Span], document: dict[str, str], chunks: Sequence[RetrievedChunk]) -> PassageResult:
    """Score one needed passage. Text from two alternatives is never combined into one hit."""
    best_rank, best_coverage = None, 0.0
    for source_id, start, end in alternatives:
        # Chunk edges are trimmed, so whitespace between two chunks does not count as missing.
        wanted = {i for i in range(start, end) if not document[source_id][i].isspace()}
        missing = set(wanted)
        for chunk in chunks:
            if chunk.source_id != source_id:
                continue
            missing.difference_update(range(chunk.start, chunk.end))
            if not missing:
                best_rank = min(best_rank or chunk.rank, chunk.rank)
                break
        best_coverage = max(best_coverage, 1 - len(missing) / len(wanted))
    return PassageResult(best_rank, best_coverage)


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson interval for a proportion."""
    p, scale = successes / total, 1 + z * z / total
    centre = (p + z * z / (2 * total)) / scale
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / scale
    return max(0.0, centre - margin), min(1.0, centre + margin)


def evaluate(
    corpus_dir: str | Path,
    store: Store,
    embedder: Embedder,
    ks: Sequence[int] = (1, 3, 5, 10),
    data_root: str | Path = "data",
    include_unverified: bool = False,
) -> tuple[dict, list[QuestionResult]]:
    """Run every eligible golden question. Returns the summary and the result for each question.

    Held-out questions are never run here.
    """
    if not ks or min(ks) < 1:
        raise EvalError("every k must be at least 1")
    ks = sorted(set(ks))
    corpus_dir = Path(corpus_dir)
    manifest = check_manifest(corpus_dir, data_root)
    _check_index(store, manifest)
    answerable = [row for row in load_golden(corpus_dir) if row["answerable"] == "yes" and row["held_out"] in ("", "no")]
    rows = [row for row in answerable if include_unverified or row["verified"] == "yes"]
    if not rows:
        raise EvalError(f"no verified answerable questions in {corpus_dir / 'golden.csv'} "
                        f"({len(answerable)} unverified; --include-unverified runs them for debugging)")

    raw_dir = corpus_raw_dir(corpus_dir, data_root)
    documents = {s["id"]: read_document(raw_dir / read_meta(raw_dir, s["id"])["file"]).text for s in manifest["sources"]}
    results = [_run(row, documents, store, embedder, ks[-1]) for row in rows]
    summary = {
        "corpus": corpus_dir.name,
        "snapshot": manifest["snapshot"],
        "golden_sha256": hashlib.sha256((corpus_dir / "golden.csv").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12],
        "embedding_model": embedder.index_name,
        "chunks_in_index": store.count(),
        "publishable": all(result.verified for result in results),
        "unverified_skipped": len(answerable) - len(rows),
        **summarise(results, ks),
    }
    return summary, results


def summarise(results: Sequence[QuestionResult], ks: Sequence[int]) -> dict:
    total = len(results)
    at_k = []
    for k in ks:
        complete = sum(result.recall(k) == 1 for result in results)
        low, high = wilson(complete, total)
        at_k.append({
            "k": k,
            "recall": sum(result.recall(k) for result in results) / total,
            "complete": complete,
            "complete_interval": [low, high],
            # Runs with different chunk sizes are only comparable at a similar amount of text.
            "mean_characters": round(sum(len(c.text) for r in results for c in r.chunks[:k]) / total),
        })
    return {
        "questions": total,
        "passages": sum(len(result.passages) for result in results),
        "mrr": sum(result.reciprocal_rank for result in results) / total,
        "mrr_depth": ks[-1],
        "at_k": at_k,
    }


def _run(row: dict, documents: dict[str, str], store: Store, embedder: Embedder, depth: int) -> QuestionResult:
    needed = parse_passages(row["expected_snippet"])
    if not needed:
        raise EvalError(f"Q{row['id']} is answerable but has no expected passage")
    chunks = retrieve(row["question"], store, embedder, depth)
    for chunk in chunks:
        if documents[chunk.source_id][chunk.start : chunk.end] != chunk.text:
            raise EvalError(f"the index does not match the converted text of {chunk.source_id}: run ingest again")
    passages = [score_passage([_locate(p, documents) for p in alternatives], documents, chunks) for alternatives in needed]
    return QuestionResult(row["id"], row["question"], row["verified"] == "yes", passages, chunks)


def _locate(passage: Passage, documents: dict[str, str]) -> Span:
    if passage.source_id not in documents:
        raise EvalError(f"golden passage from unknown source {passage.source_id}")
    return (passage.source_id, *passage.span(documents[passage.source_id]))


def _check_index(store: Store, manifest: dict) -> None:
    indexed = {source.source_id: source.metadata.get("content_sha256") for source in store.list_sources()}
    expected = {source["id"]: source["sha256"] for source in manifest["sources"]}
    wrong = sorted(key for key in indexed.keys() | expected.keys() if indexed.get(key) != expected.get(key))
    if wrong:
        raise EvalError(f"the index does not match snapshot {manifest['snapshot']}: {', '.join(wrong)}. Run ingest again")
