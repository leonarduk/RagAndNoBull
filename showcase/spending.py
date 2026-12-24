"""The spending cap: every call that costs money is paid for in advance, or not made.

Before a call, the most it could cost is set aside. If that would pass the month's cap, the call is not made and the
service stays closed until the month ends or somebody raises the cap. Afterwards the amount is corrected to the real
cost. A call that fails, or does not say what it used, keeps the full amount, because it may have been charged.

The most a call can cost is known because a token is at least one byte of text, and because the reply's length is
limited in the request. Amounts are whole millionths of the currency, rounded up.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
from contextlib import closing, contextmanager
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Callable, Iterator, Mapping

from app.providers import ConfigError, ProviderError, Transport
from showcase.settings import Price, Spending

EXTRA_TOKENS = 200  # what a server may add around the messages

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, month TEXT NOT NULL, at TEXT NOT NULL, model TEXT NOT NULL,
                                  cost INTEGER NOT NULL, settled INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS calls_by_month ON calls (month);
CREATE TABLE IF NOT EXISTS closed (month TEXT PRIMARY KEY, cap INTEGER NOT NULL);
"""


class CapReached(ProviderError):
    """The month's money is used up, so the call was not made."""


class Ledger:
    """What was spent, in a file, so that a restart does not forget it. If the file cannot be used, nothing is spent."""

    def __init__(self, path: Path, cap: Decimal | None, now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
                 free: bool = False):
        """free means that no model in use costs money, so there is nothing to run out of."""
        self.path, self._now, self._free = Path(path), now, free
        self.cap = None if cap is None else int(cap * 1_000_000)
        self._ready = threading.Lock()

    def reserve(self, model: str, cost: int) -> int:
        """Set the money aside, and return the call's number. Checking and saving is one step, so two calls cannot share the last of it."""
        now = self._now()
        month = f"{now:%Y-%m}"
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._closed(db, month) or self._spent(db, month) + cost > (self.cap or 0):
                db.execute("INSERT OR REPLACE INTO closed VALUES (?, ?)", (month, self.cap or 0))
                db.execute("COMMIT")
                raise CapReached(f"the spending cap for {month} is reached, so {model} was not asked")
            number = db.execute("INSERT INTO calls (month, at, model, cost) VALUES (?, ?, ?, ?)",
                                (month, now.isoformat(timespec="seconds"), model, cost)).lastrowid
            db.execute("COMMIT")
            return number

    def settle(self, number: int, cost: int) -> None:
        with self._open() as db:
            db.execute("UPDATE calls SET cost = ?, settled = 1 WHERE id = ?", (cost, number))

    def spent(self) -> int:
        with self._open() as db:
            return self._spent(db, f"{self._now():%Y-%m}")

    def is_open(self) -> bool:
        if self._free:
            return True
        with self._open() as db:
            month = f"{self._now():%Y-%m}"
            return not self._closed(db, month) and self._spent(db, month) < (self.cap or 0)

    def _closed(self, db: sqlite3.Connection, month: str) -> bool:
        """Closing lasts until the cap is raised above what it was. Otherwise short questions would still slip in."""
        row = db.execute("SELECT cap FROM closed WHERE month = ?", (month,)).fetchone()
        return row is not None and (self.cap or 0) <= row[0]

    @staticmethod
    def _spent(db: sqlite3.Connection, month: str) -> int:
        return db.execute("SELECT coalesce(sum(cost), 0) FROM calls WHERE month = ?", (month,)).fetchone()[0]

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(str(self.path), timeout=10, isolation_level=None)) as db:
                with self._ready:
                    db.executescript(_SCHEMA)
                yield db
        except (sqlite3.Error, OSError) as exc:
            raise ProviderError(f"the spending record cannot be used, so nothing is spent: {exc}") from exc


def metered(transport: Transport, ledger: Ledger, prices: Mapping[str, Price], spending: Spending) -> Transport:
    """The same transport, but it limits the length of replies and pays for each call. Everything that is sent goes through here."""

    def send(url: str, headers: dict, payload: dict | None) -> dict:
        if payload is None:  # only asks whether the server is there
            return transport(url, headers, payload)
        price = prices.get(payload.get("model", ""))
        if price is None:
            raise ConfigError(f"no price for {payload.get('model')}")
        payload, written = _limited(url, payload, spending)
        if not (price.input or price.output):
            return transport(url, headers, payload)
        most_read = len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + EXTRA_TOKENS
        most = _cost(price, most_read, written)
        number = ledger.reserve(payload["model"], most)
        reply = transport(url, headers, payload)
        used = _used(reply)
        if used is not None:
            ledger.settle(number, _cost(price, *used))
        return reply

    return send


def _limited(url: str, payload: dict, spending: Spending) -> tuple[dict, int]:
    """The request with a limit on the reply, and that limit. An embedding has no reply to limit."""
    if "messages" not in payload:
        return payload, 0
    most = spending.max_output_tokens
    if url.endswith("/api/chat"):  # Ollama's own API
        return {**payload, "options": {**payload.get("options", {}), "num_predict": most}}, most
    return {**payload, spending.output_limit: most}, most


def _used(reply: dict) -> tuple[int, int] | None:
    """Tokens read and written, or None unless the reply says so in a way that can be trusted."""
    usage = reply["usage"] if isinstance(reply.get("usage"), dict) else {"prompt_tokens": reply.get("prompt_eval_count"), "completion_tokens": reply.get("eval_count")}
    read, wrote = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if "data" in reply:  # embeddings
        wrote = 0
    elif wrote == 0:  # every answer has some words, so nobody counted
        return None
    if any(isinstance(count, bool) or not isinstance(count, int) or count < 0 for count in (read, wrote)):
        return None
    return read, wrote


def _cost(price: Price, read: int, wrote: int) -> int:
    return int((price.input * read + price.output * wrote).to_integral_value(ROUND_CEILING))
