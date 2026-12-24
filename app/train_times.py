"""Look up scheduled trains from a live source: download the timetable, keep it for a day, and answer with its source.

The source is configuration (<corpus>/live.yaml), so nothing here is specific to one operator. Every result says where
it came from and when. When the source cannot be used, the lookup fails: it never falls back to an old copy, stored
documents or a guess.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.gtfs import GtfsError, Timetable, Train, clean
from app.live import (
    FOUND,
    INVALID,
    LOOKUP_FAILED,
    NOT_FOUND,
    Download,
    Downloader,
    LiveConfigError,
    LookupFailed,
    are_strings,
    check_https,
    download,
    load_section,
    parse_day,
    phrases,
    stamp,
)

NEED_STATION = "need_station"  # the place is unknown, or could mean several stations

MAX_AGE = dt.timedelta(hours=24)
NEWER_AFTER = dt.timedelta(minutes=10)
RETRY_AFTER = dt.timedelta(minutes=1)  # do not hammer a source that has just failed
MAX_TRAINS = 40
MAX_CHOICES = 10
MAX_PLACE = 100  # characters

_KEYS = {"name", "page", "download", "licence", "credit"}


@dataclass(frozen=True)
class TimetableSource:
    name: str
    page: str  # where a reader can check it
    download: str
    licence: str
    credit: str
    not_included: tuple[str, ...] = ()
    places: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


def load_timetable_source(corpus_dir: str | Path) -> TimetableSource:
    section = load_section(corpus_dir, "timetable", _KEYS, ("not_included", "places"))
    if section is None:
        raise LiveConfigError(f"{Path(corpus_dir) / 'live.yaml'} has no timetable")
    check_https(section["download"])
    places = section.get("places") or {}
    if not isinstance(places, dict) or not all(are_strings(ids) for ids in places.values()):
        raise LiveConfigError("live.yaml: each place needs a list of station ids in quotes")
    return TimetableSource(**{key: section[key] for key in _KEYS}, not_included=phrases(section, "not_included"),
                           places={str(place): tuple(ids) for place, ids in places.items()})


class TrainTimes:
    def __init__(self, source: TimetableSource, cache_dir: str | Path, failure_message: str,
                 downloader: Downloader | None = None, now: Callable[[], dt.datetime] | None = None):
        self.source = source
        self._failure_message = failure_message
        self._download = downloader or download
        self._now = now or (lambda: dt.datetime.now(dt.UTC))
        self._zip_path = Path(cache_dir) / "timetable.zip"
        self._meta_path = Path(cache_dir) / "timetable.json"
        self._lock = threading.Lock()
        self._loaded: tuple[Timetable, dt.datetime, dt.datetime | None] | None = None  # with fetched and updated times
        self._failed_at: dt.datetime | None = None

    def lookup(self, origin: str, destination: str, date: str, after: str | None = None) -> dict:
        """A JSON-ready result. Problems are reported in "status", never raised."""
        try:
            day, earliest = check_request(origin, destination, date, after)
        except ValueError as exc:
            return self._result(INVALID, message=str(exc))
        try:
            timetable, fetched_at, updated_at = self.timetable()
        except LookupFailed as exc:
            print(f"error: {exc}", file=sys.stderr)
            return self._result(LOOKUP_FAILED, message=f"The live lookup failed. {self._failure_message}")

        def result(status: str, **details) -> dict:
            return self._result(status, fetched_at, updated_at, date=day.isoformat(), **details)

        origins, destinations, problem = self.stations(timetable, origin, destination)
        if problem:
            return result(**problem)
        if not timetable.covers(day):
            return result(NOT_FOUND, reason="date_not_covered", timetable_ends=timetable.last_day.isoformat(), message=(
                "The timetable is not published for this date. This does not mean that no trains will run."))
        trains = timetable.trains(origins, destinations, day)
        if earliest is not None:
            trains = [train for train in trains if train.departs.time() >= earliest]
        if not trains:
            return result(NOT_FOUND, **no_direct_train(after))
        return result(FOUND, total=len(trains), trains=[describe_train(train) for train in trains[:MAX_TRAINS]])

    def stations(self, timetable: Timetable, origin: str, destination: str) -> tuple[list[str], list[str], dict | None]:
        """The station ids of both places, or the details of the result that says why there are none."""
        stations = {}
        for role, text in (("origin", origin), ("destination", destination)):
            found = timetable.find_stations(text, self.source.places)
            configured = any(set(found) <= set(ids) for ids in self.source.places.values())
            if not found or (len(found) > 1 and not configured):
                names = sorted(timetable.stations[station] for station in found)
                return [], [], {"status": NEED_STATION, "place": role, "choices": names[:MAX_CHOICES], "message": (
                    f"Several stations match the {role}. Ask which one is meant." if found else
                    f"No station in this timetable matches the {role}. It may be spelled differently or served by others.")}
            stations[role] = found
        if set(stations["origin"]) & set(stations["destination"]):
            return [], [], {"status": INVALID, "message": "the origin and destination are the same place"}
        return stations["origin"], stations["destination"], None

    def timetable(self, newer: bool = False) -> tuple[Timetable, dt.datetime, dt.datetime | None]:
        """The timetable, when it was fetched and when the source last changed it. Raises LookupFailed.

        newer asks for a new download even though the copy is less than a day old, unless it is only minutes old.
        """
        with self._lock:
            return self._current(NEWER_AFTER if newer else MAX_AGE)

    def _result(self, status: str, fetched_at: dt.datetime | None = None, updated_at: dt.datetime | None = None,
                **details) -> dict:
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
                "source_updated_at": stamp(updated_at),
                "fetched_at": stamp(fetched_at),
                "looked_up_at": stamp(self._now()),
            },
        }

    def _current(self, max_age: dt.timedelta) -> tuple[Timetable, dt.datetime, dt.datetime | None]:
        """The timetable in memory, else the copy on disk, else a new download: whichever is young enough."""
        now = self._now()
        if self._loaded is None:
            self._loaded = self._from_disk()
        if self._loaded and dt.timedelta(0) <= now - self._loaded[1] < max_age:
            return self._loaded
        if self._failed_at and dt.timedelta(0) <= now - self._failed_at < RETRY_AFTER:
            raise LookupFailed("the last download failed less than a minute ago")
        try:
            new = self._download(self.source.download)
            timetable = Timetable(new.body)  # checked before it replaces the old copy
        except (LookupFailed, GtfsError) as exc:
            self._failed_at = now
            raise LookupFailed(f"{self.source.download}: {exc}") from exc
        self._failed_at = None
        self._loaded = (timetable, now, new.updated_at)
        self._to_disk(new, now)
        return self._loaded

    def _from_disk(self) -> tuple[Timetable, dt.datetime, dt.datetime | None] | None:
        try:
            meta = json.loads(self._meta_path.read_text(encoding="utf-8"))
            if meta["download"] != self.source.download:
                return None
            fetched_at = dt.datetime.fromisoformat(meta["fetched_at"])
            updated_at = dt.datetime.fromisoformat(meta["updated_at"]) if meta["updated_at"] else None
            if not dt.timedelta(0) <= self._now() - fetched_at < MAX_AGE:
                return None
            return Timetable(self._zip_path.read_bytes()), fetched_at, updated_at
        except (OSError, ValueError, KeyError, TypeError, GtfsError):
            return None  # no usable copy: download it again

    def _to_disk(self, new: Download, now: dt.datetime) -> None:
        """The details are removed first and written last, so they never describe a different zip."""
        meta = {"download": self.source.download, "fetched_at": now.isoformat(),
                "updated_at": new.updated_at.isoformat() if new.updated_at else None}
        try:
            self._zip_path.parent.mkdir(parents=True, exist_ok=True)
            self._meta_path.unlink(missing_ok=True)
            for path, body in ((self._zip_path, new.body), (self._meta_path, json.dumps(meta).encode("utf-8"))):
                part = path.with_name(path.name + ".part")
                part.write_bytes(body)
                os.replace(part, path)
        except OSError as exc:
            print(f"warning: cannot keep the timetable for later: {exc}", file=sys.stderr)


def check_request(origin: str, destination: str, date: str, after: str | None) -> tuple[dt.date, dt.time | None]:
    """The date and time asked for. Raises ValueError with what to correct."""
    day, earliest = parse_day(date), _parse_time(after)
    for place in (origin, destination):
        if not clean(place) or len(place) > MAX_PLACE:
            raise ValueError(f"a place needs between 1 and {MAX_PLACE} characters")
    return day, earliest


def no_direct_train(after: str | None) -> dict:
    return {"reason": "no_direct_train", "message": (
        f"This timetable lists no direct train {f'from {after} ' if after else ''}on this date. "
        "It does not cover journeys with a change or other companies' trains.")}


def describe_train(train: Train) -> dict:
    return {
        "train": train.number,
        "service": train.service,
        "from": train.origin,
        "to": train.destination,
        "departs": train.departs.strftime("%H:%M"),
        "arrives": train.arrives.strftime("%H:%M"),
        "arrives_on": train.arrives.date().isoformat(),
        "minutes": int((train.arrives - train.departs).total_seconds() // 60),
    }


def _parse_time(text: str | None) -> dt.time | None:
    if text is None:
        return None
    if not re.fullmatch(r"\d{2}:\d{2}", text, re.ASCII):
        raise ValueError("the time must look like 09:30")
    return dt.time.fromisoformat(text)
