import datetime as dt
import json

import pytest

from app.gtfs import Timetable
from app.live import Download, LiveConfigError, LookupFailed
from app.train_status import StatusSource, TrainStatus, load_status_source
from app.train_times import TimetableSource, TrainTimes
from gtfs_sample import TABLES, make_zip

NOW = dt.datetime(2030, 1, 7, 9, 0, tzinfo=dt.timezone.utc)
TIMETABLE = TimetableSource(name="Sample trains", page="p", download="https://example.test/t.zip", licence="l", credit="c",
                            places={"Alba": ("A1", "A2"), "Brezo": ("B1",)})
SOURCE = StatusSource(name="Sample delays", page="https://example.test/live", download="https://example.test/live.json",
                      licence="CC BY 4.0", credit="Source: Sample", quiet_hours=(22, 2), not_included=("reasons",))


def update(trip, relationship="SCHEDULED", delay=None, skipped=()):
    """One report in Renfe's format, with invented values."""
    entity = {"trip": {"tripId": trip, "scheduleRelationship": relationship}}
    if delay is not None:
        entity |= {"delay": delay, "stopTimeUpdate": [{"arrival": {"delay": delay, "time": "1"}, "stopId": "C1"}]}
    if skipped:
        entity["stopTimeUpdate"] = [{"stopId": stop, "scheduleRelationship": "SKIPPED"} for stop in skipped]
    return {"id": f"TU_{trip}", "tripUpdate": entity}


def feed(*updates, made_at=NOW):
    return json.dumps({"header": {"timestamp": str(int(made_at.timestamp()))}, "entity": list(updates)}).encode()


class World:
    """A timetable, a live feed and a clock, each of which a test can change."""

    def __init__(self, folder):
        self.time, self.feed, self.zip, self.fetched = NOW, feed(), make_zip(), []
        self.trains = TrainTimes(TIMETABLE, folder, "Check the operator.", self.download, lambda: self.time)
        self.status = TrainStatus(SOURCE, self.trains, "Check the operator.", self.download, lambda: self.time)

    def download(self, url):
        self.fetched.append(url)
        body = self.feed if url == SOURCE.download else self.zip
        if isinstance(body, Exception):
            raise body
        return Download(body, None)

    def look(self, origin="Alba", destination="Brezo", date="2030-01-07", after=None):
        return self.status.lookup(origin, destination, date, after)

    def states(self):
        return {train["train"]: {key: value for key, value in train.items() if key in (
            "state", "delay_minutes", "reported_delays_minutes", "reported_cancelled")} for train in self.look()["trains"]}


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_each_train_gets_its_own_report(world):
    world.feed = feed(update("T1", delay=930), update("T2", "CANCELED"))
    assert world.states() == {"00199": {"state": "no_report"}, "00101": {"state": "running", "delay_minutes": 15},
                              "00102": {"state": "cancelled"}}


def test_a_result_shows_its_source_and_when_the_report_was_made(world):
    world.feed = feed(made_at=NOW - dt.timedelta(minutes=2))
    result = world.look(after="08:00")
    assert (result["kind"], result["status"], result["date"], result["total"]) == ("live_lookup", "found", "2030-01-07", 2)
    assert result["trains"][0]["departs"] == "08:15" and result["not_included"] == ["reasons"]
    assert result["source"] == {
        "name": "Sample delays", "url": "https://example.test/live", "credit": "Source: Sample", "licence": "CC BY 4.0",
        "source_updated_at": "2030-01-07T08:58:00Z", "fetched_at": "2030-01-07T09:00:00Z", "looked_up_at": "2030-01-07T09:00:00Z"}


@pytest.mark.parametrize("seconds, minutes", [(0, 0), (-120, -2), (59, 0), (3600, 60)])
def test_on_time_early_and_late_are_all_running(world, seconds, minutes):
    world.feed = feed(update("T1", delay=seconds))
    assert world.states()["00101"] == {"state": "running", "delay_minutes": minutes}


@pytest.mark.parametrize("reports, delays, cancelled", [
    ([update("T1", delay=1080), update("T1", "CANCELED")], [18], True),
    ([update("T1", delay=3480), update("T1", delay=-120)], [-2, 58], False),
    ([update("T1", "CANCELED", delay=600)], [10], True),
    ([update("T1", "SOMETHING_NEW")], [], False),
    ([update("T1", delay=999_999)], [], False),
])
def test_reports_that_disagree_or_are_unknown_are_unclear(world, reports, delays, cancelled):
    world.feed = feed(*reports)
    assert world.states()["00101"] == {"state": "unclear", "reported_delays_minutes": delays, "reported_cancelled": cancelled}


def test_the_same_report_twice_is_not_a_conflict(world):
    world.feed = feed(update("T1", delay=600), update("T1", delay=600), update("T2", "CANCELED"), update("T2", "CANCELED"))
    states = world.states()
    assert states["00101"] == {"state": "running", "delay_minutes": 10} and states["00102"] == {"state": "cancelled"}


def test_two_trips_behind_one_train_are_both_checked(world):
    twin = {name: TABLES[f"{name}.txt"] for name in ("trips", "stop_times")}
    twin["trips"] += "R1,DAILY,T2B,00102\n"
    twin["stop_times"] += "T2B,18:00:00,18:00:00,A2,01,0,1\nT2B,20:15:00,20:15:00,B1,02,1,0\n"
    world.zip = make_zip(**twin)
    world.feed = feed(update("T2", delay=300), update("T2B", "CANCELED"))
    assert world.states()["00102"] == {"state": "unclear", "reported_delays_minutes": [5], "reported_cancelled": True}


@pytest.mark.parametrize("stop, state", [("A2", "not_stopping_here"), ("B1", "not_stopping_here"), ("C1", "no_report")])
def test_a_skipped_stop_matters_only_at_the_two_stations(world, stop, state):
    world.feed = feed(update("T1", skipped=[stop]))
    assert world.states()["00101"]["state"] == state


def test_a_late_train_that_skips_the_station_is_not_just_running(world):
    world.feed = feed(update("T1", delay=600), update("T1", skipped=["A2"]))
    assert world.states()["00101"] == {"state": "not_stopping_here"}


def test_only_today_is_answered_and_nothing_is_downloaded_for_another_day(world):
    result = world.look(date="2030-01-08")
    assert (result["status"], result["reason"]) == ("not_found", "not_today") and "2030-01-07" in result["message"]
    assert world.fetched == []


@pytest.mark.parametrize("hour, answered", [(21, True), (22, False), (23, False), (0, False), (1, False), (2, True)])
def test_nothing_is_answered_around_midnight(world, hour, answered):
    world.time = NOW.replace(hour=hour)
    world.feed = feed(made_at=world.time)
    result = world.look()
    assert (result["status"] == "found") == answered
    assert answered or (result["reason"] == "around_midnight" and world.fetched == [])


def test_an_old_timetable_is_replaced_when_the_feed_uses_newer_trip_ids(world):
    world.trains.timetable()
    world.zip = make_zip(**{name: TABLES[f"{name}.txt"].replace("T1", "NEW1") for name in ("trips", "stop_times")})
    world.time += dt.timedelta(hours=1)
    world.feed = feed(update("NEW1", delay=600), made_at=world.time)
    assert world.states()["00101"] == {"state": "running", "delay_minutes": 10}
    assert world.fetched.count(TIMETABLE.download) == 2


def test_a_feed_that_never_matches_fails_without_repeated_downloads(world):
    world.feed = feed(update("OTHER1", delay=600), update("OTHER2", "CANCELED"))
    results = [world.look() for _ in range(3)]
    assert {result["status"] for result in results} == {"lookup_failed"} and "trains" not in results[0]
    assert world.fetched.count(TIMETABLE.download) == 1


def test_an_added_train_does_not_count_as_a_mismatch(world):
    world.feed = feed(update("SPECIAL", "ADDED"))
    assert world.look()["status"] == "found"


@pytest.mark.parametrize("body", [
    LookupFailed("secret-internal-host"), b"<html>", b"[]", b'{"header": {"timestamp": "x"}, "entity": []}',
    b'{"header": {"timestamp": "1893999600"}, "entity": [{"tripUpdate": {"trip": {}}}]}',
    feed(update(None)), b"[" * 100_000,
    feed(made_at=NOW - dt.timedelta(minutes=11)), feed(made_at=NOW + dt.timedelta(minutes=11)),
])
def test_a_feed_that_is_down_broken_or_old_is_a_failed_lookup(world, body):
    world.feed = body
    result = world.look()
    assert result["status"] == "lookup_failed" and result["message"] == "The live lookup failed. Check the operator."


def test_the_fetch_time_is_when_the_download_ended(world):
    def slow(url):
        world.time += dt.timedelta(seconds=5)
        return Download(world.feed if url == SOURCE.download else world.zip, None)

    status = TrainStatus(SOURCE, world.trains, "Check.", slow, lambda: world.time)
    assert status.lookup("Alba", "Brezo", "2030-01-07")["source"]["fetched_at"] == "2030-01-07T09:00:05Z"


def test_the_feed_is_kept_for_half_a_minute(world):
    for seconds in (0, 29, 31):
        world.time = NOW + dt.timedelta(seconds=seconds)
        world.look()
    assert world.fetched.count(SOURCE.download) == 2


@pytest.mark.parametrize("request_, status", [
    ({"date": "today"}, "invalid_request"), ({"after": "9"}, "invalid_request"), ({"origin": ""}, "invalid_request"),
    ({"destination": "Alba"}, "invalid_request"), ({"destination": "Nowhere"}, "need_station"),
    ({"after": "23:00"}, "not_found"),
])
def test_requests_are_checked_as_for_train_times(world, request_, status):
    assert world.look(**request_)["status"] == status


def test_rides_and_trains_agree():
    timetable, day = Timetable(make_zip()), dt.date(2030, 1, 7)
    rides = timetable.rides(["A1", "A2"], ["B1"], day)
    assert list(rides) == timetable.trains(["A1", "A2"], ["B1"], day)
    assert [ride.trip_id for trips in rides.values() for ride in trips] == ["NIGHT", "T1", "T2"]


def test_the_travel_settings_load_and_a_corpus_may_have_none(tmp_path):
    source = load_status_source("travel")
    assert source.quiet_hours == (22, 2) and source.download.startswith("https://")
    (tmp_path / "live.yaml").write_text("timetable: {}\n", encoding="utf-8")
    assert load_status_source(tmp_path) is None


@pytest.mark.parametrize("change", ["quiet_hours_utc: [2, 22]", "quiet_hours_utc: [22]", "quiet_hours_utc: [22, 24]", "other: 1"])
def test_bad_settings_are_reported(tmp_path, change):
    hours = "" if change.startswith("quiet") else "  quiet_hours_utc: [22, 2]\n"
    (tmp_path / "live.yaml").write_text(
        f"train_status:\n  name: n\n  page: p\n  download: https://x.test\n  licence: l\n  credit: c\n{hours}  {change}\n", encoding="utf-8")
    with pytest.raises(LiveConfigError):
        load_status_source(tmp_path)
