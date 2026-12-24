"""The audit file can only be added to, and says so when someone changed it anyway."""
import datetime as dt
import sqlite3
import threading
from contextlib import closing

import pytest

from app.audit import AGENT, APPROVED, DECLINED, DONE, FAILED, PERSON, PROPOSED, STARTED, AuditError, AuditTrail, by_action

NOW = dt.datetime(2030, 1, 6, 9, 0, tzinfo=dt.timezone.utc)


@pytest.fixture
def trail(tmp_path):
    return AuditTrail(tmp_path / "audit", lambda: NOW)


def complete(trail, last=DONE, shown="The report"):
    action = trail.propose("save_report", {"characters": len(shown)}, shown, "run1")
    for event, actor in ((APPROVED, PERSON), (STARTED, AGENT), (last, AGENT)):
        action.add(event, actor)
    return action


def change(path, *statements):
    with closing(sqlite3.connect(path)) as db, db:
        for statement in statements:
            db.execute(statement)


def test_every_event_is_kept_in_order_without_what_was_shown(trail):
    action = complete(trail, shown="A trip to Alba")
    [path] = trail.files()
    records = trail.read(path)
    assert path.name == "2030.sqlite" and [record["event"] for record in records] == [PROPOSED, APPROVED, STARTED, DONE]
    assert [record["actor"] for record in records] == [AGENT, PERSON, AGENT, AGENT] and {r["run_id"] for r in records} == {"run1"}
    assert records[0]["details"] == '{"characters": 14}' and len(records[0]["shown_sha256"]) == 64
    assert list(by_action(records)) == [action.id] and trail.verify(path) == [] and b"Alba" not in path.read_bytes()


@pytest.mark.parametrize("statement, message", [
    ("UPDATE records SET actor = 'person' WHERE number = 1", "cannot be changed"),
    ("DELETE FROM records WHERE number = 2", "cannot be deleted"),
    ("INSERT OR REPLACE INTO records SELECT 2, time, action_id, run_id, kind, 'declined', actor, result, details, shown_sha256, previous, "
     "checksum FROM records WHERE number = 2", "only be added at the end"),
    ("INSERT INTO records SELECT 9, time, action_id, run_id, kind, event, actor, result, details, shown_sha256, previous, checksum "
     "FROM records WHERE number = 2", "only be added at the end"),
])
def test_the_file_refuses_changes(trail, statement, message):
    complete(trail)
    [path] = trail.files()
    with pytest.raises(sqlite3.IntegrityError, match=message):
        change(path, statement)
    assert trail.verify(path) == [] and len(trail.read(path)) == 4


OFF = ("DROP TRIGGER no_edit", "DROP TRIGGER no_delete", "DROP TRIGGER only_next")


@pytest.mark.parametrize("statements, problem", [
    ([f"UPDATE records SET {field} = 'x' WHERE number = 2"], "record 2 was changed")
    for field in ("time", "run_id", "kind", "actor", "result", "details", "shown_sha256")] + [
    (["DELETE FROM records WHERE number = 2"], "record 2 is missing"),
    (["DELETE FROM records WHERE number = 1"], "record 1 is missing"),
    (["DELETE FROM records WHERE number = 2", "UPDATE records SET number = number - 1 WHERE number > 2"], "record 2 does not follow"),
    (["UPDATE records SET number = 99 WHERE number = 2", "UPDATE records SET number = 2 WHERE number = 3",
      "UPDATE records SET number = 3 WHERE number = 99"], "record 2 does not follow"),
])
def test_changes_by_someone_who_removes_the_rules_are_found(trail, statements, problem):
    complete(trail)
    [path] = trail.files()
    change(path, *OFF, *statements)
    found = trail.verify(path)
    assert any(problem in line for line in found) and sum("rule" in line for line in found) == 3


def test_adding_a_record_does_not_hide_that_the_rules_were_removed(trail):
    complete(trail)
    [path] = trail.files()
    change(path, *OFF)
    complete(trail)
    assert len(trail.verify(path)) == 3


@pytest.mark.parametrize("events", [[STARTED], [DONE], [DECLINED, STARTED], [APPROVED, DONE], [APPROVED, STARTED, DONE, FAILED], [PROPOSED]])
def test_an_event_out_of_order_is_refused(trail, events):
    action = trail.propose("save_report", {}, "x")
    with pytest.raises(AuditError, match="cannot follow"):
        for event in events:
            action.add(event, AGENT)


def test_only_numbers_may_be_kept(trail):
    with pytest.raises(AuditError, match="only numbers"):
        trail.propose("save_report", {"file": "alba-brisa.md"}, "x")
    assert trail.files() == []


def test_an_action_that_crosses_new_year_stays_in_one_file(tmp_path):
    times = iter([dt.datetime(2030, 12, 31, 23, 59, tzinfo=dt.timezone.utc)] * 2 + [dt.datetime(2031, 1, 1, tzinfo=dt.timezone.utc)] * 9)
    trail = AuditTrail(tmp_path, lambda: next(times))
    complete(trail)
    complete(trail)
    assert [(path.name, len(trail.read(path)), trail.verify(path)) for path in trail.files()] == [("2030.sqlite", 4, []), ("2031.sqlite", 4, [])]


def test_records_from_several_threads_form_one_chain(tmp_path):
    trail = AuditTrail(tmp_path, timeout=30)
    threads = [threading.Thread(target=complete, args=(trail,)) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    [path] = trail.files()
    assert len(trail.read(path)) == 24 and trail.verify(path) == []


def test_a_file_that_cannot_be_written_or_read_is_an_error(trail):
    trail.folder.mkdir()
    path = trail.folder / "2030.sqlite"
    path.write_text("not a database " * 100, encoding="utf-8")
    for use in (lambda: trail.propose("save_report", {}, "x"), lambda: trail.read(path), lambda: trail.verify(path)):
        with pytest.raises(AuditError):
            use()
