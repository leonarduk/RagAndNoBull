import datetime as dt
import json

import pytest

from app.fetch import FetchError
from app.providers import ProviderError
from app.sources import load_sources
from showcase import release as releases
from showcase.__main__ import main
from showcase.upkeep import compare, watch
from showcase_sample import PAGES, download, make_models, opener, write_corpus

ANSWER = "Three suitcases [1]."
ALERT_AT = {"search": 2, "outcomes": 3}


@pytest.fixture
def run(tmp_path, capsys):
    """run(command, replies, pages) -> (exit code, what health.json says). A release with a baseline is ready."""
    corpus = write_corpus(tmp_path)
    page = corpus / "showcase.yaml"
    page.write_text(page.read_text(encoding="utf-8") + "alert_when_worse_by: {search: 1, outcomes: 2}\n", encoding="utf-8")
    download(corpus, tmp_path / "data" / "demo" / "raw")
    config, root = tmp_path / "config.yaml", tmp_path / "showcase"
    config.write_text("{}", encoding="utf-8")
    shared = [str(corpus), "--config", str(config), "--root", str(root)]

    def go(command, replies=(ANSWER,), pages=PAGES, fetch=None, *extra):
        code = main([command, *shared, *extra], make_models(replies), fetch or opener(pages))
        health = root / "demo" / "health.json"
        return code, json.loads(health.read_text(encoding="utf-8")) if health.exists() else None

    assert go("build", (ANSWER,), PAGES, None, "--downloads", str(tmp_path / "data"))[0] == 0
    assert go("baseline")[0] == 1 and "no full scores" in capsys.readouterr().err
    assert go("score")[0] == 0 and go("baseline")[0] == 0
    go.root, go.corpus = root / "demo", corpus
    return go


def in_use(run):
    return releases.current(run.root, "demo").name


def test_no_change_raises_no_alert(run, capsys):
    code, health = run("check")
    assert code == 0 and health["ok"] and health["problems"] == [] and "no drop" in capsys.readouterr().out


def test_a_quality_drop_made_on_purpose_raises_the_alert(run, capsys):
    code, health = run("check", ["NOT_COVERED"])  # a model that refuses everything
    assert code == 2 and not health["ok"]
    assert "right outcome, answer or refuse: 1 of 3, from 3. Worse: Q1, Q4. Better: none" in capsys.readouterr().err
    assert releases.current(run.root, "demo").read("scores.json")["outcomes"]["count"] == 1  # the page shows the latest


def test_a_check_that_cannot_finish_is_an_alert_too(run, capsys):
    def broken(messages):
        raise ProviderError("the model's server is down")

    code, health = run("check", broken)
    assert code == 2 and "did not finish: the model's server is down" in health["problems"][0]

    def crash(messages):
        raise RuntimeError("a bug")

    assert run("check", crash)[0] == 2 and "RuntimeError" in capsys.readouterr().err


def test_a_refresh_uses_the_new_pages_and_says_which_text_changed(run):
    before = in_use(run)
    pages = {"luggage": b"\n\n".join(reversed(PAGES["luggage"].split(b"\n\n"))), "wiki": b"Trains in the south are now on time."}
    code, health = run("refresh", (ANSWER,), pages)
    assert code == 0 and in_use(run) != before and any(note.endswith("answers that use it: wiki (2 lines)") for note in health["notes"])


def test_a_source_that_was_taken_out_is_named_too(run):
    sources = run.corpus / "sources.yaml"
    sources.write_text("\n".join(line for line in sources.read_text(encoding="utf-8").splitlines() if "id: wiki" not in line), encoding="utf-8")
    code, health = run("refresh")
    assert code == 0 and "wiki (removed)" in health["notes"][0]


def test_only_a_web_address_can_be_watched():
    assert "not a web address" in watch("file:///etc/passwd", 8)[0]


def test_a_refresh_that_tests_only_search_reports_but_does_not_switch(run):
    before = in_use(run)
    code, health = run("refresh", ("never asked",), {**PAGES, "wiki": b"New text."}, None, "--search-only")
    assert code == 0 and in_use(run) == before and len(list((run.root / "releases").iterdir())) == 1
    assert "not put on the site" in health["notes"][-1] and "wiki" in health["notes"][0]


@pytest.mark.parametrize("command, extra", [("refresh", ()), ("build", ("--fetch",))])
def test_a_page_that_may_not_be_shown_is_never_downloaded(run, command, extra):
    asked = []
    assert run(command, (ANSWER,), PAGES, lambda url: (asked.append(url), opener()(url))[1], *extra)[0] == 0
    assert sorted(asked) == ["https://example.test/luggage", "https://example.test/wiki"]


@pytest.mark.parametrize("replies, pages, fetch, reason", [
    ((ANSWER,), {**PAGES, "luggage": b"Each passenger may carry two suitcases. A bicycle travels free of charge."}, None, "no longer on their pages: Q1"),
    (("NOT_COVERED",), PAGES, None, "Worse: Q1, Q4"),
    ((ANSWER,), {**PAGES, "wiki": b""}, None, "empty body"),
    ((ANSWER,), PAGES, FetchError("the site is down"), "the site is down")])
def test_a_refresh_that_makes_things_worse_leaves_the_page_as_it_was(run, replies, pages, fetch, reason):
    def fail(url):
        raise fetch

    before = in_use(run)
    code, health = run("refresh", replies, pages, fail if fetch else None)
    assert code == 2 and any(reason in problem for problem in health["problems"])
    assert in_use(run) == before and [path.name for path in (run.root / "releases").iterdir()] == [before]


@pytest.mark.parametrize("page, days, expected", [
    ({"open": True, "check": {"on": "2027-01-04T06:00:00+00:00", "ok": True}}, 5, []),
    ({"open": True, "check": {"on": "2027-01-04T06:00:00+00:00", "ok": False}}, 5, ["found a problem"]),
    ({"open": True, "check": {"on": "2027-01-04T06:00:00+00:00", "ok": True}}, 20, ["16 days ago"]),
    ({"open": False, "check": {"on": "2027-01-04T06:00:00+00:00", "ok": True}}, 5, ["spending cap"]),
    ({"open": True, "check": None}, 5, ["never been checked"]),
    ({"check": {"on": "2027-01-04T06:00:00+00:00", "ok": True}}, 5, ["did not say"]),
    ({"error": "the demo is not ready"}, 5, ["did not say"]),
    (None, 5, ["did not say"])])
def test_watching_from_outside_notices_bad_old_and_missing_checks(page, days, expected):
    def get(url):
        assert url == "https://demo.test/about"
        if page is None:
            raise FetchError("down")
        return json.dumps(page).encode(), "application/json"

    found = watch("https://demo.test/", 8, get, dt.datetime(2027, 1, days, 7, tzinfo=dt.timezone.utc))
    assert len(found) == len(expected) and all(text in problem for text, problem in zip(expected, found))


def scores(search, outcomes=None, **other):
    part = lambda passed: {"passed": {str(number): bool(int(mark)) for number, mark in enumerate(passed, start=1)}}
    return {"k": 10, "embedding_model": "e", "generation_model": "g", "search": part(search),
            **({"outcomes": part(outcomes)} if outcomes else {}), **other}


@pytest.mark.parametrize("after, problems, notes", [
    (scores("1111", "11111"), 0, 0),
    (scores("1110", "11100"), 0, 2),  # too small to raise an alert, but said
    (scores("1100", "11111"), 1, 0),
    (scores("1111", "11000"), 1, 0),
    (scores("1100"), 1, 0),  # search only: the outcomes were not run, so they are not compared
    (scores("111", "11111"), 1, 0),  # a question is missing
    (scores("1111", "11111", generation_model="other"), 1, 0),
    (scores("1111", "11111", embedding_model="other"), 2, 0)])
def test_what_counts_as_a_drop(after, problems, notes):
    found = compare(scores("1111", "11111"), after, ALERT_AT)
    assert tuple(map(len, found)) == (problems, notes)


def test_gains_are_set_against_losses():
    problems, notes = compare(scores("110011"), scores("001111"), ALERT_AT)
    assert problems == [] and "Worse: Q1, Q2. Better: Q3, Q4" in notes[0]


def test_the_committed_baseline_fits_the_public_corpus():
    from pathlib import Path

    from app.golden import load_golden
    travel = Path("travel")
    baseline = json.loads((travel / "showcase-baseline.json").read_text(encoding="utf-8"))
    ids = {entry.id for entry in releases.public_sources(travel)}
    kept, lost = releases.public_golden(load_golden(travel), ids)
    assert set(baseline["outcomes"]["passed"]) == {row["id"] for row in kept} and baseline["questions_lost"] == lost
    assert len(ids) < len(load_sources(travel / "sources.yaml"))
