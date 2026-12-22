import http.client
import json
import socket
import threading

import pytest

from app import cli
from app.answer import LIVE_DATA, Answer, check_reply
from app.api import MAX_BODY, MAX_QUESTION, AskServer
from app.providers import FakeGenerator, ProviderError
from app.rag import RetrievedChunk

JSON = {"Content-Type": "application/json"}


def chunk(rank, source_id):
    return RetrievedChunk(rank=rank, score=0.9, source_id=source_id, chunk_index=0, text="Three months. " * 40, start=0, end=9,
                          title=f"Page {rank}", url=f"https://example.test/{rank}", licence="OGL v3.0",
                          retrieved_on="2027-01-04", content_sha256="")


def reply(text):
    return check_reply(text, [chunk(1, "official"), chunk(2, "wiki")], "m", {"wiki"})


@pytest.fixture
def serve():
    """serve(ask) starts a server on a free port and returns its port number."""
    servers = []

    def start(ask):
        server = AskServer(ask, 0)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        servers.append(server)
        return server.server_port

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def call(port, body=None, method="POST", path="/ask", headers=JSON):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request(method, path, json.dumps(body) if isinstance(body, dict) else body, headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def test_an_answer_comes_with_its_sources_and_the_community_warning(serve):
    asked = []
    port = serve(lambda question: asked.append(question) or reply("Three months – [1][2]."))
    status, body = call(port, {"question": "Größe?"})
    assert (status, asked) == (200, ["Größe?"])
    assert (body["status"], body["answer"], body["model"]) == ("answered", "Three months – [1][2].", "m")
    assert body["message"].startswith("[2] is community-written.")
    assert [(s["number"], s["community"]) for s in body["sources"]] == [(1, False), (2, True)]
    first = body["sources"][0]
    assert (first["title"], first["url"], first["retrieved_on"], first["licence"]) == (
        "Page 1", "https://example.test/1", "2027-01-04", "OGL v3.0")
    assert len(first["snippet"]) <= 200


@pytest.mark.parametrize("answer, status, message", [
    (Answer(LIVE_DATA, "Check the operator.", ""), "live_data", "Check the operator."),
    (reply("NOT_COVERED"), "not_covered", "do not answer"),
    (reply("Four months."), "rejected", "cited no source"),
])
def test_refusals_and_rejected_replies_carry_no_answer(serve, answer, status, message):
    code, body = call(serve(lambda question: answer), {"question": "Q?"})
    assert (code, body["status"], body["answer"], body["sources"]) == (200, status, None, [])
    assert message in body["message"] and "Four months" not in json.dumps(body)


@pytest.mark.parametrize("request_, status", [
    ({"body": "not json"}, 400),
    ({"body": b"\xff"}, 400),
    ({"body": "[" * 10_000}, 400),
    ({"body": "[]"}, 400),
    ({"body": {}}, 400),
    ({"body": {"question": "  "}}, 400),
    ({"body": {"question": 5}}, 400),
    ({"body": {"question": "a" * (MAX_QUESTION + 1)}}, 400),
    ({"body": {"question": "Q?"}, "path": "/other"}, 404),
    ({"body": {"question": "Q?"}, "headers": {"Content-Type": "text/plain"}}, 415),
    ({"body": {"question": "Q?"}, "headers": {**JSON, "Host": "evil.example:8000"}}, 403),
    ({"headers": {**JSON, "Content-Length": str(MAX_BODY + 1)}}, 413),
    ({"headers": {**JSON, "Content-Length": "-1"}}, 411),
    ({"method": "GET"}, 405),
    ({"method": "GET", "path": "/"}, 404),
])
def test_bad_requests_never_reach_the_model(serve, request_, status):
    asked = []
    code, body = call(serve(asked.append), **request_)
    assert (code, asked, list(body)) == (status, [], ["error"])


@pytest.mark.parametrize("error, status", [(ProviderError("cannot reach http://secret"), 503), (ValueError("secret"), 500)])
def test_failures_are_logged_but_not_sent_and_the_server_carries_on(serve, capsys, error, status):
    def ask(question):
        if question == "fail":
            raise error
        return reply("Three months [1].")

    port = serve(ask)
    code, body = call(port, {"question": "fail"})
    assert code == status and "secret" not in json.dumps(body) and "secret" in capsys.readouterr().err
    code, body = call(port, {"question": "Q?"})
    assert (code, body["message"]) == (200, None)


def test_it_listens_on_this_computer_only():
    with AskServer(lambda question: None, 0) as server:
        assert server.server_address[0] == "127.0.0.1"


@pytest.fixture
def corpus(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "sources.yaml").write_text(
        "sources:\n  - {id: passport, title: Passport, url: 'https://example.test/p', licence: OGL}\n", encoding="utf-8")
    opener = lambda url: (b"Your passport must be valid for three months.", "text/plain")
    data = ["--data-root", str(tmp_path / "data")]
    assert cli.main(["fetch", str(folder), *data], opener=opener) == 0
    assert cli.main(["ingest", str(folder), *data, "--embedder", "hash"]) == 0
    return ["serve", str(folder), *data, "--embedder", "hash"]


def test_cli_serve_answers_from_the_index_on_every_request(corpus, monkeypatch, capsys):
    results = []

    def serve_forever(server):  # answer two requests, then behave as if Ctrl+C was pressed
        client = threading.Thread(target=lambda: results.extend(
            call(server.server_port, {"question": "How long must my passport be valid?"}) for _ in range(2)))
        client.start()
        for _ in range(2):
            server.handle_request()
        client.join()
        raise KeyboardInterrupt

    monkeypatch.setattr(AskServer, "serve_forever", serve_forever)
    assert cli.main([*corpus, "--port", "0"], generator=FakeGenerator(["Three months [1]."])) == 0
    assert "/ask" in capsys.readouterr().out
    assert [(code, body["answer"], body["sources"][0]["title"]) for code, body in results] == [
        (200, "Three months [1].", "Passport")] * 2


def test_cli_serve_reports_a_port_in_use(corpus, capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = str(taken.getsockname()[1])
        assert cli.main([*corpus, "--port", port], generator=FakeGenerator()) == 1
    assert f"cannot use port {port}" in capsys.readouterr().err
