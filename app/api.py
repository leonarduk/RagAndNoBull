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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from textwrap import shorten
from typing import Callable

from app.answer import ANSWERED, LIVE_DATA, NOT_COVERED, Answer
from app.providers import ConfigError, ProviderError
from app.rag import RetrievalError
from app.store import StoreModelMismatch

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


class _RequestError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class _Handler(BaseHTTPRequestHandler):
    server: "AskServer"
    timeout = 10  # seconds to wait for a slow client; does not limit how long the model takes

    def do_GET(self) -> None:
        if self.path == "/ask":
            self._send(405, {"error": "use POST"}, {"Allow": "POST"})
        else:
            self._send(404, {"error": "not found: the only address is POST /ask"})

    def do_POST(self) -> None:
        try:
            question = self._question()
        except _RequestError as exc:
            self._send(exc.status, {"error": str(exc)})
            return
        try:
            with self.server.one_at_a_time:
                answer = self.server.ask(question)
                body = {**answer_json(answer), "trace_id": answer.trace_id or None}
        except (ConfigError, ProviderError, RetrievalError, StoreModelMismatch) as exc:
            print(f"error: {exc}", file=sys.stderr)
            self._send(503, {"error": "cannot answer now: the server's log has the reason"})
        except Exception:
            traceback.print_exc()
            self._send(500, {"error": "unexpected error: the server's log has the reason"})
        else:
            self._send(200, body)

    def _question(self) -> str:
        if self.headers.get("Host", "").rsplit(":", 1)[0].lower() not in (HOST, "localhost"):
            raise _RequestError(403, "this server only answers requests addressed to this computer")
        if self.path != "/ask":
            raise _RequestError(404, "not found: the only address is POST /ask")
        if self.headers.get_content_type() != "application/json":
            raise _RequestError(415, "send the question as application/json")
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit()):
            raise _RequestError(411, "a Content-Length header is required")
        if len(length) > 9 or int(length) > MAX_BODY:
            raise _RequestError(413, f"the request is larger than {MAX_BODY} bytes")
        try:
            data = json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            raise _RequestError(400, "the request is not valid JSON") from None
        question = data.get("question") if isinstance(data, dict) else None
        if not isinstance(question, str) or not question.strip():
            raise _RequestError(400, 'send {"question": "..."} with a question in it')
        if len(question) > MAX_QUESTION:
            raise _RequestError(400, f"the question is longer than {MAX_QUESTION} characters")
        return question

    def _send(self, status: int, body: dict, headers: dict | None = None) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


class AskServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # on Windows this would let two servers share a port

    def __init__(self, ask: Callable[[str], Answer], port: int):
        """ask is called from a different thread each time, but never twice at once. Port 0 picks a free port."""
        self.ask = ask
        self.one_at_a_time = threading.Lock()  # a local model answers one question at a time anyway
        super().__init__((HOST, port), _Handler)
