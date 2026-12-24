"""Why the page answered or refused: the question's saved trace, joined with the passages it points to.

The trace holds no text, only where each passage is. Its text comes from the answer that has just been made, matched by
position, and is sent to this visitor only. Nothing here is saved, and there is no address for looking up a trace.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence

from app.answer import ANSWERED, REJECTED
from app.rag import RetrievedChunk
from app.trace_text import _outcome, _step


def explain(trace: dict | None, chunks: Sequence[RetrievedChunk], credit: Callable[[str, str], dict]) -> dict | None:
    """The reason, the steps and the passages, in the order the model read them. None when no trace was saved."""
    if trace is None:
        return None
    outcome, reason = _outcome(trace)
    texts = {(chunk.source_id, chunk.start, chunk.end, chunk.content_sha256): chunk for chunk in chunks}
    passages = []
    for number, saved in enumerate(trace["chunks"], start=1):
        chunk = texts[(saved["source_id"], saved["start"], saved["end"], saved["content_sha256"])]
        passages.append({"number": number, "rank": saved["rank"], "score": round(saved["score"], 3), "cited": saved["cited"],
                         "title": chunk.title, "url": chunk.url, "retrieved_on": chunk.retrieved_on, "text": chunk.text,
                         **credit(chunk.licence, chunk.url)})
    return {"outcome": outcome, "reason": reason, "cutoff": trace.get("min_score"), "seconds": round(trace["ms"] / 1000, 2),
            "steps": [{"name": step["name"], "did": _step(trace, step), "seconds": round(step["ms"] / 1000, 3)} for step in trace["steps"]],
            "passages": passages}


def track_record(status: str, scores: dict | None) -> str:
    """How often an outcome like this one was right in the latest tests."""
    if not scores or not {"outcomes", "refused_when_it_should", "refused_when_it_should_not"} <= scores.keys():
        return "Answering and refusing have not been tested on this set of pages yet."
    missed, wrong = scores["refused_when_it_should"], scores["refused_when_it_should_not"]
    if status == ANSWERED:
        return (f"In the latest tests it failed to refuse {missed['total'] - missed['count']} of {missed['total']} questions that these pages "
                "can't answer. The tests on this page don't check whether an answer is right, so read the passages.")
    if status == REJECTED:
        return f"In the latest tests {scores['rejected']} of {scores['outcomes']['total']} replies were thrown away like this."
    return f"In the latest tests it refused {wrong['count']} of {wrong['total']} questions that do have an answer in these pages."
