"""Command line: python -m evals <corpus>. Runs the retrieval eval and saves the details in evals/output/."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from app.cli import embedder_and_index
from app.golden import GoldenError
from app.providers import ConfigError, ProviderError
from app.rag import RetrievalError
from app.snapshot import SnapshotError
from app.store import SQLiteStore, StoreModelMismatch
from evals.retrieval import EvalError, QuestionResult, evaluate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals", description="Score retrieval against the golden set.")
    parser.add_argument("corpus", help="corpus folder, for example travel")
    parser.add_argument("-k", type=int, nargs="+", default=[1, 3, 5, 10], help="cut-offs to report (default 1 3 5 10)")
    parser.add_argument("--include-unverified", action="store_true", help="debugging only: also run unchecked questions")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--output", default="evals/output", help="folder for the detailed results")
    parser.add_argument("--embedder", choices=["configured", "hash"], default="configured",
                        help="must match the embedder the index was built with")
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except (ConfigError, ProviderError, SnapshotError, GoldenError, RetrievalError, StoreModelMismatch, EvalError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(args) -> int:
    corpus = Path(args.corpus)
    embedder, store_path, config = embedder_and_index(corpus, args)
    if not store_path.exists():
        raise RetrievalError(f"{store_path} not found: run ingest first")
    store = SQLiteStore(store_path, embedder.index_name)
    try:
        summary, results = evaluate(corpus, store, embedder, args.k, args.data_root, args.include_unverified)
    finally:
        store.close()
    now = dt.datetime.now(dt.timezone.utc)
    summary = {"run_at": now.isoformat(timespec="seconds"),
               "provider": config.role("embed").profile.name if config else "hash (dry run)", **summary}
    summary["publishable"] = summary["publishable"] and config is not None
    _print(summary, results)
    path = Path(args.output) / corpus.name / f"retrieval-{now:%Y%m%dT%H%M%S%fZ}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**summary, "results": [_details(r) for r in results]}, indent=2) + "\n", encoding="utf-8")
    print(f"\ndetails: {path}")
    return 0


def _print(summary: dict, results: list[QuestionResult]) -> None:
    total = summary["questions"]
    print(f"snapshot {summary['snapshot']}, golden set {summary['golden_sha256']}, provider {summary['provider']}, "
          f"model {summary['embedding_model']}, {summary['chunks_in_index']} chunks")
    print(f"{total} questions, {summary['passages']} passages, {summary['unverified_skipped']} unverified questions skipped")
    if not summary["publishable"]:
        print("DEBUG RUN: unverified questions or the dry-run embedder. Do not publish these numbers.")
    print("\n  k  recall  every passage found  95% interval  characters")
    for row in summary["at_k"]:
        low, high = row["complete_interval"]
        found = f"{row['complete']}/{total}"
        print(f"{row['k']:>3}  {row['recall']:>6.3f}  {found:>19}  {f'{low:.0%}-{high:.0%}':>12}  {row['mean_characters']:>10}")
    print(f"\nMRR@{summary['mrr_depth']}: {summary['mrr']:.3f}\n\nrank at which each needed passage is complete:")
    for result in results:
        ranks = ", ".join(str(p.rank) if p.rank else f"not found ({int(p.coverage * 100)}% covered)" for p in result.passages)
        print(f"  Q{result.id}: {ranks}")


def _details(result: QuestionResult) -> dict:
    """Ids and scores only: chunk text may come from sources that must not be republished."""
    return {
        "id": result.id,
        "verified": result.verified,
        "reciprocal_rank": result.reciprocal_rank,
        "passages": [{"rank": p.rank, "coverage": round(p.coverage, 3)} for p in result.passages],
        "chunks": [{"source_id": c.source_id, "chunk_index": c.chunk_index, "score": round(c.score, 4)} for c in result.chunks],
    }


if __name__ == "__main__":
    sys.exit(main())
