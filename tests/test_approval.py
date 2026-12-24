import io
import sys
import tempfile

import pytest

from app.approval import DECLINED, DONE, FAILED, Gate, SaveFile, ask_at_keyboard
from app.audit import AuditError, AuditTrail


class Person:
    """Types scripted answers and records what was on the screen each time."""

    def __init__(self, *answers):
        self.answers, self.screen, self.prompts = list(answers), [], []
        self._folder = tempfile.TemporaryDirectory()  # removed with this object
        self.audit = AuditTrail(self._folder.name)

    def ask(self, prompt):
        self.prompts.append((prompt, "\n".join(self.screen)))
        return self.answers.pop(0)

    def gate(self):
        return Gate(self.ask, self.audit, self.screen.append, "run1")

    def events(self):
        return [(r["event"], r["actor"], r["result"]) for path in self.audit.files() for r in self.audit.read(path)]


@pytest.mark.parametrize("answer", ["y", "Y", " yes ", "YES"])
def test_a_yes_performs_the_action_that_was_shown(tmp_path, answer):
    person, path = Person(answer), tmp_path / "reports" / "a.md"
    assert person.gate().request(SaveFile(path, "The report"), "Save it?") == DONE
    assert path.read_text(encoding="utf-8") == "The report"
    prompt, screen = person.prompts[0]
    assert prompt == "Save it? [y/N] " and "The report" in screen and str(path) in screen and "10 characters" in screen


@pytest.mark.parametrize("answer", ["", "n", "no", "maybe", "yes please", "yy", "1", "true"])
def test_anything_but_a_plain_yes_is_a_no(tmp_path, answer):
    assert Person(answer).gate().request(SaveFile(tmp_path / "a.md", "x"), "Save it?") == DECLINED
    assert not list(tmp_path.iterdir())


def test_a_no_is_final_for_that_kind_of_action(tmp_path):
    person = Person("n", "y")
    gate = person.gate()
    assert gate.request(SaveFile(tmp_path / "a.md", "x"), "Save it?") == DECLINED
    assert gate.request(SaveFile(tmp_path / "b.md", "changed"), "Save it?") == DECLINED
    assert len(person.prompts) == 1 and not list(tmp_path.iterdir())


def test_a_yes_covers_one_action_only(tmp_path):
    person = Person("y", "n")
    gate = person.gate()
    gate.request(SaveFile(tmp_path / "a.md", "x"), "Save it?")
    assert gate.request(SaveFile(tmp_path / "b.md", "x"), "Save it?") == DECLINED
    assert [path.name for path in tmp_path.iterdir()] == ["a.md"]


def test_an_action_cannot_change_between_showing_and_doing(tmp_path):
    action = SaveFile(tmp_path / "a.md", "x")
    with pytest.raises(AttributeError):
        action.text = "something else"


def test_an_existing_file_is_never_overwritten(tmp_path):
    path = tmp_path / "a.md"
    path.write_text("mine")
    person = Person("y")
    assert person.gate().request(SaveFile(path, "new"), "Save it?") == FAILED
    assert path.read_text() == "mine" and "Not done" in person.screen[-1]


def test_no_keyboard_means_no(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    assert ask_at_keyboard("Save it? ") == ""
    monkeypatch.setattr(sys, "stdin", None)
    assert ask_at_keyboard("Save it? ") == ""


def test_ending_the_input_means_no(monkeypatch):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", Terminal(""))
    assert ask_at_keyboard("Save it? ") == ""


class Probe:
    """An action that notes what the audit trail held at the moment it ran."""
    kind = "probe"

    def __init__(self, person, error=None):
        self.person, self.error, self.seen = person, error, None

    def describe(self):
        return "Do the thing for Alba"

    def safe_details(self):
        return {"size": 3}

    def perform(self):
        self.seen = [event for event, *_ in self.person.events()]
        if self.error:
            raise self.error


ASKED, YES = ("proposed", "agent", ""), [("approved", "person", ""), ("started", "agent", "")]


def test_the_approval_and_the_start_are_recorded_before_the_action_runs():
    person = Person("y")
    action = Probe(person)
    assert person.gate().request(action, "Do it?") == DONE
    assert action.seen == ["proposed", "approved", "started"] and person.events() == [ASKED, *YES, ("done", "agent", "")]


def test_a_no_and_a_repeated_request_are_recorded():
    person = Person("n")
    gate, action = person.gate(), Probe(person)
    assert [gate.request(action, "Do it?") for _ in range(2)] == [DECLINED, DECLINED] and action.seen is None
    assert person.events() == [ASKED, ("declined", "person", ""), ASKED, ("declined", "agent", "declined_before")]


def test_a_failure_is_recorded_by_its_kind_not_its_message():
    person = Person("y")
    assert person.gate().request(Probe(person, FileExistsError("alba-brisa.md")), "Do it?") == FAILED
    assert person.events()[-1] == ("failed", "agent", "FileExistsError")
    assert b"alba" not in person.audit.files()[0].read_bytes().lower()


@pytest.mark.parametrize("error", [ValueError("x"), KeyboardInterrupt()])
def test_an_error_the_gate_does_not_catch_leaves_a_started_record(error):
    person = Person("y")
    with pytest.raises(type(error)):
        person.gate().request(Probe(person, error), "Do it?")
    assert person.events() == [ASKED, *YES]


class Failing(AuditTrail):
    """Cannot write once this many records are in the file."""
    room = 0

    def _append(self, path, record):
        if self.room < 1:
            raise AuditError("disk full")
        self.room -= 1
        super()._append(path, record)


@pytest.mark.parametrize("answer, room, outcome, asked, ran", [
    ("y", 0, FAILED, 0, False), ("y", 1, FAILED, 1, False), ("y", 2, FAILED, 1, False), ("n", 1, DECLINED, 1, False), ("y", 3, DONE, 1, True)])
def test_nothing_runs_unless_everything_before_it_was_recorded(tmp_path, answer, room, outcome, asked, ran):
    person = Person(answer)
    person.audit = Failing(tmp_path)
    person.audit.room = room
    action = Probe(person)
    assert person.gate().request(action, "Do it?") == outcome
    assert len(person.prompts) == asked and (action.seen is not None) is ran
    assert "Do the thing" in person.screen[0] and "disk full" in person.screen[-1]  # what was found is still shown
