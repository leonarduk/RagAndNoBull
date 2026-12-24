"""Turns a request in plain words into a form, and gets the person to confirm it before anything is looked up.

The model fills in the form. Code checks it, because a wrong date looks as good as a right one: a date must agree with
the day the person named, and is always shown back with its weekday.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable

from app.agent_settings import AgentSettings, Values, as_text, fill
from app.approval import Ask, is_yes
from app.gtfs import clean
from app.live import parse_day
from app.providers import ToolModel

MAX_ROUNDS = 6  # questions and corrections before giving up
MAX_VALUE = 100  # characters
MAX_ENTRIES = 6  # in a list
MAX_REQUEST = 2_000

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY_WORD = re.compile(rf"\b(day after tomorrow|tomorrow|today|{'|'.join(_WEEKDAYS)})\b", re.IGNORECASE)
_ANY_DATE = re.compile(r"\d|\bweek|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.IGNORECASE)

PROMPT = """You fill in a form for {job}. Today is {today}.
The coming days: {calendar}.
Call fill_form once with what the request says. Leave out anything it does not say: never guess. Later lines answer
questions or correct earlier ones."""


def understand(request: str, settings: AgentSettings, model: ToolModel, today: dt.date) -> dict:
    """The form values the model found in the request, without any that are malformed."""
    days = [today + dt.timedelta(days=n) for n in range(1, 15)]
    system = PROMPT.format(job=settings.job, today=show_day(today), calendar=", ".join(f"{day:%A} {day.isoformat()}" for day in days))
    calls = model.choose_tools([{"role": "system", "content": system}, {"role": "user", "content": request}], [_form_tool(settings)])
    found = next((call.arguments for call in calls if call.name == "fill_form" and call.arguments), {})
    values = {}
    for field in settings.fields:
        value = _read(field.type, found.get(field.name))
        if value:
            values[field.name] = value
    return values


def agree_form(request: str, settings: AgentSettings, model: ToolModel, ask: Ask, show: Callable[[str], None],
               today: dt.date) -> dict | None:
    """The confirmed form, or None when the person stops."""
    for _ in range(MAX_ROUNDS):
        values = understand(request[-MAX_REQUEST:], settings, model, today)
        question = next_question(values, request, settings, today)
        if question:
            typed = ask(f"{question} ").strip()
            if not typed:
                return None
            request += f"\n{question} {typed}"
            continue
        show(describe(values, settings))
        typed = ask("Is this right? [y/N, or type what to change] ").strip()
        if is_yes(typed):
            return values
        if typed.casefold() in ("", "n", "no"):
            return None
        request += f"\nCorrection: {typed}"
    show("I could not get this right. Please start again with all the details in one sentence.")
    return None


def describe(values: Values, settings: AgentSettings) -> str:
    lines = ["I understood:"]
    for field in settings.fields:
        value = as_text(values.get(field.name, "")) or "(not given)"
        if field.type == "date" and field.name in values:
            value = show_day(parse_day(value))
        lines.append(f"  {field.name.capitalize()}: {value}")
    if settings.sent_outside:
        lines.append(f"Outside this computer: {fill(settings.sent_outside, values)}")
    return "\n".join(lines)


def show_day(day: dt.date) -> str:
    return f"{day:%A} {day.day} {day:%B %Y} ({day.isoformat()})"


def next_question(values: Values, request: str, settings: AgentSettings, today: dt.date) -> str | None:
    """What to ask the person next: about a doubtful date, or a missing field."""
    for field in settings.fields:
        if field.type == "date" and field.name in values:
            if problem := _date_problem(parse_day(as_text(values[field.name])), request, today):
                return f"{problem} {field.ask}".strip()
        if field.required and field.name not in values:
            return field.ask
    return None


def _date_problem(day: dt.date, request: str, today: dt.date) -> str | None:
    """Why the model's date cannot be trusted, if so."""
    if day < today:
        return f"{show_day(day)} is in the past."
    line = next((line for line in reversed(request.splitlines()) if _DAY_WORD.search(line)), "")
    words = {word.casefold() for word in _DAY_WORD.findall(line)}
    if not words:
        return None if _ANY_DATE.search(request) else "I did not find a date."
    relative = {"today": 0, "tomorrow": 1, "day after tomorrow": 2}
    named = {today + dt.timedelta(days=relative[word]) for word in words if word in relative}
    weekdays = {word for word in words if word in _WEEKDAYS}
    if day in named or _WEEKDAYS[day.weekday()] in weekdays or (not weekdays and re.search(r"\d", line)):
        return None
    return f"You wrote {' and '.join(sorted(words))}, but I read that as {show_day(day)}."


def _read(kind: str, value) -> str | tuple | None:
    """A value of the right kind, or None."""
    if kind == "list":
        entries = value if isinstance(value, list) else [value]
        texts = [_read("text", entry) for entry in entries[:MAX_ENTRIES]]
        return tuple(dict.fromkeys(text for text in texts if text))
    if not isinstance(value, str) or len(value) > MAX_VALUE:
        return None
    text = clean(value)
    if kind == "date":
        try:
            parse_day(text)
        except ValueError:
            return None
    if kind == "time" and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text, re.ASCII):
        return None
    return text


def _form_tool(settings: AgentSettings) -> dict:
    hints = {"date": " as YYYY-MM-DD", "time": " as HH:MM"}
    properties = {}
    for field in settings.fields:
        kind = {"type": "array", "items": {"type": "string"}} if field.type == "list" else {"type": "string"}
        properties[field.name] = {**kind, "description": field.description + hints.get(field.type, "")}
    return {"type": "function", "function": {"name": "fill_form", "description": "Record what the request says.",
                                             "parameters": {"type": "object", "properties": properties}}}
