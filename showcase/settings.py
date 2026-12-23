"""Settings for the public page.

<corpus>/showcase.yaml says what the page shows, and is committed. The showcase section of config.yaml says how this
server runs: its limits, its prices and its spending cap. Every limit has a cautious default. The cap and the prices
have none, so a model that costs money cannot be used until somebody has chosen them.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

from app.providers import Config, ConfigError, RoleAssignment

OUTPUT_LIMITS = ("max_tokens", "max_completion_tokens")  # providers disagree on the name


@dataclass(frozen=True)
class Credit:
    """What one licence asks to be shown with its text. {url} stands for the page."""
    text: str
    licence_url: str
    history_url: str = ""
    answer_note: str = ""  # shown when an answer cites a source under this licence


@dataclass(frozen=True)
class Page:
    title: str
    intro: str
    advice: str  # that this is a demo, and where the official advice is
    examples: tuple[str, ...]
    credits: dict[str, Credit]  # by licence, spelled as in sources.yaml
    alert_when_worse_by: dict[str, int]  # how many more questions must get worse than better, for search and for outcomes


@dataclass(frozen=True)
class Price:
    """For a million tokens, which is also millionths of the currency for one token."""
    input: Decimal
    output: Decimal


@dataclass(frozen=True)
class Spending:
    currency: str = "USD"
    monthly_cap: Decimal | None = None
    max_output_tokens: int = 600
    output_limit: str = "max_tokens"
    prices: dict[str, Price] = field(default_factory=dict)  # by model name


@dataclass(frozen=True)
class Limits:
    question_characters: int = 300
    questions_per_hour: int = 10  # for each visitor
    questions_per_day: int = 30
    at_once: int = 1  # questions being answered at the same time
    waiting: int = 4  # questions that may wait for a turn; any more are turned away


@dataclass(frozen=True)
class Serving:
    limits: Limits = Limits()
    spending: Spending = Spending()
    hosts: tuple[str, ...] = ()  # the names visitors use to reach this server, besides localhost
    visitor_header: str = ""  # the header in which the hosting company passes on a visitor's address


def load_page(corpus_dir: str | Path) -> Page:
    path = Path(corpus_dir) / "showcase.yaml"
    if not path.exists():
        raise ConfigError(f"{path} not found: it says what the public page shows")
    data = _section(str(path), yaml.safe_load(path.read_text(encoding="utf-8")), {f.name for f in fields(Page)})
    for key in ("title", "intro", "advice"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ConfigError(f"{path}: {key} is missing")
    credits = {}
    for licence, spec in _section(f"{path} credits", data.get("credits")).items():
        spec = _section(f"{path} credits, {licence}", spec, {f.name for f in fields(Credit)})
        if not spec.get("text") or not spec.get("licence_url"):
            raise ConfigError(f"{path} credits, {licence}: text and licence_url are both needed")
        credits[str(licence)] = Credit(**{key: str(value).strip() for key, value in spec.items()})
    alert = {"search": 2, "outcomes": 3, **_section(f"{path} alert_when_worse_by", data.get("alert_when_worse_by"), {"search", "outcomes"})}
    for key, value in alert.items():
        _whole(f"{path} alert_when_worse_by: {key}", value, 1)
    return Page(data["title"].strip(), data["intro"].strip(), data["advice"].strip(),
                _names(f"{path} examples", data.get("examples")), credits, alert)


def load_serving(config: Config) -> Serving:
    data = _section("showcase", config.raw.get("showcase"), {"limits", "spending", "hosts", "visitor_header"})
    limits = _section("showcase limits", data.get("limits"), {f.name for f in fields(Limits)})
    for key, value in limits.items():
        _whole(f"showcase limits: {key}", value, 0 if key == "waiting" else 1)
    return Serving(Limits(**limits), _spending(data.get("spending")),
                   tuple(name.lower() for name in _names("showcase hosts", data.get("hosts"))), str(data.get("visitor_header") or ""))


def _spending(data: object) -> Spending:
    where = "showcase spending"
    data = _section(where, data, {f.name for f in fields(Spending)})
    prices = {}
    for model, spec in _section(f"{where} prices", data.get("prices")).items():
        spec = _section(f"{where} prices, {model}", spec, {"input", "output"})
        if "input" not in spec:
            raise ConfigError(f"{where} prices, {model}: input is missing")
        prices[str(model)] = Price(_money(f"{where} prices, {model}: input", spec["input"]),
                                   _money(f"{where} prices, {model}: output", spec.get("output", 0)))
    out: dict = {"prices": prices}
    if data.get("monthly_cap") is not None:
        out["monthly_cap"] = _money(f"{where}: monthly_cap", data["monthly_cap"])
    if "max_output_tokens" in data:
        out["max_output_tokens"] = _whole(f"{where}: max_output_tokens", data["max_output_tokens"], 1)
    if "output_limit" in data:
        if data["output_limit"] not in OUTPUT_LIMITS:
            raise ConfigError(f"{where}: output_limit must be one of {', '.join(OUTPUT_LIMITS)}")
        out["output_limit"] = data["output_limit"]
    if data.get("currency"):
        out["currency"] = str(data["currency"])
    return Spending(**out)


def prices_for(roles: list[RoleAssignment], spending: Spending) -> dict[str, Price]:
    """The price of every model in use. A model on this computer is free unless it is given a price."""
    prices = {}
    for role in roles:
        price = spending.prices.get(role.model)
        if price is None and role.hosted:
            raise ConfigError(f"no price for {role.model}: without one its cost cannot be counted, so add it under "
                              "'showcase: spending: prices' in config.yaml")
        prices[role.model] = price or Price(Decimal(0), Decimal(0))
    if spending.monthly_cap is None and any(role.hosted or prices[role.model].input or prices[role.model].output for role in roles):
        raise ConfigError("a model that costs money needs a monthly_cap under 'showcase: spending' in config.yaml")
    return prices


def _section(where: str, data: object, known: set[str] | None = None) -> dict:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{where}: expected settings with names, not {type(data).__name__}")
    if known is not None and (unknown := set(map(str, data)) - known):  # a misspelled limit must not be ignored
        raise ConfigError(f"{where}: unknown settings: {', '.join(sorted(unknown))}")
    return data


def _names(where: str, value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ConfigError(f"{where}: expected a list of texts")
    return tuple(item.strip() for item in value)


def _whole(where: str, value: object, least: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < least:
        raise ConfigError(f"{where} must be a whole number, {least} or more, not {value!r}")
    return value


def _money(where: str, value: object) -> Decimal:
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        amount = Decimal(-1)
    if isinstance(value, bool) or not amount.is_finite() or amount < 0:
        raise ConfigError(f"{where} must be a number, 0 or more, not {value!r}")
    return amount
