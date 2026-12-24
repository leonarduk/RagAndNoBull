"""python -m app audit: what did the agent do, and who allowed it?"""
import datetime as dt
import sqlite3
from contextlib import closing

import pytest

from app import cli
from app.audit import AGENT, APPROVED, DECLINED, DONE, FAILED, PERSON, STARTED, AuditTrail

NOW = dt.datetime(2030, 1, 6, 9, 0, tzinfo=dt.timezone.utc)


@pytest.fixture
def trail(tmp_path):
    return AuditTrail(tmp_path / "data" / "demo" / "audit", lambda: NOW)


@pytest.fixture
def show(tmp_path, capsys):
    def run(*words):
        code = cli.main(["audit", str(tmp_path / "demo"), *words, "--data-root", str(tmp_path / "data")])
        return code, *capsys.readouterr()
    return run


def act(trail, *events):
    action = trail.propose("save_report", {"characters": 1234}, "the report", "run77")
    for event in events:
        action.add(*event)
    return action.id


YES = ((APPROVED, PERSON), (STARTED, AGENT))


@pytest.mark.parametrize("events, short, full", [
    ((), "no answer recorded", "It did not start."),
    (((DECLINED, PERSON),), "declined", "A person said no, so it was not done."),
    (((DECLINED, AGENT, "declined_before"),), "declined without asking", "already said no"),
    (YES[:1], "approved, not started", "no start was recorded"),
    (YES, "outcome unknown", "It may or may not have happened."),
    ((*YES, (DONE, AGENT)), "done", "A person approved it, and then the agent did it."),
    ((*YES, (FAILED, AGENT, "FileExistsError")), "failed", "and then it failed"),
], ids=["no answer", "declined", "declined before", "approved", "started", "done", "failed"])
def test_the_history_says_who_allowed_it_and_what_came_of_it(trail, show, events, short, full):
    action = act(trail, *events)
    code, out, err = show(action[:8].upper())
    assert (code, err) == (0, "") and f"Outcome: {short}\n" in out and full in out
    assert "Run run77" in out and "characters 1,234" in out and "2030-01-06" in out
    rows = [line.split() for line in out.split("result\n")[1].splitlines()]
    assert [(row[3], row[4]) for row in rows] == [("proposed", "agent"), *(event[:2] for event in events)]
    assert short in show()[1].splitlines()[-1]


def test_an_action_without_a_run_id_points_to_no_lookups(trail, show):
    out = show(trail.propose("save_report", {}, "the report").id)[1]
    assert "Run not recorded\n" in out and "app traces" not in out


def test_the_list_is_newest_first(trail, show):
    ids = [act(trail) for _ in range(3)]
    rows = [line.split()[0] for line in show("-n", "2")[1].splitlines()[3:]]
    assert rows == [ids[2][:8], ids[1][:8]] and "The 2 most recent of 3" in show("-n", "2")[1]


def test_verify_finds_a_changed_record_and_so_does_the_history(trail, show):
    action = act(trail, (DECLINED, PERSON))
    code, out, _ = show("--verify")
    assert code == 0 and "2 records" in out and "No record was changed" in out
    with closing(sqlite3.connect(trail.files()[0])) as db, db:
        db.execute("DROP TRIGGER no_edit")
        db.execute("UPDATE records SET event = 'approved' WHERE number = 2")
    code, out, err = show("--verify")
    assert code == 1 and "record 2 was changed" in err and "do not rely" in out
    code, _, err = show(action)
    assert code == 1 and "record 2 was changed" in err


@pytest.mark.parametrize("change", ["event = 'bogus'", "details = '{'", "details = '[1]'", "details = '{\"a\": null}'", "time = 'soon'",
                                    "time = '0001-01-01T00:00:00+00:00'", "kind = x'ff00'", "details = x'ff00'", "result = x'ff00'"])
def test_a_tampered_record_is_reported_whatever_was_put_in_it(trail, show, change):
    action = act(trail)
    with closing(sqlite3.connect(trail.files()[0])) as db, db:
        db.execute("DROP TRIGGER no_edit")
        db.execute(f"UPDATE records SET {change}")
    for words in ((), (action,), ("--verify",)):
        code, out, err = show(*words)
        assert code == 1 and out and "record 1 was changed" in err


def test_a_noted_checksum_shows_that_the_end_was_cut_off(trail, show):
    act(trail, (DECLINED, PERSON))
    [path] = trail.files()
    noted = trail.read(path)[-1]["checksum"]
    assert show("--verify", noted)[0] == 0
    with closing(sqlite3.connect(path)) as db, db:
        rule = db.execute("SELECT sql FROM sqlite_master WHERE name = 'no_delete'").fetchone()[0]
        db.execute("DROP TRIGGER no_delete")
        db.execute("DELETE FROM records WHERE number = 2")
        db.execute(rule)
    assert show("--verify")[0] == 0  # the chain alone cannot tell
    code, _, err = show("--verify", noted)
    assert code == 1 and "removed or rewritten" in err


def test_nothing_recorded_an_unknown_id_and_no_file_made(trail, show, tmp_path):
    code, out, _ = show()
    assert code == 0 and "No audit records for demo yet" in out and not (tmp_path / "data").exists()
    assert show("--verify", "abc")[0] == 1  # a noted checksum, but nothing left to check it against
    act(trail)
    assert "no actions begin with 'zz'" in show("zz")[2]
