"""The free evals, run on a release: search, and whether it answers or refuses when it should.

Only counts and question numbers are saved, never an answer, because this file is shown to visitors.
"""
from __future__ import annotations

import datetime as dt

from app.store import SQLiteStore
from evals import refusal, retrieval
from evals.common import proportion
from showcase.release import Release
from showcase.service import K, Models


def measure(release: Release, models: Models, search_only: bool = False, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    store = SQLiteStore(release.index, models.embedder.index_name)
    shared = {"data_root": release.data_root, "hybrid": models.hybrid, "reranker": models.reranker}
    try:
        about, found = retrieval.evaluate(release.corpus_dir, store, models.embedder, (K,), **shared)
        out = {"run_at": now.isoformat(timespec="seconds"), "snapshot": about["snapshot"], "golden_sha256": about["golden_sha256"],
               "embedding_model": about["embedding_model"], "search_settings": about["search"], "k": K,
               "questions_lost": release.read("release.json")["questions_lost"],
               "search": _part({r.id: r.recall(K) == 1 for r in found})}
        if not search_only:
            about, asked = refusal.evaluate(release.corpus_dir, store, models.embedder, models.generator, K, models.min_score, **shared)
            out |= {"generation_model": about["generation_model"], "prompt_sha256": about["prompt_sha256"],
                    "refused_when_it_should": about["refusal_recall"], "refused_when_it_should_not": about["false_refusals"],
                    "rejected": about["rejected"], "seconds_per_answer": about["mean_seconds_per_model_call"],
                    "outcomes": _part({r.id: r.correct for r in asked})}
    finally:
        store.close()
    return out


def _part(passed: dict[str, bool]) -> dict:
    return {**proportion(sum(passed.values()), len(passed)), "passed": passed}
