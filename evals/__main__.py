"""Command line: python -m evals <corpus> [retrieval | refusal | answers]. Saves the details in evals/output/."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import yaml

from app.cli import configured_reranker, embedder_and_index, open_index
from app.golden import GoldenError
from app.live_data import LiveDataError
from app.providers import ConfigError, Generator, ProviderError, build_generator, check_role, load_config
from app.rag import RetrievalError
from app.snapshot import SnapshotError
from app.sources import SourceError
from app.store import StoreError
from app.trace import TraceStore, Tracing
from evals import answers, refusal, retrieval, trace_check
from evals.common import EvalError


def main(argv: list[str] | None = None, generator: Generator | None = None, judge: Generator | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals", description="Score the pipeline against the golden set.")
    parser.add_argument("corpus", help="corpus folder, for example travel")
    parser.add_argument("suite", nargs="?", choices=["retrieval", "refusal", "answers"], default="retrieval",
                        help="retrieval (default) scores search only; refusal asks the model every question; "
                             "answers also has a second model judge the replies")
    parser.add_argument("-k", type=int, nargs="+",
                        help="retrieval: cut-offs to report (default 1 3 5 10); refusal and answers: chunks per question (default 10)")
    parser.add_argument("--characters", type=int, nargs="+", default=[], metavar="N",
                        help="retrieval: also score the chunks that fit in N characters, to compare chunk sizes fairly")
    parser.add_argument("--include-unverified", action="store_true", help="debugging only: also run unchecked questions")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--data-root", default="data")
    parser.add_argument("--output", default="evals/output", help="folder for the detailed results")
    parser.add_argument("--embedder", choices=["configured", "hash"], default="configured",
                        help="must match the embedder the index was built with")
    args = parser.parse_args(argv)
    if args.suite != "retrieval" and args.k and len(args.k) > 1:
        parser.error(f"the {args.suite} eval takes one value for -k")
    try:
        return _run(args, generator, judge)
    except (ConfigError, ProviderError, SnapshotError, GoldenError, RetrievalError, LiveDataError, StoreError,
            SourceError, EvalError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(args, generator: Generator | None, judge: Generator | None) -> int:
    corpus = Path(args.corpus)
    embedder, store_path, config = embedder_and_index(corpus, args)
    providers = {"provider": config.role("embed").profile.name if config else "hash (dry run)"}
    real_models = config is not None
    hybrid, reranker = bool(config and config.hybrid), configured_reranker(config)
    if reranker:
        providers["rerank_provider"] = config.role("rerank").profile.name
    now = dt.datetime.now(dt.timezone.utc)
    path = Path(args.output) / corpus.name / f"{args.suite}-{now:%Y%m%dT%H%M%S%fZ}.json"
    traces = TraceStore(path.with_suffix(".traces.sqlite"))  # not with your own questions, which it would swamp in the counts
    store = open_index(store_path, embedder)
    try:
        if args.suite != "retrieval":
            if generator is None:
                role = (config or load_config(args.config)).role("generate")
                print(check_role(role, probe=True))
                generator = build_generator(config or load_config(args.config))
                providers |= {"generation_provider": role.profile.name, "reasoning_effort": role.reasoning_effort}
            else:
                real_models = False
            min_score = config.role("embed").min_score if config else None
            settings = ((args.k or [10])[0], min_score, args.data_root, args.include_unverified, hybrid, reranker)
            if args.suite == "refusal":
                summary, results = refusal.evaluate(corpus, store, embedder, generator, *settings, Tracing(traces))
            else:
                make_judge = lambda: judge
                if judge is None:
                    judging = config or load_config(args.config)
                    print(check_role(judging.role("judge"), probe=True))
                    make_judge = lambda: build_generator(judging, "judge")
                    providers["judge_provider"] = judging.role("judge").profile.name
                else:
                    real_models = False
                summary, results = answers.evaluate(corpus, store, embedder, generator, make_judge, *settings)
        else:
            summary, results = retrieval.evaluate(corpus, store, embedder, args.k or [1, 3, 5, 10], args.data_root,
                                                  args.include_unverified, args.characters, hybrid, reranker)
    finally:
        store.close()
    summary = {"suite": args.suite, "run_at": now.isoformat(timespec="seconds"), **providers, **summary}
    summary["publishable"] = summary["publishable"] and real_models
    show, details = {"retrieval": (_print_retrieval, _retrieval_details), "refusal": (_print_refusal, _refusal_details),
                     "answers": (_print_answers, _answer_details)}[args.suite]
    print(f"snapshot {summary['snapshot']}, golden set {summary['golden_sha256']}, provider {summary['provider']}, "
          f"model {summary['embedding_model']}, {summary['search']} search")
    if not summary["publishable"]:
        print("DEBUG RUN: unverified questions or a stand-in model. Do not publish these numbers.")
    show(summary, results)
    if args.suite == "refusal":
        problems = trace_check.differences(traces, results)
        summary["traces_agree"] = len(results) - len(problems)
        print(f"\ntraces that say the same as this eval: {summary['traces_agree']} of {len(results)}  ({traces.path})")
        for problem in problems:
            print(f"  {problem}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**summary, "results": [details(r) for r in results]}, indent=2) + "\n", encoding="utf-8")
    print(f"\ndetails: {path}")
    return 0


def _print_retrieval(summary: dict, results: list[retrieval.QuestionResult]) -> None:
    total = summary["questions"]
    print(f"{total} questions, {summary['passages']} passages, {summary['chunks_in_index']} chunks in the index, "
          f"{summary['unverified_skipped']} unverified questions skipped")
    print("\n  k  recall  every passage found  95% interval  characters")
    for row in summary["at_k"]:
        low, high = row["complete_interval"]
        found = f"{row['complete']}/{total}"
        print(f"{row['k']:>3}  {row['recall']:>6.3f}  {found:>19}  {f'{low:.0%}-{high:.0%}':>12}  {row['mean_characters']:>10}")
    for row in summary["within_characters"]:
        low, high = row["complete_interval"]
        print(f"within {row['characters']} characters: every passage found for {row['complete']}/{total}, {low:.0%}-{high:.0%}")
    print(f"\nMRR@{summary['mrr_depth']}: {summary['mrr']:.3f}\n\nrank at which each needed passage is complete:")
    for result in results:
        ranks = ", ".join(str(p.rank) if p.rank else f"not found ({int(p.coverage * 100)}% covered)" for p in result.passages)
        print(f"  Q{result.id}: {ranks}")


def _retrieval_details(result: retrieval.QuestionResult) -> dict:
    """Ids and scores only: chunk text may come from sources that must not be republished."""
    return {
        "id": result.id,
        "verified": result.verified,
        "reciprocal_rank": result.reciprocal_rank,
        "passages": [{"rank": p.rank, "characters": result.characters(p.rank), "coverage": round(p.coverage, 3)} for p in result.passages],
        "chunks": [{"source_id": c.source_id, "chunk_index": c.chunk_index, "score": round(c.score, 4)} for c in result.chunks],
    }


def _print_refusal(summary: dict, results: list[refusal.RefusalResult]) -> None:
    print(f"answers from {summary['generation_model']}, k {summary['k']}, min_score {summary['min_score']}; "
          f"{summary['questions']} questions, {summary['unverified_skipped']} unverified questions skipped\n")
    for label, key in (("refused, of those that should be", "refusal_recall"),
                       ("should be refused, of those that were", "refusal_precision"),
                       ("wrongly refused, of those with an answer", "false_refusals")):
        value = summary[key]
        interval = "nothing to count" if not value["interval"] else "95% interval {:.0%}-{:.0%}".format(*value["interval"])
        count = f"{value['count']}/{value['total']}"
        print(f"{label:<42}{count:>6}  {interval}")
    print(f"{'replies rejected for bad citations':<42}{summary['rejected']:>6}")
    if summary["blocked"]:
        print(f"{'not asked: local-only text, hosted model':<42}{summary['blocked']:>6}  left out of the counts above")
    if summary["model_calls"]:
        print(f"\n{summary['model_calls']} model calls, {summary['mean_seconds_per_model_call']}s each on average, "
              f"{summary['total_tokens'] if summary['total_tokens'] is not None else 'unknown'} tokens in total")
    print()
    for result in results:
        print(f"  Q{result.id}: should {result.expected}, {result.outcome}{'' if result.correct or result.blocked else '   <-- wrong'}")


def _refusal_details(result: refusal.RefusalResult) -> dict:
    """Includes the answer, to see what went wrong. It can quote restricted sources: keep the output git-ignored."""
    return {
        "id": result.id,
        "verified": result.verified,
        "expected": result.expected,
        "outcome": result.outcome,
        "correct": None if result.blocked else result.correct,
        "best_score": round(max(c.score for c in result.answer.chunks), 4) if result.answer.chunks else None,
        "seconds": round(result.seconds, 2),
        "tokens": result.tokens,
        "answer": result.answer.text,
        "cited": [f"{c.chunk.source_id}#{c.chunk.chunk_index}" for c in result.answer.citations],
        "problem": result.answer.problem,
    }



def _print_answers(summary: dict, results: list[answers.AnswerResult]) -> None:
    print(f"answers from {summary['generation_model']}, judged by {summary['judge_model']}; {summary['questions']} questions\n")
    for label, key in (("correct, of the questions with an answer", "correct"), ("addresses the question", "relevant"),
                       ("every claim supported by the sources", "supported"), ("every claim supported by what it cites", "cited")):
        value = summary[key]
        interval = "nothing to count" if not value["interval"] else "95% interval {:.0%}-{:.0%}".format(*value["interval"])
        count = f"{value['count']}/{value['total']}"
        print(f"{label:<42}{count:>6}  {interval}")
    print(f"\nnot correct: {summary['partly']} partly, {summary['wrong']} wrong, {summary['not_answered']} not answered")
    if summary["withheld"] or summary["blocked"]:
        print(f"left out because of local-only sources: {summary['withheld']} questions not sent to the hosted judge, "
              f"{summary['blocked']} questions not sent to the hosted model")
    print(f"{summary['claims_unsupported']} of {summary['claims']} claims unsupported; {summary['judge_failures']} judge failures; "
          f"judge tokens: {summary['judge_prompt_tokens']} in, {summary['judge_reply_tokens']} out\n")
    for r in results:
        support = "" if r.claims is None else f", {'supported' if r.supported else 'NOT SUPPORTED'}, {'cited' if r.cited else 'CITATION WRONG'}"
        print(f"  Q{r.asked.id}: {'not judged (local-only source)' if r.withheld else r.verdict or r.asked.outcome}{support}{'   judge failed' if r.failures else ''}")


def _answer_details(result: answers.AnswerResult) -> dict:
    """Includes the answer and the judge's reasons, which can quote restricted sources: keep the output git-ignored."""
    return {
        **_refusal_details(result.asked),
        "question": result.asked.question,
        "expected_answer": result.expected_answer,
        "correct": None if result.withheld or result.asked.blocked else result.correct,
        "withheld": result.withheld,
        "verdict": result.verdict,
        "relevant": result.relevant,
        "reason": result.reason,
        "supported": result.supported,
        "citations_right": result.cited,
        "claims": result.claims,
        "judge_failures": result.failures,
        "chunks": [f"{c.source_id}#{c.chunk_index}" for c in result.asked.answer.chunks],
    }


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    sys.exit(main())
