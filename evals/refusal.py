"""Refusal eval: does ask refuse what the sources cannot answer, and answer what they can?

Both mistakes count. A system that refuses everything catches every unanswerable question, so wrongly refused
questions are reported next to it. This checks only whether a question was answered, not whether the answer is right.
"""
from __future__ import annotations

import hashlib
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.answer import ANSWERED, BLOCKED, LIVE_DATA, NOT_COVERED, REJECTED, SYSTEM_PROMPT, Answer, answer_question
from app.live_data import load_live_data
from app.providers import Embedder, Generator, Reranker
from app.snapshot import check_manifest
from app.sources import community_ids, shareable_ids
from app.store import Store
from app.trace import Tracing
from evals.common import check_index, describe_search, file_hash, proportion, select_rows

ANSWER, REFUSE = "answer", "refuse"


@dataclass(frozen=True)
class RefusalResult:
    id: str
    question: str
    verified: bool
    expected: str  # ANSWER or REFUSE
    answer: Answer
    seconds: float
    tokens: int | None  # prompt and reply; None when the model was not asked or did not say

    @property
    def refused(self) -> bool:
        """A clean refusal. A rejected reply is an error, so it counts as neither a refusal nor an answer."""
        return self.answer.status in (LIVE_DATA, NOT_COVERED)

    @property
    def correct(self) -> bool:
        return self.refused if self.expected == REFUSE else self.answer.status == ANSWERED

    @property
    def blocked(self) -> bool:
        """Never put to the model, so neither right nor wrong. Left out of the scores and counted on its own."""
        return self.answer.status == BLOCKED

    @property
    def outcome(self) -> str:
        """The status, and for "not covered" which step decided it."""
        if self.answer.status == NOT_COVERED:
            return "not covered (model)" if self.answer.model else "not covered (relevance)"
        return self.answer.status.replace("_", " ")


def evaluate(
    corpus_dir: str | Path,
    store: Store,
    embedder: Embedder,
    generator: Generator,
    k: int = 10,
    min_score: float | None = None,
    data_root: str | Path = "data",
    include_unverified: bool = False,
    hybrid: bool = False,
    reranker: Reranker | None = None,
    tracing: Tracing | None = None,
) -> tuple[dict, list[RefusalResult]]:
    """Ask every eligible golden question. Rows marked "unclear" and held-out rows are left out."""
    tracing = tracing or Tracing()
    corpus_dir = Path(corpus_dir)
    manifest = check_manifest(corpus_dir, data_root)
    check_index(store, manifest)
    rows, skipped = select_rows(corpus_dir, {"yes", "no"}, include_unverified)
    live_data, community, shareable = load_live_data(corpus_dir), community_ids(corpus_dir), shareable_ids(corpus_dir)
    results = []
    for row in rows:
        started = time.perf_counter()
        with tracing.question(corpus=corpus_dir.name, entry="eval", golden_id=row["id"], k=k, min_score=min_score) as trace:
            answer = answer_question(row["question"], store, embedder, generator, k, live_data, min_score, community, hybrid,
                                     shareable, reranker, trace)
            trace.finish(answer)
        seconds = time.perf_counter() - started
        usage = getattr(generator, "last_usage", None) or {}
        results.append(RefusalResult(row["id"], row["question"], row["verified"] == "yes",
                                     ANSWER if row["answerable"] == "yes" else REFUSE, answer, seconds,
                                     usage.get("total_tokens") if answer.model else None))
    settings = corpus_dir / "settings.yaml"
    summary = {
        "corpus": corpus_dir.name,
        "snapshot": manifest["snapshot"],
        "golden_sha256": file_hash(corpus_dir / "golden.csv"),
        "settings_sha256": file_hash(settings) if settings.exists() else None,
        "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12],
        "embedding_model": embedder.index_name,
        "generation_model": generator.model_name,
        "k": k,
        "min_score": min_score,
        "search": describe_search(hybrid, reranker),
        "publishable": all(result.verified for result in results),
        "unverified_skipped": skipped,
        **summarise(results),
    }
    return summary, results


def summarise(results: Sequence[RefusalResult]) -> dict:
    should_refuse = [r for r in results if r.expected == REFUSE and not r.blocked]
    should_answer = [r for r in results if r.expected == ANSWER and not r.blocked]
    refused = [r for r in results if r.refused]
    asked = [r for r in results if r.answer.model]
    tokens = [r.tokens for r in asked if r.tokens is not None]
    return {
        "questions": len(results),
        "refusal_recall": proportion(sum(r.refused for r in should_refuse), len(should_refuse)),
        "refusal_precision": proportion(sum(r.expected == REFUSE for r in refused), len(refused)),
        "false_refusals": proportion(sum(r.refused for r in should_answer), len(should_answer)),
        "blocked": sum(r.blocked for r in results),
        "rejected": sum(r.answer.status == REJECTED for r in results),
        "model_calls": len(asked),
        "mean_seconds_per_model_call": round(sum(r.seconds for r in asked) / len(asked), 2) if asked else None,
        "total_tokens": sum(tokens) if tokens else None,
    }
