"""Live-data check: spot questions that no stored document can answer, before searching.

A question is live when its answer depends on a specific day, departure or current availability: tomorrow's ticket
price, whether seats are left, today's weather. A fixed fee, rule or published warning is not live, and is answered
with its retrieval date.

The subjects are corpus settings (<corpus>/settings.yaml); recognising a specific day is not. This is a word check, so
it will miss some live questions. The model's own not-covered reply is the next line of defence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

_DAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|"
          r"nov(?:ember)?|dec(?:ember)?)")
_SPECIFIC_TIME = re.compile(
    rf"\b(?:today|tonight|tomorrow|right now|at the moment|currently|{_DAY}"
    rf"|(?:this|next) (?:morning|afternoon|evening|week|weekend|month)"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {_MONTH}|{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?"
    rf"|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}[:.]\d{{2}}|\d{{1,2}} ?[ap]m)\b",
    re.IGNORECASE,
)
ALWAYS, WITH_SPECIFIC_TIME, EXCEPTION, NO_MATCH = "always", "with_specific_time", "exception", "no_match"
_KEYS = {"message", "always", "with_specific_time", "unless"}


class LiveDataError(Exception):
    """The corpus settings are malformed."""


@dataclass(frozen=True)
class LiveDataDecision:
    """Why a question counts as live, or not. It holds nothing that was typed: the phrase is as the settings write it."""
    live: bool
    reason: str  # ALWAYS or WITH_SPECIFIC_TIME when live; EXCEPTION when only an "unless" phrase stopped it; otherwise NO_MATCH
    phrase: str | None = None  # the phrase in the settings that decided it
    specific_time: bool = False  # the question names a day, date or time; not which one


@dataclass(frozen=True)
class LiveDataRules:
    message: str  # tells the reader where to look instead
    always: tuple[str, ...] = ()  # phrases that are live in any question
    with_specific_time: tuple[str, ...] = ()  # phrases that are live only next to a day, date or time
    unless: tuple[str, ...] = ()  # phrases showing the question is about a rule after all

    def matches(self, question: str) -> bool:
        return self.check(question).live

    def check(self, question: str) -> LiveDataDecision:
        text = " ".join(question.replace("\u2019", "'").split())
        timed = bool(_SPECIFIC_TIME.search(text))
        reason, phrase = ALWAYS, _first(text, self.always)
        if phrase is None and timed:
            reason, phrase = WITH_SPECIFIC_TIME, _first(text, self.with_specific_time)
        if phrase is None:
            return LiveDataDecision(False, NO_MATCH, None, timed)
        exception = _first(text, self.unless)
        if exception is not None:
            return LiveDataDecision(False, EXCEPTION, exception, timed)
        return LiveDataDecision(True, reason, phrase, timed)


def load_live_data(corpus_dir: str | Path) -> LiveDataRules | None:
    """The live_data section of <corpus>/settings.yaml, or None when the corpus has no such check."""
    path = Path(corpus_dir) / "settings.yaml"
    if not path.exists():
        return None
    section = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("live_data")
    if section is None:
        return None
    if not isinstance(section, dict) or not section.get("message"):
        raise LiveDataError(f"{path}: live_data needs a message")
    if unknown := set(section) - _KEYS:
        raise LiveDataError(f"{path}: unknown live_data settings: {', '.join(sorted(unknown))}")
    lists = {}
    for key in sorted(_KEYS - {"message"}):
        value = section.get(key) or []
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
            raise LiveDataError(f"{path}: live_data {key} must be a list of phrases")
        lists[key] = tuple(value)
    return LiveDataRules(message=str(section["message"]), **lists)


def _first(text: str, phrases: tuple[str, ...]) -> str | None:
    """The first phrase found: whole words only, ignoring case, with an optional plural s on the last word."""
    return next((phrase for phrase in phrases if re.search(rf"(?<!\w){re.escape(phrase)}s?(?!\w)", text, re.IGNORECASE)), None)
