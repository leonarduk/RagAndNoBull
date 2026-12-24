"""The approval gate: nothing with an effect happens until the person at the keyboard says yes to exactly that.

The gate shows the whole action, asks, and then performs the same object it showed. It keeps no approvals, so one yes
covers one action. A no is remembered, so the same kind of action cannot be asked for again in the run.

Each step is written to the audit trail before the next one happens. If that fails, the action is not performed.
"""
from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.audit import AGENT, APPROVED, DECLINED, DONE, FAILED, PERSON, STARTED, AuditedAction, AuditError, AuditTrail

Ask = Callable[[str], str]  # shows a prompt and returns what was typed


class Action(Protocol):
    @property
    def kind(self) -> str:
        """What sort of action it is, such as save_report."""

    def describe(self) -> str:
        """Everything the person needs to see before deciding."""

    def safe_details(self) -> Mapping[str, int]:
        """The numbers about it that may be kept in the audit trail. Nothing else about it is."""

    def perform(self) -> None:
        """Do it. Raises OSError when it cannot be done."""


@dataclass(frozen=True)  # frozen, so what is performed is what was shown
class SaveFile:
    path: Path
    text: str
    kind: str = "save_report"

    def describe(self) -> str:
        return f"{self.text}\n\nThe agent wants to save this report.\n  File: {self.path} (new, {len(self.text):,} characters)"

    def safe_details(self) -> dict:
        return {"characters": len(self.text)}  # not the file's name, which holds the date and places of the trip

    def perform(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("x", encoding="utf-8", newline="\n") as file:  # "x" refuses to overwrite
            file.write(self.text)


class Gate:
    """Stands between the agent and its actions. The audit trail has no default on purpose: without one, actions could go unrecorded."""

    def __init__(self, ask: Ask, audit: AuditTrail, show: Callable[[str], None] = print, run_id: str = ""):
        self._ask, self._audit, self._show, self._run_id = ask, audit, show, run_id
        self._declined: set[str] = set()

    def request(self, action: Action, question: str) -> str:
        """Show the action, ask, and perform it only after a yes."""
        shown, repeated = action.describe(), action.kind in self._declined
        if not repeated:
            self._show(shown)
        try:
            record = self._audit.propose(action.kind, action.safe_details(), shown, self._run_id)
            if repeated:
                record.add(DECLINED, AGENT, "declined_before")
                return DECLINED
            if not is_yes(self._ask(f"{question} [y/N] ")):
                self._declined.add(action.kind)
                record.add(DECLINED, PERSON)
                return DECLINED
            record.add(APPROVED, PERSON)
            record.add(STARTED, AGENT)
        except AuditError as exc:
            self._show(f"Not done: {exc}")
            return DECLINED if action.kind in self._declined else FAILED  # after a no, the no is the reason, recorded or not
        try:
            action.perform()
        except OSError as exc:  # any other error leaves "started" as the last record, so the outcome shows as unknown
            self._finish(record, FAILED, type(exc).__name__)  # not the message, which can hold the file's name
            self._show(f"Not done: {exc}")
            return FAILED
        self._finish(record, DONE)
        return DONE

    def _finish(self, record: AuditedAction, event: str, result: str = "") -> None:
        """The action has already happened or failed, so a problem here is only reported."""
        try:
            record.add(event, AGENT, result)
        except AuditError as exc:
            self._show(f"Warning: the outcome ({event}) is missing from the audit trail: {exc}")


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
