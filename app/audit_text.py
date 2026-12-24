"""The audit trail in plain words, for python -m app audit: what the agent did, and who allowed it."""
from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime

from app.audit import APPROVED, DECLINED, DONE, FAILED, PROPOSED, STARTED
from app.trace_text import table

# Only an action whose start was recorded can have happened, because the start is always recorded first.
_OUTCOMES = {
    PROPOSED: ("no answer recorded", "The agent asked, and no answer was recorded. It did not start."),
    APPROVED: ("approved, not started", "A person approved it, and no start was recorded."),
    STARTED: ("outcome unknown", "A person approved it and it started, but no result was recorded. It may or may not have happened."),
    DONE: ("done", "A person approved it, and then the agent did it."),
    FAILED: ("failed", "A person approved it, and then it failed."),
}


def outcome(records: Sequence[dict]) -> tuple[str, str]:
    """What became of one action, in a few words and in full, going by its last record."""
    last = records[-1]
    if last["event"] == DECLINED:
        if last["result"] == "declined_before":
            return "declined without asking", "It was not done, because a person had already said no to this kind of action in the same run."
        return "declined", "A person said no, so it was not done."
    return _OUTCOMES.get(last["event"], ("unknown", "Its last record is not one that this program writes, so the file was changed."))


def list_text(actions: Sequence[list[dict]], total: int) -> str:
    rows = [("id", "time", "action", "outcome")]
    rows += [(records[0]["action_id"][:8], _when(records[0]), records[0]["kind"], outcome(records)[0]) for records in actions]
    return "\n".join([f"The {len(actions)} most recent of {total} actions the agent asked to do. Add an id to see its history.", "", *table(rows)])


def action_text(records: Sequence[dict]) -> str:
    first = records[0]
    short, full = outcome(records)
    try:
        details = ", ".join(f"{name} {value:,}" for name, value in json.loads(first["details"]).items())
    except (ValueError, AttributeError, TypeError):  # only in a file that was changed
        details = "unreadable"
    run = f"{first['run_id']} (its lookups: python -m app traces <corpus> {first['run_id'][:8]})" if first["run_id"] else "not recorded"
    lines = [f"Action {first['action_id']}: {first['kind']}", f"Run {run}", "", f"Outcome: {short}", full, "",
             f"What the person was shown is not kept, only its checksum: {first['shown_sha256']}"]
    if details:
        lines.append(f"Recorded about it: {details}")
    rows = [("record", "time", "event", "who", "result")]
    rows += [(str(record["number"]), _when(record), record["event"], record["actor"], record["result"]) for record in records]
    return "\n".join([*lines, "", *table(rows)])


def _when(record: dict) -> str:
    """In this computer's own time zone."""
    try:
        return f"{datetime.fromisoformat(record['time']).astimezone():%Y-%m-%d %H:%M:%S}"
    except (ValueError, OverflowError, OSError):  # only in a file that was changed
        return "unreadable"
