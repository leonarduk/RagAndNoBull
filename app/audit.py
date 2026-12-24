"""The audit trail: who allowed each action with an effect, what exactly they allowed, and what came of it.

A record is written before the thing it describes happens, and is never changed afterwards. Each one holds a checksum of the
record before it, so an edit, a deletion or a new order shows up. This makes tampering evident, not impossible: someone who
controls the file can rebuild all of it, or cut records off the end. Only a checksum noted somewhere else catches that.

A record holds no trip details. An action may give numbers that are safe to keep, and a checksum of what the person was shown.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from pathlib import Path

PROPOSED, APPROVED, DECLINED, STARTED, DONE, FAILED = "proposed", "approved", "declined", "started", "done", "failed"
AGENT, PERSON = "agent", "person"  # who acted. Never a name: one person uses this, so a name would only add personal data

_NEXT = {None: (PROPOSED,), PROPOSED: (APPROVED, DECLINED), APPROVED: (STARTED,), STARTED: (DONE, FAILED)}
_FIELDS = ("number", "time", "action_id", "run_id", "kind", "event", "actor", "result", "details", "shown_sha256", "previous")
_TRIGGERS = {
    "no_edit": "BEFORE UPDATE ON records BEGIN SELECT RAISE(ABORT, 'audit records cannot be changed'); END",
    "no_delete": "BEFORE DELETE ON records BEGIN SELECT RAISE(ABORT, 'audit records cannot be deleted'); END",
    # Also stops INSERT OR REPLACE, which removes a record without setting off the delete trigger.
    "only_next": "BEFORE INSERT ON records WHEN NEW.number IS NOT (SELECT coalesce(max(number), 0) + 1 FROM records) "
                 "BEGIN SELECT RAISE(ABORT, 'audit records can only be added at the end'); END",
}
_SCHEMA = """CREATE TABLE IF NOT EXISTS records (
    number INTEGER PRIMARY KEY, time TEXT NOT NULL, action_id TEXT NOT NULL, run_id TEXT NOT NULL, kind TEXT NOT NULL,
    event TEXT NOT NULL, actor TEXT NOT NULL, result TEXT NOT NULL, details TEXT NOT NULL, shown_sha256 TEXT NOT NULL,
    previous TEXT NOT NULL, checksum TEXT NOT NULL
);
""" + "".join(f"CREATE TRIGGER IF NOT EXISTS {name} {rule};\n" for name, rule in _TRIGGERS.items())


class AuditError(Exception):
    """A record could not be written or read. An action whose record cannot be written must not happen."""


class AuditTrail:
    """One file a year, kept until the owner deletes the whole file."""

    def __init__(self, folder: str | Path, now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC), timeout: float = 5):
        self.folder, self._now, self._timeout = Path(folder), now, timeout

    def propose(self, kind: str, details: Mapping[str, int], shown: str, run_id: str = "") -> AuditedAction:
        """Record that the agent asks to do something. shown is everything the person sees; only its checksum is kept."""
        if not all(type(value) in (int, bool) for value in details.values()):
            raise AuditError(f"{kind}: only numbers may go in an audit record")
        action = AuditedAction(self, self.folder / f"{self._utc():%Y}.sqlite", kind, run_id)
        action.add(PROPOSED, AGENT, details=details, shown_sha256=hashlib.sha256(shown.encode("utf-8")).hexdigest())
        return action

    def files(self) -> list[Path]:
        return sorted(self.folder.glob("[0-9][0-9][0-9][0-9].sqlite"))

    def read(self, path: Path) -> list[dict]:
        """Every record in one file, in order. Opened so that reading cannot change it."""
        return self._read(path)[0]

    def verify(self, path: Path) -> list[str]:
        """What is wrong with this file; empty when every record follows from the one before."""
        records, triggers = self._read(path)
        problems = [f"the rule '{name}' is missing, so records could have been changed" for name in _TRIGGERS if name not in triggers]
        previous = ""
        events: dict[str, str] = {}  # the last event of each action
        for position, record in enumerate(records, start=1):
            if record["number"] != position:
                return [*problems, f"record {position} is missing or out of order"]
            if record["previous"] != previous:
                problems.append(f"record {position} does not follow from the one before it")
            if record["checksum"] != _checksum(record):
                problems.append(f"record {position} was changed")
            if record["event"] not in _NEXT.get(events.get(record["action_id"]), ()):
                problems.append(f"record {position}: '{record['event']}' without the step that must come first")
            previous, events[record["action_id"]] = record["checksum"], record["event"]
        return problems

    def _read(self, path: Path) -> tuple[list[dict], set[str]]:
        try:
            with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=self._timeout)) as db:
                db.row_factory = sqlite3.Row
                rows = db.execute(f"SELECT {', '.join(_FIELDS)}, checksum FROM records ORDER BY number")
                # Looping over a sqlite3.Row gives its values, so .keys() is needed for the names.
                # Only numbers and text are ever written. Anything else was put there later, and as text it fails its checksum.
                records = [{name: row[name] if isinstance(row[name], (int, str)) else str(row[name]) for name in row.keys()} for row in rows]  # noqa: SIM118
                return records, {row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        except sqlite3.Error as exc:
            raise AuditError(f"cannot read the audit file {path}: {exc}") from exc

    def _append(self, path: Path, record: dict) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(str(path), timeout=self._timeout, isolation_level=None)) as db:
                db.execute("PRAGMA synchronous = FULL")  # on the disk before the action happens
                if not db.execute("SELECT 1 FROM sqlite_master").fetchone():  # only when new, so removed rules stay visible
                    db.executescript(_SCHEMA)
                db.execute("BEGIN IMMEDIATE")  # no other process can add a record between reading the last one and writing the next
                number, previous = db.execute("SELECT number, checksum FROM records ORDER BY number DESC LIMIT 1").fetchone() or (0, "")
                record = {**record, "number": number + 1, "time": self._utc().isoformat(timespec="milliseconds"), "previous": previous}
                db.execute(f"INSERT INTO records ({', '.join(_FIELDS)}, checksum) VALUES ({', '.join('?' * (len(_FIELDS) + 1))})",
                           (*(record[name] for name in _FIELDS), _checksum(record)))
                db.execute("COMMIT")
        except (sqlite3.Error, OSError) as exc:
            raise AuditError(f"the audit record could not be written to {path}: {exc}") from exc

    def _utc(self) -> dt.datetime:
        return self._now().astimezone(dt.UTC)


class AuditedAction:
    """One action's records, which stay together in the file of the year it was proposed in."""

    def __init__(self, trail: AuditTrail, path: Path, kind: str, run_id: str):
        self.id, self._trail, self._path, self._kind, self._run_id = uuid.uuid4().hex, trail, path, kind, run_id
        self._last: str | None = None

    def add(self, event: str, actor: str, result: str = "", details: Mapping[str, int] | None = None, shown_sha256: str = "") -> None:
        """Record the next event. Out of order, such as a start without an approval, is an error."""
        if event not in _NEXT.get(self._last, ()):
            raise AuditError(f"'{event}' cannot follow '{self._last or 'nothing'}'")
        self._trail._append(self._path, {
            "action_id": self.id, "run_id": self._run_id, "kind": self._kind, "event": event, "actor": actor, "result": result,
            "details": json.dumps(dict(details or {}), sort_keys=True), "shown_sha256": shown_sha256})
        self._last = event


def by_action(records: Sequence[dict]) -> dict[str, list[dict]]:
    actions: dict[str, list[dict]] = {}
    for record in records:
        actions.setdefault(record["action_id"], []).append(record)
    return actions


def _checksum(record: Mapping) -> str:
    return hashlib.sha256(json.dumps([record[name] for name in _FIELDS], ensure_ascii=False).encode("utf-8")).hexdigest()
