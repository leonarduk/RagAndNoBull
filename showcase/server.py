"""The public page and its API, with the limits that a server anyone can reach needs.

It adds to app/api.py: GET / (the page), GET /about (what the page shows before a question) and GET /health, a limit on
questions for each visitor and on how many can wait, and a closed sign when the spending cap is reached. Nothing it
logs holds a question or a visitor's address.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from app.api import HOST, AskHandler, AskServer, RequestError
from showcase.service import Service
from showcase.spending import CapReached

CLOSED = "The demo has used its budget for this month, so it is closed until next month. The sources below are still open to read."
HOUR, DAY = 3600, 86_400
MAX_VISITORS = 50_000  # remembered at once
MAX_CONNECTIONS = 64

_STATIC = Path(__file__).with_name("static")
_FILES = {"/": ("index.html", "text/html"), "/page.js": ("page.js", "text/javascript"), "/page.css": ("page.css", "text/css")}
_SECURITY = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src data:; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}


class Visitors:
    """How many questions each visitor asked lately. Only in memory, under a scrambled address that a restart changes."""

    def __init__(self, per_hour: int, per_day: int, now: Callable[[], float] = time.monotonic):
        self._limits, self._now = ((HOUR, per_hour), (DAY, per_day)), now
        self._key, self._asked, self._lock = os.urandom(32), {}, threading.Lock()

    def wait(self, address: str) -> int:
        """0, and the question is counted, or how many seconds until this visitor may ask again."""
        visitor, now = self._scramble(address), self._now()
        with self._lock:
            if visitor not in self._asked and len(self._asked) >= MAX_VISITORS:
                self._forget(now)
                if len(self._asked) >= MAX_VISITORS:
                    return HOUR
            times = self._asked.setdefault(visitor, deque())
            while times and times[0] <= now - DAY:
                times.popleft()
            for seconds, most in self._limits:
                if len(times) >= most and times[-most] > now - seconds:
                    return int(times[-most] + seconds - now) + 1
            times.append(now)
            return 0

    def _forget(self, now: float) -> None:
        self._asked = {visitor: times for visitor, times in self._asked.items() if times and times[-1] > now - DAY}

    def _scramble(self, address: str) -> bytes:
        try:
            ip = ipaddress.ip_address(address)
            if ip.version == 6 and not ip.ipv4_mapped:  # one home or phone usually has a whole /64 to itself
                address = str(ipaddress.ip_network((ip, 64), strict=False))
        except ValueError:
            pass
        return hashlib.blake2b(address.encode("utf-8", "replace"), key=self._key, digest_size=16).digest()


class PageHandler(AskHandler):
    server: PageServer
    _has_place = _closed = False

    def do_GET(self) -> None:
        path = self.path.partition("?")[0]
        if path == "/health":  # hosting companies ask by address, not by name
            self._send(200, {"ok": True})
            return
        try:
            self._check_host()
        except RequestError as exc:
            self._send(exc.status, {"error": str(exc)})
            return
        if path in _FILES:
            name, kind = _FILES[path]
            self._send_bytes(200, (_STATIC / name).read_bytes(), kind)
        elif path == "/about":
            try:
                self._send(200, self.server.service.about())
            except Exception as exc:  # noqa: BLE001 - the visitor gets a clean error, the log gets the details
                self._log_failure(exc)
                self._send(503, {"error": "the demo is not ready"})
        else:
            super().do_GET()

    def do_POST(self) -> None:
        try:
            super().do_POST()
        finally:
            if self._has_place:
                self.server.places.release()

    def _admit(self) -> None:
        try:
            is_open = self.server.service.is_open()
        except Exception as exc:  # noqa: BLE001 - as above
            self._log_failure(exc)
            raise RequestError(503, "the demo cannot answer now") from None
        if not is_open:
            raise RequestError(503, CLOSED)
        seconds = self.server.visitors.wait(self._visitor())
        if seconds:
            minutes = -(-seconds // 60)
            wait = f"{minutes} minute{'' if minutes == 1 else 's'}" if minutes < 120 else f"{-(-minutes // 60)} hours"
            raise RequestError(429, f"you have asked as many questions as this demo allows for now: try again in {wait}",
                               {"Retry-After": str(seconds)})
        self._has_place = self.server.places.acquire(blocking=False)
        if not self._has_place:
            raise RequestError(503, "the demo is busy: try again in a minute", {"Retry-After": "60"})

    def _visitor(self) -> str:
        """The hosting company's header, when one is set. Of several addresses the last is the one it added itself."""
        name = self.server.service.serving.visitor_header
        passed_on = (self.headers.get(name) or "").rpartition(",")[2].strip() if name else ""
        return passed_on or self.client_address[0]

    def _log_failure(self, exc: Exception, unexpected: bool = False) -> None:
        """Only the kind of failure: a message can repeat the question, and so can what a model's server sends back."""
        code = re.search(r"returned HTTP (\d{3})", str(exc))
        print(f"error: {type(exc).__name__}{f', HTTP {code[1]}' if code else ''}", file=sys.stderr, flush=True)
        self._closed = isinstance(exc, CapReached)

    def _send(self, status: int, body: dict, headers: dict | None = None) -> None:
        if self._closed and status == 503:
            body = {"error": CLOSED}
        self._closed = False  # the connection may ask again
        super()._send(status, body, headers)

    def version_string(self) -> str:
        return "ragandnobull"  # the base class names its Python version

    def address_string(self) -> str:
        return "visitor"  # the base class puts this in its log

    def end_headers(self) -> None:
        for name, value in _SECURITY.items():
            self.send_header(name, value)
        super().end_headers()


class PageServer(AskServer):
    daemon_threads = True

    def __init__(self, service: Service, port: int, host: str = HOST):
        limits = service.serving.limits
        self.service, self.max_question = service, limits.question_characters
        self.hosts = (*AskServer.hosts, *service.serving.hosts)
        self.visitors = Visitors(limits.questions_per_hour, limits.questions_per_day)
        self.places = threading.BoundedSemaphore(limits.at_once + limits.waiting)
        self._connections = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(service.ask, port, host, PageHandler)
        self.one_at_a_time = threading.BoundedSemaphore(limits.at_once)

    def reply(self, answer) -> dict:
        return self.service.reply(answer)

    def process_request(self, request, client_address) -> None:
        if self._connections.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connections.release()

    def handle_error(self, request, client_address) -> None:
        """Mostly visitors who left early. The base class would print their address."""
        print(f"error: {type(sys.exception()).__name__} while replying", file=sys.stderr, flush=True)
