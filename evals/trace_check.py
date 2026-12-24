"""Do the traces of a refusal eval say the same as the eval itself?

The outcome is worked out again from what the guardrails recorded alone, never from the trace's own status, so a check that
recorded the wrong decision shows up. This tests the records. It says nothing about how good the guardrails are.
"""
from __future__ import annotations

from collections.abc import Sequence

from app.trace import REFUSED, TraceStore
from evals.refusal import RefusalResult

STOPPED_BY = {"live_data": "live data", "relevance": "not covered (relevance)", "hosted_model": "blocked",
              "not_covered": "not covered (model)", "citations": "rejected"}  # the eval's names for each outcome


def outcome(trace: dict) -> str:
    """What happened to the question, going by the first check that refused it."""
    for row in trace["guardrails"]:
        if row["decision"] == REFUSED:
            return STOPPED_BY.get(row["check"], f"stopped by {row['check']}")
    passed = {row["check"] for row in trace["guardrails"]}
    if not passed:
        return "unknown: no check was recorded"
    return "answered" if "citations" in passed else "unknown: no check stopped it, and the last one did not run"


def differences(store: TraceStore, results: Sequence[RefusalResult]) -> list[str]:
    """One line for each question whose trace is missing, doubled or says something else.

    The store must hold this run alone, as it does when each run has its own file: older traces would count as doubles.
    """
    traces, _ = store.recent(len(results) * 2)
    found: dict[str, list[dict]] = {}
    for trace in traces:
        found.setdefault(trace.get("golden_id"), []).append(trace)
    problems = []
    for result in results:
        own = found.get(result.id, [])
        if len(own) != 1:
            problems.append(f"Q{result.id}: {len(own)} traces instead of 1")
        elif outcome(own[0]) != result.outcome:
            problems.append(f"Q{result.id}: the eval says {result.outcome}, the trace says {outcome(own[0])}")
    return problems
