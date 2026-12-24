"""Traces in plain words, for python -m app traces: what happened to a question, and why.

Everything here is worked out from the saved trace. Where the trace does not hold the reason, the text says so.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from app.answer import ANSWERED, BLOCKED, LIVE_DATA, NOT_COVERED, REJECTED
from app.live_data import ALWAYS, EXCEPTION
from app.trace import (
    AGENT_RUN,
    ALLOWED,
    CHECKS,
    ERROR,
    ERROR_TYPE,
    INPUT_TOKENS,
    MODEL,
    OUTPUT_TOKENS,
    PROVIDER,
    REFUSED,
    TOOL,
    TOOL_CALL,
    WARNED,
)

_BAD_REPLY = {"empty_reply": "It was empty.", "no_citation": "It cited nothing.", "unknown_citation": "It cited a source it was not given."}
NO_TEXT = "Traces never hold the question or the answer. Recognise one by its time, command and question length."


def list_text(traces: Sequence[dict], total: int) -> str:
    """One line per trace, newest first."""
    return "\n".join([f"The {len(traces)} most recent of {total}. Add an id to see one step by step.", NO_TEXT, "", *_rows(traces)])


def _rows(traces: Sequence[dict]) -> list[str]:
    rows = [("id", "time", "command", "length", "took", "outcome")]
    rows += [(trace["trace_id"][:8], _when(trace), trace.get("entry", "?"), str(trace.get("question_characters", "?")),
              _took(trace["ms"]), _outcome(trace)[0]) for trace in traces]
    return table(rows)


def lookups_text(traces: Sequence[dict], total: int) -> str:
    """Agent runs and single tool calls, newest first."""
    rows = [("id", "time", "what", "took", "lookups")]
    rows += [(trace.get("run_id", trace["trace_id"])[:8], _when(trace), "agent run" if trace["about"] == AGENT_RUN else "tool call",
              _took(trace["ms"]), ", ".join(f"{step.get(TOOL, 'unknown tool')} {_result(step)}" for step in trace["steps"])) for trace in traces]
    return "\n".join([f"The {len(traces)} most recent of {total}. Add an id to see one step by step.",
                      "What was looked up is never saved, only which tool and how it went.", "", *table(rows)])


def run_text(traces: Sequence[dict]) -> str:
    """One agent run as a whole: its lookups, then the questions it asked the stored documents."""
    lines = [f"Agent run {traces[0]['run_id']}", "What was looked up is never saved, only which tool and how it went."]
    for trace in traces:
        if trace.get("about") == AGENT_RUN:
            lines += ["", f"Started {_when(trace)}, took {_took(trace['ms'])}, {_ended(trace)}", "", "Lookups", *_lookups(trace)]
    questions = [trace for trace in traces if trace.get("about") != AGENT_RUN]
    if questions:
        lines += ["", "Questions it asked the stored documents. Add an id to see one.", *_rows(questions)]
    return "\n".join(lines)


def _ended(trace: dict) -> str:
    return f"failed: {trace.get(ERROR_TYPE, 'unknown error')}" if trace.get("status") == ERROR else trace.get("status", "unknown")


def _lookups(trace: dict) -> list[str]:
    return table([(step.get(TOOL, "unknown tool"), f"chosen by the {step.get('chosen_by', '?')}", _took(step["ms"]), _result(step),
                   f"looked up {_local(step['looked_up_at'])}" if "looked_up_at" in step else "") for step in trace["steps"]]) or ["  none"]


def _result(step: dict) -> str:
    if step["status"] == ERROR:
        return f"failed: {step.get(ERROR_TYPE, 'unknown error')}"
    return step.get("outcome", "?") + (f" ({step['reason']})" if "reason" in step else "")


def guardrail_text(rows: Sequence[tuple[str, str, str, int]], held: int, total: int) -> str:
    """How often each check ran and what it decided."""
    lines = [f"Decisions of the safety checks in {held} of {total} traces."]
    if held < total:
        lines.append("The rest hold none: they are from before decisions were recorded, or failed before the first check.")
    rows_out = [("check", "ran", "let through", "stopped", "warned", "reasons")]
    for check in (*CHECKS, *sorted({name for name, *_ in rows} - set(CHECKS))):  # a newer version may have saved others
        found = [(decision, reason, count) for name, decision, reason, count in rows if name == check]
        count = lambda decision, found=found: sum(number for made, _, number in found if made == decision)
        reasons = ", ".join(f"{reason} {number}" for _, reason, number in found)
        rows_out.append((check, str(sum(number for *_, number in found)), str(count(ALLOWED)), str(count(REFUSED)), str(count(WARNED)), reasons))
    return "\n".join([*lines, "", *table(rows_out), "", "A check that comes later runs less often, because an earlier one stopped the question.",
                      "These are counts, not a score: they cannot say whether a decision was right."])


def trace_text(trace: dict) -> str:
    """One trace: the reason first, then the steps and the chunks."""
    if trace.get("about") == AGENT_RUN and "run_id" in trace:
        return run_text([trace])
    if trace.get("about") in (AGENT_RUN, TOOL_CALL):
        return "\n".join([f"Trace {trace['trace_id']}", f"Called {_when(trace)}, {_ended(trace)}", "", *_lookups(trace)])
    short, reason = _outcome(trace)
    lines = [f"Trace {trace['trace_id']}",
             f"Asked {_when(trace)} with '{trace.get('entry', '?')}', {trace.get('question_characters', '?')} characters, "
             f"took {_took(trace['ms'])}", NO_TEXT, "", f"Outcome: {short}", reason, "", "Steps"]
    lines += table([(step["name"], _took(step["ms"]), _step(trace, step)) for step in trace["steps"]]) or ["  none"]
    if trace["chunks"]:
        asked = any(step["name"] == "generate" for step in trace["steps"])
        lines += ["", "Chunks, in the order the model read them (community sources last)" if asked else "Chunks found, in search order"]
        lines += table([("rank", "score", "cited", "source", "characters"),
                         *((str(chunk["rank"]), f"{chunk['score']:.3f}", "yes" if chunk["cited"] else "", chunk["source_id"],
                            f"{chunk['start']}-{chunk['end']}") for chunk in trace["chunks"])])
    return "\n".join(lines)


def _outcome(trace: dict) -> tuple[str, str]:
    """The outcome in a few words, and the reason in full."""
    status, chunks = trace.get("status"), trace["chunks"]
    ran = {step["name"] for step in trace["steps"]}
    if status == ANSWERED:
        cited = sum(chunk["cited"] for chunk in chunks)
        return "answered", f"The model answered from {_chunks(len(chunks))} and cited {cited}." + (
            " A warning was shown, because it cites community-written sources next to others."
            if _decision(trace, "community_warning").get("decision") == WARNED else "")
    if status == LIVE_DATA:
        return "refused: needs live data", f"Refused before searching, because stored documents could not answer it: {_live_reason(trace)}."
    if status == NOT_COVERED and "generate" not in ran:
        if not chunks:
            return "refused: nothing found", "Refused before asking the model: the search found nothing."
        best, needed = _apart(_best(trace), trace["min_score"])
        return (f"refused: best score {best}, needed {needed}",
                f"Refused before asking the model: the best chunk scored {best}, and at least {needed} was needed.")
    if status == NOT_COVERED:
        return "refused: model found no answer", (f"Refused by the model: it read {_chunks(len(chunks))} and replied that they do not "
                                                  "contain the answer.")
    if status == BLOCKED:
        sources = _decision(trace, "hosted_model").get("sources")
        return "blocked: text must stay here", ("Not sent: the search found text that may not go to a hosted model. " + (
            f"It came from {', '.join(sources)}." if sources else "The trace does not record which source caused it."))
    if status == REJECTED:
        wrong = _BAD_REPLY.get(_decision(trace, "citations").get("reason", ""), "The trace does not record what was wrong with it.")
        return "rejected: bad citations", f"The model replied, but without citing its sources properly, so the reply was not shown. {wrong}"
    if status == ERROR:
        failed = next((step["name"] for step in trace["steps"] if step["status"] == ERROR), None)
        where, kind = f"in the step '{failed}'" if failed else "outside the steps below", trace.get(ERROR_TYPE, "unknown error")
        return f"failed: {kind}", (f"It stopped {where} with {kind}. The message is not saved, because it can repeat the question. "
                                   "It was printed when it happened.")
    return "unknown", "The trace does not record an outcome."


def _decision(trace: dict, check: str) -> dict:
    """What this check recorded, or nothing: traces from before 23 December 2026 hold no decisions."""
    return next((row for row in trace.get("guardrails", ()) if row["check"] == check), {})


def _live_reason(trace: dict) -> str:
    row = _decision(trace, "live_data")
    if "phrase" not in row:
        return "the wording matched the live-data check. The trace does not record which rule"
    if row["reason"] == ALWAYS:
        return f"it contains '{row['phrase']}', which always needs live information"
    return f"it contains '{row['phrase']}' and names a specific day, date or time"


def _step(trace: dict, step: dict) -> str:
    """What a step did, with its numbers."""
    if step["status"] == ERROR:
        return f"failed: {step.get(ERROR_TYPE, 'unknown error')}"
    name, status, asked = step["name"], trace.get("status"), any(other["name"] == "generate" for other in trace["steps"])
    if name == "live_data":
        return "does it need live information? " + ("yes: refused here" if status == LIVE_DATA else "no") + (
            f", because '{row['phrase']}' shows it is about a rule" if (row := _decision(trace, "live_data")).get("reason") == EXCEPTION else "")
    if name == "embed":
        model = trace.get("embedding_model", "the embedding model").partition(" document_prefix=")[0]  # saved with its settings
        return f"turned the question into a vector with {model}"
    if name == "search":
        return f"searched the index ({trace.get('search', 'vector')})"
    if name == "relevance":
        if status == NOT_COVERED and not asked:
            return "is the best chunk close enough? no: refused here"
        reranked = any(other["name"] == "rerank" for other in trace["steps"])
        if reranked or not trace["chunks"]:  # the chunk that was scored may not be in the list
            return f"is the best chunk close enough? yes, at least {trace['min_score']}"
        best, needed = _apart(_best(trace), trace["min_score"])
        return f"is the best chunk close enough? yes, {best} with {needed} needed"
    if name == "rerank":
        return "put the chunks in a new order"
    if name == "hosted_model":
        return "may this text go to the model? " + ("no: stopped here" if status == BLOCKED else "yes")
    if name == "generate":
        tokens = f", read {step[INPUT_TOKENS]:,} tokens and wrote {step[OUTPUT_TOKENS]:,}" if {INPUT_TOKENS, OUTPUT_TOKENS} <= step.keys() else ""
        return f"asked {trace.get(MODEL, 'the model')}{f' ({trace[PROVIDER]})' if PROVIDER in trace else ''}{tokens}"
    if name == "citations":
        return {NOT_COVERED: "the model said the chunks do not cover it: refused here", REJECTED: "are its citations valid? no: rejected here"
                }.get(status or "", "are its citations valid? yes")
    return ""


def _best(trace: dict) -> float:
    return max(chunk["score"] for chunk in trace["chunks"])


def _apart(score: float, needed: float) -> tuple[str, str]:
    """Both rounded, with enough decimals that a near miss does not look like a tie."""
    digits = next((digits for digits in range(2, 7) if score == needed or round(score, digits) != round(needed, digits)), 7)
    return f"{score:.{digits}f}", f"{needed:.{digits}f}"


def _chunks(count: int) -> str:
    return f"{count} chunk{'' if count == 1 else 's'}"


def _when(trace: dict) -> str:
    """In this computer's own time zone, which is how the person will remember it."""
    return _local(trace["started_at"])


def _local(time: str) -> str:
    return f"{datetime.fromisoformat(time).astimezone():%Y-%m-%d %H:%M:%S}"


def _took(ms: float) -> str:
    return f"{ms / 1000:.1f} s" if ms >= 1000 else f"{ms:.1f} ms"


def table(rows: Sequence[tuple[str, ...]]) -> list[str]:
    widths = [max(map(len, column)) for column in zip(*rows)]
    return ["  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows]
