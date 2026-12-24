"""A small HTTP API over the same answering code as the ask command: POST /ask with {"question": "..."}.

It has no login, so it only listens on this computer. The checks on the Host and Content-Type headers stop a web page
open in the user's browser from calling it. Refusals are normal results, so they return 200: read "status".
"""
from __future__ import annotations

import json
import os
import sys
import threading
import traceback
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from textwrap import shorten

from app.answer import ANSWERED, LIVE_DATA, NOT_COVERED, Answer
from app.providers import ConfigError, ProviderError
from app.rag import RetrievalError
from app.store import StoreError

HOST = "127.0.0.1"
MAX_BODY = 16_384  # bytes
MAX_QUESTION = 1_000  # characters


def answer_json(answer: Answer) -> dict:
    """What the API returns. An unsupported reply is reported as rejected, without its text."""
    message = {
        ANSWERED: answer.community_note,
        LIVE_DATA: answer.text,
        NOT_COVERED: "The sources do not answer this question.",
    }.get(answer.status, f"No supported answer: {answer.problem}.")
    return {
        "status": answer.status,
        "answer": answer.text if answer.status == ANSWERED else None,
        "message": message or None,
        "sources": [
            {
                "number": citation.number,
                "title": citation.chunk.title,
                "url": citation.chunk.url,
                "retrieved_on": citation.chunk.retrieved_on,
                "licence": citation.chunk.licence,
                "community": citation.community,
                "snippet": shorten(citation.chunk.text, width=200, placeholder=" ..."),
            }
            for citation in answer.citations
        ],
        "model": answer.model or None,
    }


class RequestError(Exception):
    def __init__(self, status: int, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status, self.headers = status, headers


class AskHandler(BaseHTTPRequestHandler):
    server: AskServer
    timeout = 10  # seconds to wait for a slow client; does not limit how long the model takes

    def do_GET(self) -> None:
        if self.path == "/ask":
            self._send(405, {"error": "use POST"}, {"Allow": "POST"})
        else:
            self._send(404, {"error": "not found: the only address is POST /ask"})

    def do_POST(self) -> None:
        try:
            question = self._question()
            self._admit()
        except RequestError as exc:
            self._send(exc.status, {"error": str(exc)}, exc.headers)
            return
        try:
            with self.server.one_at_a_time:
                answer = self.server.ask(question)
                body = self.server.reply(answer)
        except (ConfigError, ProviderError, RetrievalError, StoreError) as exc:
            self._log_failure(exc)
            self._send(503, {"error": "cannot answer now: the server's log has the reason"})
        except Exception as exc:  # noqa: BLE001 - the caller gets a clean error, the log gets the details
            self._log_failure(exc, unexpected=True)
            self._send(500, {"error": "unexpected error: the server's log has the reason"})
        else:
            self._send(200, body)

    def _admit(self) -> None:
        """Raise RequestError to turn a valid question away. The public page does; this one has no limits."""

    def _log_failure(self, exc: Exception, unexpected: bool = False) -> None:
        if unexpected:
            traceback.print_exc()
        else:
            print(f"error: {exc}", file=sys.stderr)

    def _check_host(self) -> None:
        if self.headers.get("Host", "").rsplit(":", 1)[0].lower() not in self.server.hosts:
            raise RequestError(403, "this server only answers requests addressed to it by name")

    def _question(self) -> str:
        self._check_host()
        if self.path != "/ask":
            raise RequestError(404, "not found: the only address is POST /ask")
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "send the question as application/json")
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit()):
            raise RequestError(411, "a Content-Length header is required")
        if len(length) > 9 or int(length) > MAX_BODY:
            raise RequestError(413, f"the request is larger than {MAX_BODY} bytes")
        try:
            data = json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            raise RequestError(400, "the request is not valid JSON") from None
        question = data.get("question") if isinstance(data, dict) else None
        if not isinstance(question, str) or not question.strip():
            raise RequestError(400, 'send {"question": "..."} with a question in it')
        if len(question) > self.server.max_question:
            raise RequestError(400, f"the question is longer than {self.server.max_question} characters")
        return question

    def _send(self, status: int, body: dict, headers: dict | None = None) -> None:
        self._send_bytes(status, json.dumps(body).encode("utf-8"), "application/json", headers)

    def _send_bytes(self, status: int, data: bytes, kind: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


class AskServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # on Windows this would let two servers share a port

    hosts: tuple[str, ...] = (HOST, "localhost")  # the names a request may be addressed to
    max_question = MAX_QUESTION

    def __init__(self, ask: Callable[[str], Answer], port: int, host: str = HOST, handler: type[AskHandler] = AskHandler):
        """ask is called from a different thread each time, but never twice at once. Port 0 picks a free port."""
        self.ask = ask
        self.one_at_a_time = threading.Lock()  # a local model answers one question at a time anyway
        super().__init__((host, port), handler)

    def reply(self, answer: Answer) -> dict:
        return {**answer_json(answer), "trace_id": answer.trace_id or None}
