import datetime as dt
import http.client
import json
import re
import threading
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.providers import Config, ConfigError, ProviderError
from showcase import server as module
from showcase.__main__ import _serve
from showcase.evidence import track_record
from showcase.server import CLOSED, PageServer, Visitors
from showcase.service import Service
from showcase.spending import CapReached, Ledger
from showcase_sample import SECRET, build_release, make_service

JSON = {"Content-Type": "application/json"}


@pytest.fixture
def start(tmp_path):
    servers = []

    def run(**settings):
        service = make_service(tmp_path, **settings)
        server = PageServer(service, 0)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        servers.append(server)
        return server

    yield run
    for server in servers:
        server.shutdown()
        server.server_close()


def call(server, question=None, path="/ask", headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        if question is None:
            connection.request("GET", path, headers=headers or {})
        else:
            connection.request("POST", path, json.dumps({"question": question}), {**JSON, **(headers or {})})
        response = connection.getresponse()
        body = response.read().decode("utf-8")
        return response.status, json.loads(body) if "json" in response.headers["Content-Type"] else body, response.headers
    finally:
        connection.close()


def test_an_answer_has_its_sources_their_dates_and_their_credit(start):
    status, body, _ = call(start(), "How many suitcases may each passenger carry?")
    [source] = body["sources"]
    assert status == 200 and body["answer"] == "Three suitcases [1]."
    assert (source["retrieved_on"], source["credit"], source["licence_url"]) == ("2027-01-04", "Contains open text.", "https://example.test/open")
    assert body["notes"] == []


def test_an_answer_from_the_wiki_says_how_it_may_be_reused(start):
    _, body, _ = call(start(replies=["Often late [2]."]), "Are trains in the south often late?")
    assert body["notes"] == ["Reuse under Share."] and body["sources"][0]["history_url"] == "https://example.test/wiki?history"


def test_an_answer_shows_every_step_and_passage_and_which_were_used(start):
    _, body, _ = call(start(), "How many suitcases may each passenger carry?")
    evidence = body["evidence"]
    assert evidence["reason"] == "The model answered from 2 chunks and cited 1."
    assert [step["name"] for step in evidence["steps"]] == ["live_data", "embed", "search", "hosted_model", "generate", "citations"]
    assert all(step["did"] for step in evidence["steps"])
    assert [(p["title"], p["cited"], p["credit"]) for p in evidence["passages"]] == [
        ("Luggage rules", True, "Contains open text."), ("Wiki guide", False, "From the wiki.")]
    assert "three suitcases" in evidence["passages"][0]["text"] and evidence["passages"][0]["score"] > evidence["passages"][1]["score"]
    assert "not been tested" in body["track_record"]


@pytest.mark.parametrize("question, replies, status, reason, steps, passages", [
    ("Any seats left?", ["x"], "live_data", "it contains 'seats left', which always needs live information", 1, 0),
    ("What about giraffes?", ["NOT_COVERED"], "not_covered", "Refused by the model", 6, 2),
    ("How many suitcases?", ["Three."], "rejected", "It cited nothing.", 6, 2),
    ("How many suitcases?", ["Three [9]."], "rejected", "It cited a source it was not given.", 6, 2)])
def test_every_refusal_can_be_followed_back_to_its_cause(start, question, replies, status, reason, steps, passages):
    _, body, _ = call(start(replies=replies), question)
    evidence = body["evidence"]
    assert body["status"] == status and reason in evidence["reason"]
    assert (len(evidence["steps"]), len(evidence["passages"])) == (steps, passages)
    assert "Three." not in json.dumps(evidence["reason"])  # a rejected reply is never shown


def test_a_refusal_by_the_cutoff_shows_the_score_that_was_needed(start):
    server = start()
    server.service.models = replace(server.service.models, min_score=0.99)
    evidence = call(server, "What about giraffes?")[1]["evidence"]
    assert "at least 0.99 was needed" in evidence["reason"] and evidence["cutoff"] == 0.99 and evidence["steps"][-1]["name"] == "relevance"


@pytest.mark.parametrize("cutoff", [None, 0.5])
def test_a_search_that_finds_nothing_says_so_and_does_not_blame_the_cutoff(start, monkeypatch, cutoff):
    server = start()
    server.service.models = replace(server.service.models, min_score=cutoff)
    monkeypatch.setattr("app.store.SQLiteStore.search", lambda self, query, k=5, filters=None: [])
    _, body, _ = call(server, "How many suitcases?")
    evidence = body["evidence"]
    assert body["status"] == "not_covered" and evidence["reason"] == "Refused before asking the model: the search found nothing."
    assert [step["name"] for step in evidence["steps"]] == ["live_data", "embed", "search"] and evidence["passages"] == []


def test_the_privacy_note_covers_what_the_safety_checks_record(start):
    server = start()
    _, body, _ = call(server, "Any seats left tomorrow?")
    [saved], _ = server.service.traces.recent(1)
    assert "seats left" in json.dumps(server.service.traces.read(saved["trace_id"])["guardrails"])
    assert "the word on our list that matched" in server.service.about()["privacy"]


def test_when_the_trace_cannot_be_read_the_answer_still_comes(start, monkeypatch, capfd):
    server = start()
    read = server.service.traces.read
    monkeypatch.setattr(server.service.traces, "read", lambda trace_id: None)
    status, body, _ = call(server, "How many suitcases?")
    assert status == 200 and body["answer"] and body["evidence"] is None
    monkeypatch.setattr(server.service.traces, "read", lambda trace_id: {"chunks": [{"source_id": "gone", "start": 0, "end": 1, "content_sha256": ""}]})
    assert call(server, "How many suitcases?")[1]["evidence"] is None and "KeyError" in capfd.readouterr().err
    monkeypatch.setattr(server.service.traces, "read", lambda trace_id: {**read(trace_id), "ms": None})  # damaged
    status, body, _ = call(server, "How many suitcases?")
    assert status == 200 and body["answer"] and body["evidence"] is None and "TypeError" in capfd.readouterr().err
    monkeypatch.setattr(server.service.traces, "read", lambda trace_id: {**read(trace_id), "steps": ["damaged"]})
    status, body, _ = call(server, "How many suitcases?")
    assert status == 200 and body["answer"] and body["evidence"] is None
    server.service.traces.path = tmp = server.service.root / "current.json"  # not a database
    monkeypatch.undo()
    assert call(server, "How many suitcases?")[1]["evidence"] is None and tmp.exists()


def test_the_page_does_not_start_without_traces(tmp_path):
    service = make_service(tmp_path)
    with pytest.raises(ConfigError, match="tracing"):
        Service(tmp_path / "demo", service.root, Config({}, {}, tracing=False), service.models, service.ledger)


def test_the_track_record_fits_the_outcome():
    part = lambda count, total: {"count": count, "total": total}
    scores = {"refused_when_it_should": part(7, 9), "refused_when_it_should_not": part(1, 25), "outcomes": part(31, 34), "rejected": 0}
    assert "not been tested" in track_record("answered", None)
    assert "not been tested" in track_record("answered", {"outcomes": part(31, 34)})
    assert "2 of 9" in track_record("answered", scores) and "0 of 34" in track_record("rejected", scores)
    assert "1 of 25" in track_record("live_data", scores) and "1 of 25" in track_record("not_covered", scores)


def test_the_page_says_what_it_is_and_lists_only_what_it_may_show(start):
    server = start()
    status, about, _ = call(server, path="/about")
    assert status == 200 and about["advice"] == "A demo, not official advice." and about["open"] and about["scores"] is None
    assert [(s["title"], s["retrieved_on"]) for s in about["sources"]] == [("Luggage rules", "2027-01-04"), ("Wiki guide", "2027-01-04")]
    assert "on this server" in about["privacy"] and "Don't include names" in about["privacy"] and "30 days" in about["privacy"]
    for path in ("/", "/page.js", "/page.css"):
        status, body, headers = call(server, path=path)
        assert status == 200 and "script-src 'self'" in headers["Content-Security-Policy"] and headers["Server"] == "ragandnobull"
    assert call(server, path="/health")[0] == 200 and call(server, path="/../pyproject.toml")[0] == 404
    assert call(server, path="/", headers={"Host": "evil.test"})[0] == 403


def test_the_page_never_writes_html_from_a_reply():
    script = Path(module.__file__).with_name("static").joinpath("page.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\b", script)
    page = Path(module.__file__).with_name("static").joinpath("index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert set(re.findall(r'\$\("([^"]+)"\)', script)) <= ids


def test_long_questions_and_too_many_questions_are_turned_away(start):
    server = start(showcase={"limits": {"question_characters": 20, "questions_per_hour": 2}})
    assert call(server, "a" * 21)[0] == 400  # does not use up a question
    assert [call(server, "Suitcases?")[0] for _ in range(2)] == [200, 200]
    status, body, headers = call(server, "Suitcases?")
    assert status == 429 and "try again in 60 minutes" in body["error"] and int(headers["Retry-After"]) > 3500
    assert len(server.service.models.generator.calls) == 2


def test_visitors_are_told_apart_by_the_hosting_companys_header_only_when_it_is_set(start):
    server = start(showcase={"limits": {"questions_per_hour": 1}, "visitor_header": "X-Forwarded-For"})
    ask = lambda address: call(server, "Suitcases?", headers={"X-Forwarded-For": address})[0]
    assert [ask("1.1.1.1"), ask("2.2.2.2"), ask("made up, 1.1.1.1")] == [200, 200, 429]


def test_a_header_that_is_not_set_up_is_ignored(start):
    server = start(showcase={"limits": {"questions_per_hour": 1}})
    assert [call(server, "Suitcases?", headers={"X-Forwarded-For": str(n)})[0] for n in range(2)] == [200, 429]


def test_visitor_limits_slide_forget_and_hold_no_address():
    now = [0.0]
    visitors = Visitors(2, 3, lambda: now[0])
    assert [visitors.wait("2001:db8::1"), visitors.wait("2001:db8::2")] == [0, 0]
    assert visitors.wait("2001:db8::3") == 3601 and visitors.wait("2001:db8:0:1::1") == 0
    now[0] = 3600
    assert visitors.wait("2001:db8::1") == 0 and visitors.wait("2001:db8::1") == 86_400 - 3600 + 1
    assert "2001" not in repr(visitors.__dict__)
    now[0] = 200_000
    visitors._forget(now[0])
    assert not visitors._asked


def test_when_no_more_visitors_can_be_remembered_a_new_one_waits(monkeypatch):
    monkeypatch.setattr(module, "MAX_VISITORS", 1)
    visitors = Visitors(2, 3, lambda: 0.0)
    assert [visitors.wait("192.0.2.1"), visitors.wait("192.0.2.2"), visitors.wait("192.0.2.1")] == [0, 3600, 0]


def test_other_computers_are_let_in_only_when_the_pages_name_is_set(tmp_path):
    with pytest.raises(ConfigError, match="hosts"):
        _serve(make_service(tmp_path), SimpleNamespace(bind="0.0.0.0", port=0))


def test_a_new_release_is_used_without_a_restart(start, tmp_path):
    server = start()
    assert len(call(server, path="/about")[1]["sources"]) == 2 and call(server, "How many suitcases?")[1]["status"] == "answered"
    sources = tmp_path / "demo" / "sources.yaml"
    kept = [line for line in sources.read_text(encoding="utf-8").splitlines() if "id: wiki" not in line]
    sources.write_text("\n".join(kept), encoding="utf-8")
    build_release(tmp_path / "demo", tmp_path)
    assert len(call(server, path="/about")[1]["sources"]) == 1 and call(server, "How many suitcases?")[1]["status"] == "answered"


def test_when_too_many_wait_the_next_is_turned_away(start):
    server = start(showcase={"limits": {"waiting": 0}})
    asked, go = threading.Event(), threading.Event()
    server.ask = lambda question, ask=server.ask: (asked.set(), go.wait(10), ask(question))[2]
    results = []
    first = threading.Thread(target=lambda: results.append(call(server, "Suitcases?")[0]))
    first.start()
    asked.wait(10)
    assert call(server, "Suitcases?")[0] == 503 and call(server, path="/")[0] == 200
    go.set()
    first.join()
    assert results == [200] and call(server, "Suitcases?")[0] == 200  # the place was given back


def test_at_the_spending_cap_it_closes_without_asking_the_model(start, tmp_path):
    ledger = Ledger(tmp_path / "money.sqlite", Decimal("0.001"), lambda: dt.datetime(2027, 1, 5, tzinfo=dt.timezone.utc))
    server = start(ledger=ledger)
    assert call(server, "Suitcases?")[0] == 200
    with pytest.raises(CapReached):
        ledger.reserve("m", 2000)
    status, body, _ = call(server, "Suitcases?")
    assert (status, body["error"]) == (503, CLOSED) and not call(server, path="/about")[1]["open"]
    assert len(server.service.models.generator.calls) == 1 and call(server, path="/")[0] == 200


def test_the_question_that_reaches_the_cap_is_told_so(start):
    server = start()

    def ask(question):
        raise CapReached("the cap is reached")

    server.ask = ask
    assert call(server, "Suitcases?")[1]["error"] == CLOSED


@pytest.mark.parametrize("error", [ProviderError("https://a.test returned HTTP 500: my passport is 12345"), ValueError("my passport is 12345")])
def test_logs_and_files_hold_no_question_and_no_address(start, capfd, tmp_path, error):
    server = start(showcase={"visitor_header": "X-Real-IP"})
    call(server, "My passport is 12345, how many suitcases?", headers={"X-Real-IP": "203.0.113.9"})

    def ask(question):
        raise error

    server.ask = ask
    status, body, _ = call(server, "My passport is 12345", headers={"X-Real-IP": "203.0.113.9"})
    logged = capfd.readouterr()
    assert status in (500, 503) and type(error).__name__ in logged.err
    saved = b"".join(path.read_bytes() for path in (tmp_path / "showcase").rglob("*") if path.is_file())
    for text in (logged.err, logged.out, json.dumps(body), saved.decode("latin-1")):
        assert "12345" not in text and "203.0.113" not in text and "127.0.0.1" not in text and SECRET not in text


def test_a_licence_without_a_credit_stops_the_server(tmp_path):
    service = make_service(tmp_path)
    page = tmp_path / "demo" / "showcase.yaml"
    page.write_text(re.sub(r"  Share: .*\n", "", page.read_text(encoding="utf-8")), encoding="utf-8")
    from app.providers import Config
    from showcase.service import Service
    with pytest.raises(ConfigError, match="no credit for: Share"):
        Service(tmp_path / "demo", service.root, Config({}, {}), service.models, service.ledger)
