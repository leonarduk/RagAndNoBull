"""Read a train timetable in GTFS, the common public format, and find direct trains between two places on a date.

A GTFS file is a zip of CSV tables: stops, trips, the times each trip calls at each stop, and the calendar of days it
runs. Everything here is treated as untrusted: sizes are limited, nothing is unpacked to disk, a time or date that does
not parse fails the whole file, and names are stripped of control characters and shortened.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import unicodedata
import zipfile
import zlib
from collections import Counter, defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass

MAX_UNPACKED = 300_000_000  # bytes, over all the tables that are read
MAX_NAME = 80  # characters
MAX_SERVICE_DAYS = 1_000  # longest calendar entry worth believing
MIN_SHARE_OF_BUSIEST_DAY = 0.25

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_TIME = re.compile(r"(\d{1,2}):([0-5]\d):([0-5]\d)")


class GtfsError(Exception):
    """The file is not a timetable this module can read."""


@dataclass(frozen=True)
class Train:
    number: str
    service: str  # the operator's product name, for example AVE
    origin: str  # station names; the last one possible when the train calls at several of the origins
    destination: str
    departs: dt.datetime  # local time at the station, without a time zone
    arrives: dt.datetime


@dataclass(frozen=True)
class Ride:
    trip_id: str
    from_stop: str
    to_stop: str


@dataclass(frozen=True)
class _Call:
    sequence: int
    stop_id: str
    arrives: int | None  # minutes after midnight on the day the trip starts; past 1440 is the next day
    departs: int | None
    can_board: bool
    can_leave: bool


class Timetable:
    def __init__(self, data: bytes, max_unpacked: int = MAX_UNPACKED):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                self._read(_Tables(archive, max_unpacked))
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, UnicodeDecodeError, csv.Error) as exc:
            raise GtfsError(f"not a readable GTFS zip: {exc}") from exc

    def _read(self, tables: _Tables) -> None:
        if any(tables.rows("frequencies.txt", (), optional=True)):
            raise GtfsError("trains given as 'every N minutes' are not supported")
        self.stations = {row["stop_id"]: clean(row["stop_name"]) for row in tables.rows("stops.txt", ("stop_id", "stop_name"))}
        services = {row["route_id"]: clean(row.get("route_short_name") or row.get("route_long_name") or "")
                    for row in tables.rows("routes.txt", ("route_id",))}
        self._trips = {
            row["trip_id"]: (row["service_id"], clean(row.get("trip_short_name", "")), services.get(row["route_id"], ""))
            for row in tables.rows("trips.txt", ("trip_id", "service_id", "route_id"))
        }
        self._calls: dict[str, list[_Call]] = defaultdict(list)
        columns = ("trip_id", "stop_id", "stop_sequence", "arrival_time", "departure_time")
        for row in tables.rows("stop_times.txt", columns):
            self._calls[row["trip_id"]].append(_Call(
                _number(row["stop_sequence"]), row["stop_id"], _minutes(row["arrival_time"]), _minutes(row["departure_time"]),
                can_board=row.get("pickup_type") != "1", can_leave=row.get("drop_off_type") != "1",
            ))
        for calls in self._calls.values():
            calls.sort(key=lambda call: call.sequence)
        self._running = _running_services(tables)
        trips_per_service = Counter(service_id for service_id, _, _ in self._trips.values())
        self._trips_on = {day: sum(trips_per_service[s] for s in running) for day, running in self._running.items()}
        if not self._calls or not any(self._trips_on.values()):
            raise GtfsError("the timetable has no trains in it")

    def covers(self, day: dt.date) -> bool:
        """Whether the timetable looks complete for this day.

        The dates in the file are not enough: Renfe's lists a handful of trains for months after the real timetable
        stops. A day far quieter than the busiest one is treated as not published yet.
        """
        return self._trips_on.get(day, 0) >= MIN_SHARE_OF_BUSIEST_DAY * max(self._trips_on.values())

    @property
    def last_day(self) -> dt.date:
        return max(day for day in self._trips_on if self.covers(day))

    def find_stations(self, text: str, places: Mapping[str, Collection[str]] | None = None) -> list[str]:
        """Station ids for a place: a configured place, else the exact station name, else every name with all the words."""
        wanted = _key(text)
        if not wanted:
            return []
        for place, station_ids in (places or {}).items():
            if _key(place) == wanted:
                return [station_id for station_id in station_ids if station_id in self.stations]
        keys = {station_id: _key(name) for station_id, name in self.stations.items()}
        exact = [station_id for station_id, key in keys.items() if key == wanted]
        words = set(wanted.split())
        return exact or [station_id for station_id, key in keys.items() if words <= set(key.split())]

    def trains(self, origins: Collection[str], destinations: Collection[str], day: dt.date) -> list[Train]:
        """Direct trains leaving any of the origins on this calendar day, earliest first."""
        return list(self.rides(origins, destinations, day))

    def rides(self, origins: Collection[str], destinations: Collection[str], day: dt.date) -> dict[Train, set[Ride]]:
        """The same trains, each with the trips behind it: a timetable can list one train as several trips."""
        found: dict[Train, set[Ride]] = defaultdict(set)
        for start_day in (day - dt.timedelta(days=1), day):  # a trip that began yesterday can call here after midnight
            running = self._running.get(start_day, ())
            midnight = dt.datetime.combine(start_day, dt.time())
            for trip_id, (service_id, number, service) in self._trips.items():
                if service_id not in running:
                    continue
                pair = _ride(self._calls.get(trip_id, ()), origins, destinations)
                if pair is None:
                    continue
                leaves, gets_in = pair[0].departs, pair[1].arrives
                assert leaves is not None and gets_in is not None  # _ride only returns calls that have them
                departs, arrives = midnight + dt.timedelta(minutes=leaves), midnight + dt.timedelta(minutes=gets_in)
                if departs.date() == day:
                    train = Train(number, service, self.stations.get(pair[0].stop_id, ""),
                                  self.stations.get(pair[1].stop_id, ""), departs, arrives)
                    found[train].add(Ride(trip_id, pair[0].stop_id, pair[1].stop_id))
        return dict(sorted(found.items(), key=lambda item: (item[0].departs, item[0].arrives, item[0].number)))

    def has_trip(self, trip_id: str) -> bool:
        return trip_id in self._trips


def clean(text: str) -> str:
    """One line of plain text, short enough that a name cannot carry a paragraph."""
    text = "".join(" " if unicodedata.category(char)[0] in "CZ" else char for char in text)
    return " ".join(text.split())[:MAX_NAME]


def _ride(calls: Sequence[_Call], origins: Collection[str], destinations: Collection[str]) -> tuple[_Call, _Call] | None:
    """Where to get on and off: the last origin before the first destination after it, if that is allowed."""
    start = None
    for call in calls:
        if start and call.stop_id in destinations and call.can_leave and call.arrives is not None:
            return start, call
        if call.stop_id in origins and call.can_board and call.departs is not None:
            start = call
    return None


class _Tables:
    """The CSV tables in the zip, with a limit on how much they may unpack to."""

    def __init__(self, archive: zipfile.ZipFile, max_unpacked: int):
        self._archive = archive
        self._names = set(archive.namelist())
        # zipfile stops reading a member at its declared size, so the declared sizes are a real limit
        if sum(info.file_size for info in archive.infolist()) > max_unpacked:
            raise GtfsError(f"the timetable unpacks to more than {max_unpacked} bytes")

    def rows(self, name: str, required: Sequence[str], optional: bool = False) -> Iterator[dict[str, str]]:
        if name not in self._names:
            if optional:
                return
            raise GtfsError(f"{name} is missing")
        with self._archive.open(name) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, "utf-8-sig", newline=""))
            header = [column.strip() for column in next(reader, [])]  # Renfe pads its lines with spaces
            if missing := set(required) - set(header):
                raise GtfsError(f"{name} has no column {', '.join(sorted(missing))}")
            for values in reader:
                if not any(value.strip() for value in values):
                    continue
                if len(values) < len(header):
                    raise GtfsError(f"{name} has a short line: {reader.line_num}")
                yield dict(zip(header, (value.strip() for value in values)))


def _running_services(tables: _Tables) -> dict[dt.date, set[str]]:
    """The services that run on each day: the weekly calendar, then its exceptions."""
    running: dict[dt.date, set[str]] = defaultdict(set)
    for row in tables.rows("calendar.txt", ("service_id", "start_date", "end_date", *_DAYS), optional=True):
        first, last = _date(row["start_date"]), _date(row["end_date"])
        if (last - first).days > MAX_SERVICE_DAYS:
            raise GtfsError(f"a service runs for more than {MAX_SERVICE_DAYS} days")
        for offset in range((last - first).days + 1):
            day = first + dt.timedelta(days=offset)
            if row[_DAYS[day.weekday()]] == "1":
                running[day].add(row["service_id"])
    for row in tables.rows("calendar_dates.txt", ("service_id", "date", "exception_type"), optional=True):
        change = {"1": running[_date(row["date"])].add, "2": running[_date(row["date"])].discard}.get(row["exception_type"])
        if change is None:
            raise GtfsError(f"unknown exception_type {clean(row['exception_type'])!r}")
        change(row["service_id"])
    return running


def _key(text: str) -> str:
    """For comparing names: no accents, case or punctuation."""
    plain = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
    return " ".join(re.findall(r"\w+", plain.casefold()))


def _minutes(text: str) -> int | None:
    if not text:
        return None  # GTFS allows a stop without a stated time; we cannot quote one
    match = _TIME.fullmatch(text)
    if not match:
        raise GtfsError(f"not a time: {clean(text)!r}")
    return int(match[1]) * 60 + int(match[2])


def _date(text: str) -> dt.date:
    try:
        return dt.datetime.strptime(text, "%Y%m%d").date()  # noqa: DTZ007 - a day has no time zone
    except ValueError:
        raise GtfsError(f"not a date: {clean(text)!r}") from None


def _number(text: str) -> int:
    if not (text.isascii() and text.isdigit() and len(text) < 10):
        raise GtfsError(f"not a number: {clean(text)!r}")
    return int(text)
