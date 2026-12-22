"""Compare two saved runs of the same eval, question by question: python -m evals.compare <before.json> <after.json>."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from evals.common import EvalError

SAME = ("suite", "corpus", "snapshot", "golden_sha256", "judge_model", "judge_prompt_sha256")  # judge: answers only


def sign_test(better: int, worse: int) -> float:
    """Exact two-sided sign test over the questions that changed."""
    changed = better + worse
    tail = sum(math.comb(changed, i) for i in range(min(better, worse) + 1)) / 2**changed
    return min(1.0, 2 * tail)


def compare(before: dict, after: dict, k: int = 5, characters: int | None = None) -> dict:
    """Which questions got better or worse. Refusal: the right outcome. Retrieval: every passage found in the top k,
    or in the chunks that fit in a number of characters, which is fair to runs with different chunk sizes."""
    for key in SAME:
        if before.get(key) != after.get(key):
            raise EvalError(f"the runs differ in {key}: {before.get(key)} and {after.get(key)}")
    if before["suite"] == "retrieval":
        if characters and characters > min(run.get("characters_searched", 0) for run in (before, after)):
            raise EvalError(f"one of the runs did not search {characters} characters")
        if not characters and k > min(before["mrr_depth"], after["mrr_depth"]):
            raise EvalError(f"k={k} is deeper than one of the runs searched")
    old, new = ({r["id"]: _passed(run["suite"], r, k, characters) for r in run["results"]} for run in (before, after))
    if old.keys() != new.keys():
        raise EvalError(f"the runs cover different questions: {', '.join(sorted(old.keys() ^ new.keys()))}")
    left_out = [i for i in old if old[i] is None or new[i] is None]  # not scored in one of the runs
    old, new = ({i: passed for i, passed in run.items() if i not in left_out} for run in (old, new))
    better = [i for i in old if new[i] and not old[i]]
    worse = [i for i in old if old[i] and not new[i]]
    return {"questions": len(old), "before": sum(old.values()), "after": sum(new.values()),
            "better": better, "worse": worse, "left_out": left_out, "p": sign_test(len(better), len(worse))}


def _passed(suite: str, result: dict, k: int, characters: int | None) -> bool | None:
    if suite == "retrieval" and characters:
        return all(p["characters"] is not None and p["characters"] <= characters for p in result["passages"])
    if suite == "retrieval":
        return all(p["rank"] is not None and p["rank"] <= k for p in result["passages"])
    return result["correct"]  # None when local-only text kept the question from being scored


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.compare", description="Compare two saved runs of one eval.")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("-k", type=int, nargs="+", default=[5], help="retrieval: cut-offs to compare (default 5)")
    parser.add_argument("--characters", type=int, nargs="+", default=[], metavar="N",
                        help="retrieval: compare the chunks that fit in N characters instead of the top k")
    args = parser.parse_args(argv)
    try:
        before, after = (json.loads(path.read_text(encoding="utf-8")) for path in (args.before, args.after))
        if before["suite"] != "retrieval":
            cuts = [("correct" if before["suite"] == "answers" else "right outcome", {})]
        elif args.characters:
            cuts = [(f"every passage found in {n} characters", {"characters": n}) for n in args.characters]
        else:
            cuts = [(f"every passage found, k={k}", {"k": k}) for k in args.k]
        for label, cut in cuts:
            result = compare(before, after, **cut)
            print(f"{label}: {result['before']}/{result['questions']} -> {result['after']}/{result['questions']}")
            print(f"  better: {_names(result['better'])}\n  worse:  {_names(result['worse'])}")
            if result["left_out"]:
                print(f"  left out, not scored in both runs: {_names(result['left_out'])}")
            print(f"  sign test p={result['p']:.3f}: {'clear effect' if result['p'] < 0.05 else 'no clear effect'}")
    except (EvalError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc!r}" if isinstance(exc, KeyError) else f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _names(ids: list[str]) -> str:
    return ", ".join(f"Q{i}" for i in ids) or "none"


if __name__ == "__main__":
    sys.exit(main())
