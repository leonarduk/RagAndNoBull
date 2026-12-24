"""Reads <corpus>/agent.yaml: the form the agent fills in, and the lookups that must always be done."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Union

import yaml

TYPES = ("text", "date", "time", "list")
_NAME = re.compile(r"\{(\w+)\}")

Value = Union[str, tuple]  # a list field holds a tuple of strings
Values = Mapping[str, Value]


class AgentConfigError(Exception):
    """agent.yaml is missing or malformed."""


@dataclass(frozen=True)
class Field:
    name: str
    type: str
    description: str
    required: bool = False
    ask: str = ""  # the question to the person when a required field is missing


@dataclass(frozen=True)
class Check:
    tool: str
    inputs: Mapping[str, str]  # templates, such as "{origin}"
    when: str = ""  # only when this field is filled in
    each: str = ""  # once for each entry in this list field
    covered_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentSettings:
    job: str
    title: str
    file: str
    fields: tuple[Field, ...]
    checks: tuple[Check, ...]
    sent_outside: str = ""


def fill(template: str, values: Values) -> str:
    """Put form values into a template. Values are never treated as templates themselves."""
    return _NAME.sub(lambda match: as_text(values.get(match[1], "")), template)


def fields_in(template: str) -> list[str]:
    return _NAME.findall(template)


def as_text(value: Value) -> str:
    return value if isinstance(value, str) else ", ".join(value)


def load_agent_settings(corpus_dir: str | Path) -> AgentSettings:
    path = Path(corpus_dir) / "agent.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        fields = tuple(Field(name=name, **entry) for name, entry in data.pop("fields").items())
        checks = tuple(Check(**{**entry, "covered_by": tuple(entry.get("covered_by", ()))}) for entry in data.pop("checks"))
        settings = AgentSettings(fields=fields, checks=checks, **data)
    except (OSError, yaml.YAMLError, AttributeError, KeyError, TypeError) as exc:
        raise AgentConfigError(f"cannot use {path}: {exc}") from exc
    _check(settings, path)
    return settings


def _check(settings: AgentSettings, path: Path) -> None:
    types = {field.name: field.type for field in settings.fields}
    templates = [settings.title, settings.file, settings.sent_outside]
    for check in settings.checks:
        templates += check.inputs.values()
        templates += [f"{{{name}}}" for name in (check.when, check.each) if name]
        if check.each and types.get(check.each) != "list":
            raise AgentConfigError(f"{path}: each must name a list field, not {check.each!r}")
    if not all(isinstance(template, str) for template in templates):
        raise AgentConfigError(f"{path}: titles and lookup inputs must be text")
    if unknown := {name for template in templates for name in fields_in(template)} - set(types):
        raise AgentConfigError(f"{path}: no such field: {', '.join(sorted(unknown))}")
    for field in settings.fields:
        if field.type not in TYPES:
            raise AgentConfigError(f"{path}: {field.name} has an unknown type {field.type!r}")
        if field.required and not field.ask:
            raise AgentConfigError(f"{path}: {field.name} is required, so it needs a question to ask")
