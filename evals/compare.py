"""Compare two saved runs of the same eval, question by question: python -m evals.compare <before.json> <after.json>."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from evals.common import EvalError

SAME = ("suite", "corpus", "snapshot", "golden_sha256")


def sign_test(better: int, worse: int) -> float:
    """Exact two-sided sign test over the questions that changed."""
    changed = better + worse
    tail = sum(math.comb(changed, i) for i in range(min(better, worse) + 1)) / 2**changed
    return min(1.0, 2 * tail)


def compare(before: dict, after: dict, k: int = 5) -> dict:
    """Which questions got better or worse. Retrieval: every passage found in the top k. Refusal: the right outcome."""
    for key in SAME:
        if before[key] != after[key]:
            raise EvalError(f"the runs differ in {key}: {before[key]} and {after[key]}")
    if before["suite"] == "retrieval" and k > min(before["mrr_depth"], after["mrr_depth"]):
        raise EvalError(f"k={k} is deeper than one of the runs searched")
    old, new = ({r["id"]: _passed(run["suite"], r, k) for r in run["results"]} for run in (before, after))
    if old.keys() != new.keys():
        raise EvalError(f"the runs cover different questions: {', '.join(sorted(old.keys() ^ new.keys()))}")
    better = [i for i in old if new[i] and not old[i]]
    worse = [i for i in old if old[i] and not new[i]]
    return {"questions": len(old), "before": sum(old.values()), "after": sum(new.values()),
            "better": better, "worse": worse, "p": sign_test(len(better), len(worse))}


def _passed(suite: str, result: dict, k: int) -> bool:
    if suite == "retrieval":
        return all(p["rank"] is not None and p["rank"] <= k for p in result["passages"])
    return result["correct"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.compare", description="Compare two saved runs of one eval.")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("-k", type=int, nargs="+", default=[5], help="retrieval: cut-offs to compare (default 5)")
    args = parser.parse_args(argv)
    try:
        before, after = (json.loads(path.read_text(encoding="utf-8")) for path in (args.before, args.after))
        for k in args.k if before["suite"] == "retrieval" else args.k[:1]:
            result = compare(before, after, k)
            label = f"every passage found, k={k}" if before["suite"] == "retrieval" else "right outcome"
            print(f"{label}: {result['before']}/{result['questions']} -> {result['after']}/{result['questions']}")
            print(f"  better: {_names(result['better'])}\n  worse:  {_names(result['worse'])}")
            print(f"  sign test p={result['p']:.3f}: {'clear effect' if result['p'] < 0.05 else 'no clear effect'}")
    except (EvalError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc!r}" if isinstance(exc, KeyError) else f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _names(ids: list[str]) -> str:
    return ", ".join(f"Q{i}" for i in ids) or "none"


if __name__ == "__main__":
    sys.exit(main())
