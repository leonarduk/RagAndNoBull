"""The approval gate: nothing with an effect happens until the person at the keyboard says yes to exactly that.

The gate shows the whole action, asks, and then performs the same object it showed. It keeps no approvals, so one yes
covers one action. A no is remembered, so the same kind of action cannot be asked for again in the run.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

DONE = "done"
DECLINED = "declined"
FAILED = "failed"

Ask = Callable[[str], str]  # shows a prompt and returns what was typed


class Action(Protocol):
    kind: str

    def describe(self) -> str:
        """Everything the person needs to see before deciding."""

    def perform(self) -> None:
        """Do it. Raises OSError when it cannot be done."""


@dataclass(frozen=True)  # frozen, so what is performed is what was shown
class SaveFile:
    path: Path
    text: str
    kind: str = "save_report"

    def describe(self) -> str:
        return f"{self.text}\n\nThe agent wants to save this report.\n  File: {self.path} (new, {len(self.text):,} characters)"

    def perform(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("x", encoding="utf-8", newline="\n") as file:  # "x" refuses to overwrite
            file.write(self.text)


class Gate:
    def __init__(self, ask: Ask, show: Callable[[str], None] = print):
        self._ask = ask
        self._show = show
        self._declined: set[str] = set()

    def request(self, action: Action, question: str) -> str:
        """Show the action, ask, and perform it only after a yes."""
        if action.kind in self._declined:
            return DECLINED
        self._show(action.describe())
        if not is_yes(self._ask(f"{question} [y/N] ")):
            self._declined.add(action.kind)
            return DECLINED
        try:
            action.perform()
        except OSError as exc:
            self._show(f"Not done: {exc}")
            return FAILED
        return DONE


def is_yes(typed: str) -> bool:
    """Only a plain yes. Enter, "maybe" and "yes please" are all no."""
    return typed.strip().casefold() in ("y", "yes")


def ask_at_keyboard(prompt: str) -> str:
    """What the person types, or nothing at all when there is no keyboard or they end the input."""
    if not sys.stdin or not sys.stdin.isatty():
        print(f"{prompt}(no keyboard)")
        return ""
    try:
        return input(prompt)
    except EOFError:
        print()
        return ""
