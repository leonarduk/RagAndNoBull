import datetime as dt
import http.server
import threading

import pytest
from gtfs_sample import make_zip

from app.live import Download, LiveConfigError, LookupFailed, download
from app.train_times import TimetableSource, TrainTimes, load_timetable_source

START = dt.datetime(2030, 1, 6, 9, 0, tzinfo=dt.UTC)
UPDATED = dt.datetime(2030, 1, 6, 0, 8, tzinfo=dt.UTC)
SOURCE = TimetableSource(name="Sample trains", page="https://example.test/data", download="https://example.test/t.zip",
                         licence="CC BY 4.0", credit="Source: Sample", not_included=("fares",),
                         places={"Alba": ("A1", "A2"), "Brezo": ("B1",)})


class Web:
    """Stands in for the network: serves `body`, or fails with it when it is an exception."""

    def __init__(self, body=None):
        self.body, self.calls = make_zip() if body is None else body, 0

    def __call__(self, url):
        assert url == SOURCE.download
        self.calls += 1
        if isinstance(self.body, Exception):
            raise self.body
        return Download(self.body, UPDATED)


class Clock:
    def __init__(self):
        self.time = START

    def __call__(self):
        return self.time


@pytest.fixture
def web():
    return Web()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def trains(tmp_path, web, clock):
    return TrainTimes(SOURCE, tmp_path, "Check the operator.", web, clock)


def test_a_result_shows_its_trains_source_and_times(trains):
    result = trains.lookup("Alba", "brezo", "2030-01-07", "08:00")
    assert (result["kind"], result["status"], result["date"], result["total"]) == ("live_lookup", "found", "2030-01-07", 2)
    assert result["trains"][0] == {
        "train": "00101", "service": "RAPIDO", "from": "Alba-Puerta del Río", "to": "Brezo-Santa Ana",
        "departs": "08:15", "arrives": "10:30", "arrives_on": "2030-01-07", "minutes": 135}
    assert result["not_included"] == ["fares"]
    assert result["source"] == {
        "name": "Sample trains", "url": "https://example.test/data", "credit": "Source: Sample", "licence": "CC BY 4.0",
        "source_updated_at": "2030-01-06T00:08:00Z", "fetched_at": "2030-01-06T09:00:00Z",
        "looked_up_at": "2030-01-06T09:00:00Z"}


def test_no_direct_train_is_not_reported_as_no_trains(trains):
    result = trains.lookup("Alba", "Brezo", "2030-01-07", "23:00")
    assert (result["status"], result["reason"]) == ("not_found", "no_direct_train")
    assert "from 23:00" in result["message"] and "trains" not in result


def test_a_date_past_the_timetable_says_where_it_ends(trains):
    result = trains.lookup("Alba", "Brezo", "2031-01-07")
    assert (result["status"], result["reason"], result["timetable_ends"]) == ("not_found", "date_not_covered", "2030-01-31")


def test_an_ambiguous_or_unknown_station_is_asked_about(trains):
    result = trains.lookup("Alba", "santa", "2030-01-07")
    assert result["status"] == "found"  # only one name has the word
    trains.source = TimetableSource(**{**vars(SOURCE), "places": {}})
    result = trains.lookup("Alba", "Cala", "2030-01-07")
    assert (result["status"], result["place"], result["choices"]) == ("need_station", "origin", ["Alba-Norte", "Alba-Puerta del Río"])
    result = trains.lookup("Cala", "Atlantis", "2030-01-07")
    assert (result["status"], result["place"], result["choices"]) == ("need_station", "destination", [])


@pytest.mark.parametrize("args", [
    ("Alba", "Brezo", "tomorrow"), ("Alba", "Brezo", "2030-02-30"), ("Alba", "Brezo", "2030-1-7"),
    ("Alba", "Brezo", "2030-01-07", "9am"), ("Alba", "Brezo", "2030-01-07", "25:00"),
    ("", "Brezo", "2030-01-07"), ("Alba", "x" * 101, "2030-01-07"), ("Alba", "Alba Norte", "2030-01-07"),
])
def test_bad_requests_are_explained(trains, args):
    result = trains.lookup(*args)
    assert result["status"] == "invalid_request" and result["message"]


def test_nothing_is_downloaded_for_a_bad_request(trains, web):
    trains.lookup("Alba", "Brezo", "tomorrow")
    assert web.calls == 0


def test_the_timetable_is_kept_for_a_day_and_across_restarts(trains, web, clock, tmp_path):
    trains.lookup("Alba", "Brezo", "2030-01-07")
    clock.time += dt.timedelta(hours=23)
    assert trains.lookup("Alba", "Brezo", "2030-01-07")["source"]["fetched_at"] == "2030-01-06T09:00:00Z"
    restarted = TrainTimes(SOURCE, tmp_path, "", web, clock).lookup("Alba", "Brezo", "2030-01-07")
    assert (restarted["source"]["fetched_at"], restarted["source"]["source_updated_at"], web.calls) == (
        "2030-01-06T09:00:00Z", "2030-01-06T00:08:00Z", 1)
    clock.time += dt.timedelta(hours=1)
    assert trains.lookup("Alba", "Brezo", "2030-01-07")["source"]["fetched_at"] == "2030-01-07T09:00:00Z"
    assert web.calls == 2


@pytest.mark.parametrize("problem", [LookupFailed("HTTP 503"), b"<html>maintenance</html>", make_zip(stop_times=None)])
def test_a_failed_refresh_never_uses_the_old_copy(trains, web, clock, tmp_path, problem, capsys):
    trains.lookup("Alba", "Brezo", "2030-01-07")
    clock.time += dt.timedelta(hours=25)
    web.body = problem
    for lookup in (trains, TrainTimes(SOURCE, tmp_path, "Check the operator.", web, clock)):
        result = lookup.lookup("Alba", "Brezo", "2030-01-07")
        assert result["status"] == "lookup_failed" and "Check the operator." in result["message"]
        assert "trains" not in result and result["source"]["fetched_at"] is None
    assert "example.test" in capsys.readouterr().err  # the reason is logged, not sent


def test_after_a_failure_it_waits_before_trying_again(trains, web, clock):
    web.body = LookupFailed("HTTP 503")
    trains.lookup("Alba", "Brezo", "2030-01-07")
    web.body = make_zip()
    assert trains.lookup("Alba", "Brezo", "2030-01-07")["status"] == "lookup_failed"
    assert web.calls == 1
    clock.time += dt.timedelta(minutes=2)
    assert trains.lookup("Alba", "Brezo", "2030-01-07")["status"] == "found"


def test_a_damaged_copy_on_disk_is_downloaded_again(trains, web, clock, tmp_path):
    trains.lookup("Alba", "Brezo", "2030-01-07")
    (tmp_path / "timetable.zip").write_bytes(b"broken")
    assert TrainTimes(SOURCE, tmp_path, "", web, clock).lookup("Alba", "Brezo", "2030-01-07")["status"] == "found"
    assert web.calls == 2


def test_a_timetable_that_cannot_be_saved_is_still_used(web, clock, tmp_path, capsys):
    blocked = tmp_path / "cache"
    blocked.write_text("a file where the folder should be", encoding="utf-8")  # fails as root and on Windows too
    trains = TrainTimes(SOURCE, blocked, "", web, clock)
    assert trains.lookup("Alba", "Brezo", "2030-01-07")["status"] == "found"
    assert "warning: cannot keep the timetable" in capsys.readouterr().err
    assert trains.lookup("Alba", "Brezo", "2030-01-07")["status"] == "found"
    assert web.calls == 1


@pytest.fixture(scope="module")
def site():
    """A real web server on this computer, for the download code itself."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = {
                "/ok": (200, {"Last-Modified": "Sun, 06 Jan 2030 00:08:00 GMT", "Content-Length": "5"}, b"hello"),
                "/short": (200, {"Content-Length": "50"}, b"hello"),
                "/moved": (302, {"Location": "/ok"}, b""),
                "/away": (302, {"Location": "http://localhost:1/elsewhere"}, b""),
            }.get(self.path, (404, {}, b""))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_download(site):
    assert download(f"{site}/ok") == Download(b"hello", UPDATED)
    assert download(f"{site}/moved").body == b"hello"


@pytest.mark.parametrize("path, limits, message", [
    ("/missing", {}, "HTTP 404"),
    ("/away", {}, "another address"),
    ("/short", {}, "cut short"),
    ("/ok", {"max_bytes": 4}, "larger than 4"),
    ("/ok", {"seconds": -1}, "longer than"),
])
def test_download_refuses(site, path, limits, message):
    with pytest.raises(LookupFailed, match=message):
        download(f"{site}{path}", **limits)


def test_the_travel_source_is_valid():
    source = load_timetable_source("travel")
    assert "fares" in source.not_included and source.places["Madrid"]


@pytest.mark.parametrize("text", [
    "", "timetable: nope", "timetable: [", "other: 1",
    "timetable: {name: a, page: b, download: 'http://x.test', licence: c, credit: d}",
    "timetable: {name: a, page: b, download: 'https://x.test', licence: c, credit: d, colour: e}",
    "timetable: {name: a, page: b, download: 'https://x.test', licence: c, credit: d, places: {Alba: [60000]}}",
])
def test_bad_settings_are_refused(tmp_path, text):
    (tmp_path / "live.yaml").write_text(text)
    with pytest.raises(LiveConfigError):
        load_timetable_source(tmp_path)


def test_missing_settings_are_refused(tmp_path):
    with pytest.raises(LiveConfigError):
        load_timetable_source(tmp_path)
