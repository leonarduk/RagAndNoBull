"""Retrieval eval: does search return the passages that answer each golden question?

A passage counts as found at rank r when the top r chunks from one accepted source together cover all of it.
Part of a passage is not a hit, because half a rule is not an answer.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.documents import read_document
from app.fetch import read_meta
from app.golden import Passage, parse_passages
from app.providers import Embedder, Reranker
from app.rag import RetrievedChunk, depth, rerank, retrieve
from app.snapshot import check_manifest
from app.sources import corpus_raw_dir
from app.store import Store
from evals.common import (  # EvalError and wilson: also imported from here
    EvalError,
    check_index,
    describe_search,
    file_hash,
    select_rows,
    wilson,
)

Span = tuple[str, int, int]  # source_id, start, end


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

    def characters(self, rank: int | None) -> int | None:
        """How much text the top `rank` chunks hold."""
        return None if rank is None else sum(len(chunk.text) for chunk in self.chunks[:rank])

    def complete_within(self, budget: int) -> bool:
        """Whether the chunks that fit in `budget` characters hold every needed passage."""
        return all(p.rank is not None and self.characters(p.rank) <= budget for p in self.passages)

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


def evaluate(
    corpus_dir: str | Path,
    store: Store,
    embedder: Embedder,
    ks: Sequence[int] = (1, 3, 5, 10),
    data_root: str | Path = "data",
    include_unverified: bool = False,
    budgets: Sequence[int] = (),
    hybrid: bool = False,
    reranker: Reranker | None = None,
) -> tuple[dict, list[QuestionResult]]:
    """Run every eligible golden question. Returns the summary and the result for each question.

    `budgets` also scores the chunks that fit in a number of characters, which is fair to different chunk sizes.

    Held-out questions are never run here.
    """
    if not ks or min(ks) < 1:
        raise EvalError("every k must be at least 1")
    ks = sorted(set(ks))
    corpus_dir = Path(corpus_dir)
    manifest = check_manifest(corpus_dir, data_root)
    check_index(store, manifest)
    rows, skipped = select_rows(corpus_dir, {"yes"}, include_unverified)

    raw_dir = corpus_raw_dir(corpus_dir, data_root)
    documents = {s["id"]: read_document(raw_dir / read_meta(raw_dir, s["id"])["file"]).text for s in manifest["sources"]}
    results = [score_question(row, parse_passages(row["expected_snippet"]), documents, store, embedder, ks[-1], hybrid, reranker)
               for row in rows]
    summary = {
        "corpus": corpus_dir.name,
        "snapshot": manifest["snapshot"],
        "golden_sha256": file_hash(corpus_dir / "golden.csv"),
        "embedding_model": embedder.index_name,
        "search": describe_search(hybrid, reranker),
        "chunks_in_index": store.count(),
        "publishable": all(result.verified for result in results),
        "unverified_skipped": skipped,
        **summarise(results, ks, budgets),
    }
    return summary, results


def summarise(results: Sequence[QuestionResult], ks: Sequence[int], budgets: Sequence[int] = ()) -> dict:
    total = len(results)
    searched = min(result.characters(len(result.chunks)) for result in results)
    if budgets and max(budgets) > searched:
        raise EvalError(f"only {searched} characters were searched for some questions: raise -k to fill {max(budgets)}")
    within = []
    for budget in sorted(set(budgets)):
        complete = sum(result.complete_within(budget) for result in results)
        within.append({"characters": budget, "complete": complete, "complete_interval": list(wilson(complete, total))})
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
        "characters_searched": searched,
        "within_characters": within,
    }


def score_question(row: dict, needed: list[list[Passage]], documents: dict[str, str], store: Store, embedder: Embedder, k: int,
                   hybrid: bool = False, reranker: Reranker | None = None) -> QuestionResult:
    """Search for one question and score the passages it needs. `documents` is the converted text of each source."""
    if not needed:
        raise EvalError(f"Q{row['id']} is answerable but has no expected passage")
    found = retrieve(row["question"], store, embedder, depth(k, reranker), hybrid=hybrid)
    chunks = rerank(row["question"], found, reranker, k)
    for chunk in chunks:
        if documents[chunk.source_id][chunk.start : chunk.end] != chunk.text:
            raise EvalError(f"the index does not match the converted text of {chunk.source_id}: run ingest again")
    passages = [score_passage([_locate(p, documents) for p in alternatives], documents, chunks) for alternatives in needed]
    return QuestionResult(row["id"], row["question"], row["verified"] == "yes", passages, chunks)


def _locate(passage: Passage, documents: dict[str, str]) -> Span:
    if passage.source_id not in documents:
        raise EvalError(f"golden passage from unknown source {passage.source_id}")
    return (passage.source_id, *passage.span(documents[passage.source_id]))
