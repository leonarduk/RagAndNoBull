"""Look up what the operator reports about today's trains: delays and cancellations, added to the timetable.

The feed (GTFS Realtime as JSON) names trips by the ids of the timetable published that day, so an older copy matches
almost nothing. That would look like "no delays", so it is checked. A cancellation has no date in the feed and is taken
to be for today, so nothing is answered around midnight. A train without a report is never called on time.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from app.gtfs import Ride, Timetable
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
    phrases,
    stamp,
)
from app.train_times import MAX_TRAINS, TrainTimes, check_request, describe_train, no_direct_train

CANCELLED = "cancelled"
RUNNING = "running"
NOT_STOPPING = "not_stopping_here"
UNCLEAR = "unclear"  # the reports disagree, or say something this module does not know
NO_REPORT = "no_report"

KEEP = dt.timedelta(seconds=30)  # how often the source changes
MAX_AGE = dt.timedelta(minutes=10)  # an older feed is not live
MIN_KNOWN = 0.8  # share of the feed's trips that must be in the timetable
MAX_DELAY = 24 * 3600  # seconds

_KEYS = {"name", "page", "download", "licence", "credit"}


@dataclass(frozen=True)
class StatusSource:
    name: str
    page: str
    download: str
    licence: str
    credit: str
    quiet_hours: tuple[int, int]  # UTC hours, from and until, when "today" is not certain
    not_included: tuple[str, ...] = ()


def load_status_source(corpus_dir: str | Path) -> StatusSource | None:
    section = load_section(corpus_dir, "train_status", _KEYS, ("quiet_hours_utc", "not_included"))
    if section is None:
        return None
    check_https(section["download"])
    hours = section.get("quiet_hours_utc")
    if not (isinstance(hours, list) and len(hours) == 2 and all(type(hour) is int and 0 <= hour <= 23 for hour in hours)
            and hours[0] > hours[1]):
        raise LiveConfigError("live.yaml: quiet_hours_utc must be two hours around midnight, such as [22, 2]")
    return StatusSource(**{key: section[key] for key in _KEYS}, quiet_hours=tuple(hours),
                        not_included=phrases(section, "not_included"))


@dataclass
class _Reports:
    """What the feed says about one trip. It can list a trip more than once, and disagree with itself."""
    cancelled: bool = False
    delays: set[int] = field(default_factory=set)  # seconds
    skipped: set[str] = field(default_factory=set)  # stop ids
    unknown: bool = False


@dataclass(frozen=True)
class _Feed:
    reports: dict[str, _Reports]
    made_at: dt.datetime


class TrainStatus:
    def __init__(self, source: StatusSource, trains: TrainTimes, failure_message: str, downloader: Downloader | None = None,
                 now: Callable[[], dt.datetime] | None = None):
        self.source = source
        self._trains = trains
        self._failure_message = failure_message
        self._download = downloader or download
        self._now = now or (lambda: dt.datetime.now(dt.UTC))
        self._lock = threading.Lock()
        self._latest: tuple[_Feed, dt.datetime] | None = None  # with when it was fetched

    def lookup(self, origin: str, destination: str, date: str, after: str | None = None) -> dict:
        """A JSON-ready result. Problems are reported in "status", never raised."""
        try:
            day, earliest = check_request(origin, destination, date, after)
        except ValueError as exc:
            return self._result(INVALID, message=str(exc))
        now = self._now().astimezone(dt.UTC)
        start, end = self.source.quiet_hours
        if now.hour >= start or now.hour < end:
            return self._result(NOT_FOUND, reason="around_midnight", message=(
                "Around midnight the source does not make clear which day a report is for. Try again in the morning."))
        if day != now.date():
            return self._result(NOT_FOUND, reason="not_today", date=day.isoformat(), message=(
                f"Delays and cancellations are only reported for today, {now.date().isoformat()}."))
        try:
            feed, fetched_at = self._current()
            timetable = self._matching_timetable(feed)
        except LookupFailed as exc:
            print(f"error: {exc}", file=sys.stderr)
            return self._result(LOOKUP_FAILED, message=f"The live lookup failed. {self._failure_message}")

        def result(status: str, **details) -> dict:
            return self._result(status, feed.made_at, fetched_at, date=day.isoformat(), **details)

        origins, destinations, problem = self._trains.stations(timetable, origin, destination)
        if problem:
            return result(**problem)
        rides = {train: trips for train, trips in timetable.rides(origins, destinations, day).items()
                 if earliest is None or train.departs.time() >= earliest}
        if not rides:
            return result(NOT_FOUND, **no_direct_train(after))
        return result(FOUND, total=len(rides), trains=[
            {**describe_train(train), **_state(trips, feed.reports)} for train, trips in list(rides.items())[:MAX_TRAINS]])

    def _current(self) -> tuple[_Feed, dt.datetime]:
        with self._lock:
            now = self._now()
            if self._latest and dt.timedelta(0) <= now - self._latest[1] < KEEP:
                return self._latest
            feed = _read(self._download(self.source.download).body)
            now = self._now()  # again, because a download takes time
            if abs(now - feed.made_at) > MAX_AGE:
                raise LookupFailed(f"{self.source.download}: the feed was made at {stamp(feed.made_at)}, so it is not live")
            self._latest = (feed, now)
            return self._latest

    def _matching_timetable(self, feed: _Feed) -> Timetable:
        """The timetable whose trip ids the feed uses, downloading a newer one if the copy does not fit."""
        for newer in (False, True):
            timetable = self._trains.timetable(newer)[0]
            if sum(map(timetable.has_trip, feed.reports)) >= MIN_KNOWN * len(feed.reports):
                return timetable
        raise LookupFailed(f"{self.source.download}: most of its trips are not in the timetable, so delays could be missed")

    def _result(self, status: str, made_at: dt.datetime | None = None, fetched_at: dt.datetime | None = None, **details) -> dict:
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
                "source_updated_at": stamp(made_at),
                "fetched_at": stamp(fetched_at),
                "looked_up_at": stamp(self._now()),
            },
        }


def _state(rides: Iterable[Ride], reports: dict[str, _Reports]) -> dict:
    """One train's state, from every report about any of its trips. When they disagree, it says so and picks no side."""
    found = [(ride, reports[ride.trip_id]) for ride in rides if ride.trip_id in reports]
    if not found:
        return {"state": NO_REPORT}
    delays = {delay for _, report in found for delay in report.delays}
    cancelled = {report.cancelled for _, report in found}
    if any(report.unknown for _, report in found) or len(delays) > 1 or len(cancelled) > 1 or (delays and True in cancelled):
        return {"state": UNCLEAR, "reported_delays_minutes": sorted({_whole_minutes(delay) for delay in delays}),
                "reported_cancelled": True in cancelled}
    if True in cancelled:
        return {"state": CANCELLED}
    if any({ride.from_stop, ride.to_stop} & report.skipped for ride, report in found):
        return {"state": NOT_STOPPING}
    return {"state": RUNNING, "delay_minutes": _whole_minutes(delays.pop())} if delays else {"state": NO_REPORT}


def _whole_minutes(seconds: int) -> int:
    return int(seconds / 60)


def _read(body: bytes) -> _Feed:
    """The feed is untrusted: only ids, delays and known states are kept, and anything of the wrong shape fails it."""
    reports: dict[str, _Reports] = defaultdict(_Reports)
    try:
        data = json.loads(body)
        made_at = dt.datetime.fromtimestamp(int(data["header"]["timestamp"]), dt.UTC)
        for entity in data["entity"]:
            if (update := entity.get("tripUpdate")) is None:
                continue
            relationship = update["trip"].get("scheduleRelationship", "SCHEDULED")
            if relationship == "ADDED":
                continue  # an extra train, which is not in the timetable
            trip_id = update["trip"]["tripId"]
            if not isinstance(trip_id, str):
                raise TypeError("a trip id must be text")
            report = reports[trip_id]
            if relationship == "CANCELED":
                report.cancelled = True
            elif relationship != "SCHEDULED":
                report.unknown = True
            if "delay" in update:
                delay = int(update["delay"])
                if abs(delay) > MAX_DELAY:
                    report.unknown = True
                else:
                    report.delays.add(delay)
            report.skipped |= {str(stop["stopId"]) for stop in update.get("stopTimeUpdate", [])
                               if stop.get("scheduleRelationship") == "SKIPPED"}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError, RecursionError) as exc:
        raise LookupFailed(f"the live feed is not in the expected format: {type(exc).__name__}") from exc
    return _Feed(dict(reports), made_at)
