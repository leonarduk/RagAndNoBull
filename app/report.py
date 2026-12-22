"""Builds the agent's report from the tool results. No model writes here.

Text from outside goes in with control characters removed and cannot start a heading, so it cannot pass itself off as
another part of the report.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from pathlib import Path

from app.agent import STORED_DOCUMENTS, Findings, Lookup
from app.agent_settings import AgentSettings, Values, as_text, fill

MAX_NAME = 80  # characters


def build_report(values: Values, settings: AgentSettings, findings: Findings, today: dt.date) -> str:
    good = [lookup for lookup in findings.lookups if lookup.result.get("status") in _GOOD]
    live = [lookup for lookup in good if lookup.tool != STORED_DOCUMENTS]
    rules = [lookup for lookup in good if lookup.tool == STORED_DOCUMENTS]
    lines = [f"# {_line(fill(settings.title, values))}", "",
             f"Made on {today.isoformat()} from lookups and stored documents. Check anything important at its source.", ""]
    lines += [f"- {field.name.capitalize()}: {_line(as_text(values[field.name]))}" for field in settings.fields if field.name in values]
    if live:
        lines += ["", "## Live lookups"]
        for lookup in live:
            lines += ["", *_LIVE[lookup.tool](lookup), *_live_source(lookup.result)]
    if rules:
        lines += ["", "## Rules, from stored documents", "",
                  "A language model wrote these answers from the sources listed. Prices and rules can change after the date shown."]
        for lookup in rules:
            lines += ["", *_answer(lookup)]
    lines += ["", "## Not found or not checked", ""]
    lines += [f"- {_failure(lookup)}" for lookup in findings.lookups if lookup not in good]
    lines += [f"- {problem}" for problem in findings.problems]
    missing = dict.fromkeys(_line(item) for lookup in findings.lookups for item in lookup.result.get("not_included", ()))
    if missing:
        lines.append(f"- Never included in these lookups: {'; '.join(missing)}.")
    if lines[-1] == "":
        lines.append("- Nothing was reported missing.")
    return "\n".join(lines) + "\n"


def report_path(folder: Path, values: Values, settings: AgentSettings) -> Path:
    """A new file in the folder. The name is made only of a-z, 0-9 and hyphens."""
    text = unicodedata.normalize("NFKD", fill(settings.file, values)).encode("ascii", "ignore").decode().lower()
    name = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:MAX_NAME] or "report"
    path, number = folder / f"{name}.md", 2
    while path.exists():
        path, number = folder / f"{name}-{number}.md", number + 1
    return path


def _trains(lookup: Lookup) -> list[str]:
    result, inputs = lookup.result, lookup.inputs
    after = f", from {inputs['after']}" if "after" in inputs else ""
    lines = [f"### Direct trains, {_line(inputs['origin'])} to {_line(inputs['destination'])}, {result['date']}{after}", ""]
    for train in result["trains"]:
        day = "" if train["arrives_on"] == result["date"] else f" on {train['arrives_on']}"
        lines.append(_line(f"- {train['departs']} to {train['arrives']}{day}: {train['service']} {train['train']}, "
                           f"{train['from']} to {train['to']}, {train['minutes']} minutes"))
    if result["total"] > len(result["trains"]):
        lines.append(f"- and {result['total'] - len(result['trains'])} more")
    return lines


def _weather(lookup: Lookup) -> list[str]:
    result, forecast = lookup.result, lookup.result["forecast"]
    lines = [f"### Weather forecast, {_line(result['place'])}, {result['date']}", "",
             _line(f"- {forecast['sky']}, {forecast['min_temperature_c']} to {forecast['max_temperature_c']} °C"),
             f"- Rain: {forecast['rain_mm']} mm, {forecast['chance_of_rain_percent']}% chance",
             f"- Wind: up to {forecast['max_wind_kmh']} km/h"]
    if others := result.get("other_places_with_this_name"):
        lines.append(f"- Other places with this name: {_line('; '.join(others))}")
    return lines


def _live_source(result: dict) -> list[str]:
    source = result["source"]
    return ["", _line(f"Source: {source['name']}, {source['url']}. {source['credit']}. {source['licence']}. "
                      f"Looked up {source['looked_up_at']}, data fetched {source['fetched_at']}.")]


def _answer(lookup: Lookup) -> list[str]:
    result = lookup.result
    lines = [f"### Asked: {_line(lookup.inputs['question'])}", ""]
    lines += [f"> {_line(line)}" for line in result["answer"].splitlines() if line.strip()]
    if result.get("message"):
        lines += ["", f"Note: {_line(result['message'])}"]
    lines.append("")
    pages: dict[str, list[int]] = {}  # several passages often come from one page
    for source in result["sources"]:
        community = ", written by volunteers" if source["community"] else ""
        page = _line(f"{source['title']}{community}, retrieved {source['retrieved_on']}, {source['licence']}: {source['url']}")
        pages.setdefault(page, []).append(source["number"])
    return lines + [f"- {''.join(f'[{number}]' for number in numbers)} {page}" for page, numbers in pages.items()]


def _failure(lookup: Lookup) -> str:
    message = lookup.result.get("message") or "No result."
    choices = lookup.result.get("choices")
    asked = " to ".join(value for key, value in lookup.inputs.items() if key in ("origin", "destination")) or next(iter(lookup.inputs.values()))
    return _line(f"{_LABELS[lookup.tool]} ({asked}): {message}{' Choices: ' + ', '.join(choices) + '.' if choices else ''}")


def _line(text: str) -> str:
    """One line, without control or invisible formatting characters."""
    return " ".join("".join(" " if unicodedata.category(char) in ("Cc", "Zl", "Zp") else char for char in str(text)
                            if unicodedata.category(char) != "Cf").split())


_GOOD = ("found", "answered")
_LIVE = {"train_times": _trains, "weather_forecast": _weather}
_LABELS = {"train_times": "Trains", "weather_forecast": "Weather", STORED_DOCUMENTS: "Question"}
