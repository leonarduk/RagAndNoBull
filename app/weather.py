"""Look up the forecast for one place and one day from an Open-Meteo style service.

Two requests: the place name to coordinates, then the forecast there. Only numbers and short names are taken from the
replies, and a reply that does not look right fails the lookup.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
import threading
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.gtfs import clean
from app.live import (
    FOUND,
    INVALID,
    LOOKUP_FAILED,
    NOT_FOUND,
    Downloader,
    LiveConfigError,
    LookupFailed,
    check_https,
    download,
    load_section,
    parse_day,
    phrases,
    stamp,
)

NEED_PLACE = "need_place"

DAYS_AHEAD = 15
MAX_AGE = dt.timedelta(minutes=30)
MAX_KEPT = 200  # forecasts in memory
MAX_REPLY = 1_000_000  # bytes
MAX_PLACE = 100  # characters
_KEYS = {"name", "page", "forecast", "places", "licence", "credit"}

# our name: (the service's name, lowest and highest believable value)
_VALUES = {
    "max_temperature_c": ("temperature_2m_max", -60, 60),
    "min_temperature_c": ("temperature_2m_min", -60, 60),
    "rain_mm": ("precipitation_sum", 0, 2000),  # also counts melted snow
    "chance_of_rain_percent": ("precipitation_probability_max", 0, 100),
    "max_wind_kmh": ("wind_speed_10m_max", 0, 400),
}
_SKY = {  # WMO weather codes, as the service documents them
    0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers", 85: "light snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}


@dataclass(frozen=True)
class WeatherSource:
    name: str
    page: str
    forecast: str
    places: str
    licence: str
    credit: str
    countries: tuple[str, ...]  # two-letter codes; places elsewhere are ignored
    not_included: tuple[str, ...] = ()


def load_weather_source(corpus_dir: str | Path) -> WeatherSource | None:
    section = load_section(corpus_dir, "weather", _KEYS, ("countries", "not_included"))
    if section is None:
        return None
    check_https(section["forecast"], section["places"])
    countries = phrases(section, "countries")
    if not countries:
        raise LiveConfigError("live.yaml: weather needs a list of countries")
    return WeatherSource(**{key: section[key] for key in _KEYS}, countries=countries, not_included=phrases(section, "not_included"))


class Weather:
    def __init__(self, source: WeatherSource, failure_message: str, downloader: Downloader | None = None,
                 now: Callable[[], dt.datetime] | None = None):
        self.source = source
        self._failure_message = failure_message
        self._download = downloader or (lambda url: download(url, MAX_REPLY, seconds=20))
        self._now = now or (lambda: dt.datetime.now(dt.UTC))
        self._lock = threading.Lock()
        self._kept: dict[tuple[str, dt.date], tuple[dt.datetime, dict]] = {}

    def lookup(self, place: str, date: str) -> dict:
        """A JSON-ready result. Problems are reported in "status", never raised."""
        now = self._now()
        try:
            day, name = parse_day(date), clean(place)
            if not name or len(place) > MAX_PLACE:
                raise ValueError(f"a place needs between 1 and {MAX_PLACE} characters")
        except ValueError as exc:
            return self._result(INVALID, now, message=str(exc))
        if not 0 <= (day - now.date()).days <= DAYS_AHEAD:
            return self._result(NOT_FOUND, now, date=date, reason="date_not_covered",
                                message=f"Forecasts run from today to {DAYS_AHEAD} days ahead.")
        with self._lock:
            key = (name.casefold(), day)
            fetched_at, details = self._kept.get(key, (None, None))
            if fetched_at is None or not dt.timedelta(0) <= now - fetched_at < MAX_AGE:
                try:
                    details = self._fetch(name, day)
                except LookupFailed as exc:
                    print(f"error: weather: {exc}", file=sys.stderr)
                    return self._result(LOOKUP_FAILED, now, message=f"The live lookup failed. {self._failure_message}")
                if len(self._kept) >= MAX_KEPT:
                    self._kept.clear()
                fetched_at = now
                self._kept[key] = (now, details)
        return self._result(now=now, fetched_at=fetched_at, date=date, **details)  # details holds the status

    def _fetch(self, name: str, day: dt.date) -> dict:
        found = [match for match in self._get(self.source.places, name=name, count=20, language="en", format="json").get("results", [])
                 if match["country_code"] in self.source.countries]
        if not found:
            return {"status": NEED_PLACE, "message": (
                f"No place with this name was found in {', '.join(self.source.countries)}. Ask the user to check it.")}
        best = found[0]  # the service's own first choice; the others are listed in the result
        reply = self._get(self.source.forecast, latitude=_number(best["latitude"], -90, 90),
                          longitude=_number(best["longitude"], -180, 180), timezone="auto", start_date=day, end_date=day,
                          daily=",".join(["weather_code", *(name for name, _, _ in _VALUES.values())]))
        try:
            daily = reply["daily"]
            if daily["time"] != [day.isoformat()]:
                raise LookupFailed("the forecast is for a different day")
            forecast = {ours: _number(daily[theirs][0], low, high) for ours, (theirs, low, high) in _VALUES.items()}
            sky = _SKY.get(daily["weather_code"][0], "not stated")
        except (KeyError, IndexError, TypeError) as exc:
            raise LookupFailed(f"unexpected forecast: {exc!r}") from exc
        return {"status": FOUND, "place": _label(best), "other_places_with_this_name": [
            _label(match) for match in found[1:6] if match["name"].casefold() == best["name"].casefold()],
            "forecast": {"sky": sky, **forecast}}

    def _get(self, address: str, **query) -> dict:
        body = self._download(f"{address}?{urllib.parse.urlencode(query)}").body
        try:
            reply = json.loads(body)
            for match in reply.get("results", []):
                if not all(isinstance(match[key], str) for key in ("name", "country_code")):
                    raise TypeError("a place without a name or country")
                match["latitude"], match["longitude"]
            return reply
        except (ValueError, RecursionError, AttributeError, KeyError, TypeError) as exc:
            raise LookupFailed(f"unexpected reply: {exc!r}") from exc

    def _result(self, status: str, now: dt.datetime, fetched_at: dt.datetime | None = None, **details) -> dict:
        return {
            "kind": "live_lookup",
            "status": status,
            **details,
            "not_included": list(self.source.not_included),
            "source": {
                "name": self.source.name,
                "url": self.source.page,
                "credit": self.source.credit,
                "licence": self.source.licence,
                "fetched_at": stamp(fetched_at),
                "looked_up_at": stamp(now),
            },
        }


def _label(match: dict) -> str:
    """Name, region and country, so that a mix-up between places is visible."""
    return ", ".join(clean(match[key]) for key in ("name", "admin1", "country") if isinstance(match.get(key), str) and match[key])


def _number(value, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise LookupFailed(f"not a believable number: {clean(str(value))!r}")
    return value
