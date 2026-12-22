import io
import sys

import pytest

from app.approval import DECLINED, DONE, FAILED, Gate, SaveFile, ask_at_keyboard


class Person:
    """Types scripted answers and records what was on the screen each time."""

    def __init__(self, *answers):
        self.answers, self.screen, self.prompts = list(answers), [], []

    def ask(self, prompt):
        self.prompts.append((prompt, "\n".join(self.screen)))
        return self.answers.pop(0)

    def gate(self):
        return Gate(self.ask, self.screen.append)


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
