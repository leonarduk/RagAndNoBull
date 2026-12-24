"""Traces: what happened to each question, step by step, and how long each step took.

OpenTelemetry makes the spans (its name for timed steps). Each trace is saved to a SQLite file on this computer, and
nothing is sent anywhere. A trace never holds the question, the answer, source text, a server address or an error
message: only the fields listed below are saved, whatever a span carries. It is still private, because the time and
the sources used show what a question was about.

Tracing must never cost the user an answer. If a trace cannot be saved, a warning is printed and that is all.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanLimits, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import NoOpTracer, Span, StatusCode, Tracer, format_trace_id, set_span_in_context

ERROR = "error"  # the status of a question or step that raised an error

# Names from OpenTelemetry's conventions where it has one, so other tools would recognise them. The rest are ours.
PROVIDER, MODEL, ERROR_TYPE = "gen_ai.provider.name", "gen_ai.request.model", "error.type"
INPUT_TOKENS, OUTPUT_TOKENS = "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens"
TOOL = "gen_ai.tool.name"

TRACE_FIELDS = frozenset({
    "corpus", "entry", "question_characters", "status", "k", "min_score", "search", "embedding_model", "reasoning_effort",
    "prompt_sha256", "settings_sha256", "about", "golden_id", "run_id", PROVIDER, MODEL, ERROR_TYPE,
})
STEP_FIELDS = frozenset({INPUT_TOKENS, OUTPUT_TOKENS, ERROR_TYPE, TOOL, "chosen_by", "outcome", "reason", "looked_up_at"})
GUARDRAIL_FIELDS = ("check", "decision", "reason", "phrase", "specific_time", "score", "cutoff", "sources", "tool")
CHUNK_FIELDS = ("rank", "source_id", "start", "end", "content_sha256", "score", "cited")
_CHUNK, _GUARDRAIL = "chunk", "guardrail"

ALLOWED, REFUSED, WARNED = "allowed", "refused", "warned"  # what a guardrail decided

# Every check that records a decision, in the order they run. The report uses it to name the ones that never ran.
CHECKS = ("live_data", "relevance", "hosted_model", "not_covered", "citations", "community_warning", "lookup_rules")

QUESTION, AGENT_RUN, TOOL_CALL = "question", "agent_run", "tool_call"  # what a trace is about: its "about" field, absent for a question

_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (trace_id TEXT PRIMARY KEY, started_at INTEGER NOT NULL, ms REAL NOT NULL, fields TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS traces_by_age ON traces (started_at);
CREATE TABLE IF NOT EXISTS steps (
    trace_id TEXT NOT NULL REFERENCES traces ON DELETE CASCADE, position INTEGER NOT NULL,
    name TEXT NOT NULL, status TEXT NOT NULL, ms REAL NOT NULL, fields TEXT NOT NULL,
    PRIMARY KEY (trace_id, position)
);
CREATE TABLE IF NOT EXISTS guardrails (
    trace_id TEXT NOT NULL REFERENCES traces ON DELETE CASCADE, position INTEGER NOT NULL, fields TEXT NOT NULL,
    PRIMARY KEY (trace_id, position)
);
CREATE TABLE IF NOT EXISTS chunks (
    trace_id TEXT NOT NULL REFERENCES traces ON DELETE CASCADE, position INTEGER NOT NULL, fields TEXT NOT NULL,
    PRIMARY KEY (trace_id, position)
);
"""


class TraceError(Exception):
    """The saved traces cannot be read, or the one asked for is not there."""


class TraceStore(SpanExporter):
    """Saves each trace in one go when its question is finished, and deletes traces older than keep_days.

    The file is only open while something is read or saved, so there is nothing to close. It is made when the first trace is saved.
    """

    def __init__(self, path: str | Path, keep_days: int = 30, now: Callable[[], int] = time.time_ns, timeout: float = 2):
        """timeout is how many seconds to wait while another process is writing."""
        self.path, self._keep, self.now, self._timeout = Path(path), keep_days * 86_400 * 10**9, now, timeout
        self._steps: dict[int, list[ReadableSpan]] = {}  # finished steps of questions still being answered
        self._lock = threading.Lock()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        for span in spans:
            trace = span.context.trace_id
            with self._lock:
                if span.parent is not None:
                    self._steps.setdefault(trace, []).append(span)
                    continue
                steps = self._steps.pop(trace, [])
            try:
                self._save(span, steps)
            except (sqlite3.Error, OSError) as exc:
                print(f"warning: this question's trace was not saved: {exc}", file=sys.stderr)
                return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def delete_old(self) -> None:
        if not self.path.exists():
            return
        try:
            with closing(self._open()) as db, db:
                self._delete_old(db)
        except (sqlite3.Error, OSError) as exc:
            print(f"warning: old traces were not deleted: {exc}", file=sys.stderr)

    def recent(self, limit: int, about: str | tuple[str, ...] = QUESTION) -> tuple[list[dict], int]:
        """The newest traces about questions, or about the kinds named, newest first, and how many there are in all."""
        about = (about,) if isinstance(about, str) else about
        chosen = f"FROM traces WHERE coalesce(json_extract(fields, '$.about'), 'question') IN ({', '.join('?' * len(about))})"
        with self._reading() as db:
            if db is None:
                return [], 0
            ids = [row[0] for row in db.execute(f"SELECT trace_id {chosen} ORDER BY started_at DESC, rowid DESC LIMIT ?", (*about, limit))]
            [total] = db.execute(f"SELECT count(*) {chosen}", about).fetchone()
        return [trace for trace in map(self.read, ids) if trace], total

    def find(self, start: str) -> list[str]:
        """The full ids that begin with these characters."""
        with self._reading() as db:
            found = db.execute("SELECT trace_id FROM traces WHERE substr(trace_id, 1, ?) = ?", (len(start), start.lower())) if db else []
            return [row[0] for row in found]

    def find_runs(self, start: str) -> list[str]:
        """The full ids of the agent runs that begin with these characters."""
        with self._reading() as db:
            found = db.execute("SELECT DISTINCT json_extract(fields, '$.run_id') AS run FROM traces WHERE substr(run, 1, ?) = ?",
                               (len(start), start.lower())) if db else []
            return [row[0] for row in found]

    def run(self, run_id: str) -> list[dict]:
        """Every trace of one agent run: the run itself first, then its questions in the order they were asked."""
        with self._reading() as db:
            ids = [row[0] for row in db.execute("SELECT trace_id FROM traces WHERE json_extract(fields, '$.run_id') = ? "
                                                "ORDER BY started_at, rowid", (run_id,))] if db else []
        traces = [trace for trace in map(self.read, ids) if trace]
        return sorted(traces, key=lambda trace: trace.get("about") != AGENT_RUN)

    def guardrail_counts(self) -> tuple[list[tuple[str, str, str, int]], int, int]:
        """(check, decision, reason, count) for every guardrail, in the order the checks run. Then how many traces hold
        decisions, and how many there are in all: older ones and failures before the first check hold none."""
        with self._reading() as db:
            if db is None:
                return [], 0, 0
            [total] = db.execute("SELECT count(*) FROM traces").fetchone()
            if not _has_guardrails(db):
                return [], 0, total
            [held] = db.execute("SELECT count(DISTINCT trace_id) FROM guardrails").fetchone()
            rows = db.execute("""
                SELECT json_extract(fields, '$.check') AS name, json_extract(fields, '$.decision') AS decision,
                       json_extract(fields, '$.reason') AS reason, count(*) AS n
                FROM guardrails GROUP BY name, decision, reason ORDER BY decision, n DESC, reason""").fetchall()
        return sorted(rows, key=lambda row: CHECKS.index(row[0]) if row[0] in CHECKS else len(CHECKS)), held, total

    @contextmanager
    def _reading(self) -> Iterator[sqlite3.Connection | None]:
        """A connection that cannot change the file, or None when there is no file: reading must not create one."""
        if not self.path.exists():
            yield None
            return
        try:
            with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=self._timeout)) as db:
                yield db
        except sqlite3.Error as exc:
            raise TraceError(f"cannot read the traces in {self.path}: {exc}") from exc

    def read(self, trace_id: str) -> dict | None:
        with self._reading() as db:
            if db is None:
                return None
            trace = db.execute("SELECT started_at, ms, fields FROM traces WHERE trace_id = ?", (trace_id,)).fetchone()
            if trace is None:
                return None
            steps = db.execute("SELECT name, status, ms, fields FROM steps WHERE trace_id = ? ORDER BY position", (trace_id,))
            chunks = db.execute("SELECT fields FROM chunks WHERE trace_id = ? ORDER BY position", (trace_id,))
            guardrails = db.execute("SELECT fields FROM guardrails WHERE trace_id = ? ORDER BY position", (trace_id,)) if _has_guardrails(db) else []
            started_at = datetime.fromtimestamp(trace[0] / 1e9, UTC).isoformat(timespec="milliseconds")
            return {"trace_id": trace_id, "started_at": started_at, "ms": trace[1], **json.loads(trace[2]),
                    "steps": [{"name": name, "status": status, "ms": ms, **json.loads(fields)} for name, status, ms, fields in steps],
                    "guardrails": [json.loads(fields) for fields, in guardrails], "chunks": [json.loads(fields) for fields, in chunks]}

    def _open(self) -> sqlite3.Connection:
        """A new connection each time, because SQLite connections cannot be shared between threads."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path), timeout=self._timeout)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA secure_delete = ON")  # overwrite deleted traces, instead of leaving them in the file
            db.executescript(_SCHEMA)
        except BaseException:
            db.close()
            raise
        return db

    def _save(self, root: ReadableSpan, steps: Sequence[ReadableSpan]) -> None:
        trace_id = format_trace_id(root.context.trace_id)
        chunks, guardrails = ([event.attributes for event in root.events if event.name == name] for name in (_CHUNK, _GUARDRAIL))
        with closing(self._open()) as db, db:
            db.execute("INSERT INTO traces VALUES (?, ?, ?, ?)",
                       (trace_id, root.start_time, _ms(root), _allowed(root.attributes, TRACE_FIELDS)))
            db.executemany("INSERT INTO steps VALUES (?, ?, ?, ?, ?, ?)",
                           [(trace_id, position, step.name, ERROR if step.status.status_code is StatusCode.ERROR else "ok",
                             _ms(step), _allowed(step.attributes, STEP_FIELDS)) for position, step in enumerate(steps)])
            db.executemany("INSERT INTO guardrails VALUES (?, ?, ?)",
                           [(trace_id, position, _allowed(row, GUARDRAIL_FIELDS)) for position, row in enumerate(guardrails)])
            db.executemany("INSERT INTO chunks VALUES (?, ?, ?)",
                           [(trace_id, position, _allowed(chunk, CHUNK_FIELDS)) for position, chunk in enumerate(chunks)])
            self._delete_old(db)  # here too, so that a server left running for months keeps to the limit

    def _delete_old(self, db: sqlite3.Connection) -> None:
        db.execute("DELETE FROM traces WHERE started_at < ?", (self.now() - self._keep,))


def _has_guardrails(db: sqlite3.Connection) -> bool:
    """False for a file last written before guardrails were recorded. Reading must not add the table."""
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'guardrails'").fetchone())


def _ms(span: ReadableSpan) -> float:
    assert span.start_time is not None and span.end_time is not None  # only finished spans are saved
    return round((span.end_time - span.start_time) / 1e6, 3)


def _allowed(attributes: Mapping | None, names) -> str:
    found = attributes or {}
    return json.dumps({name: found[name] for name in names if name in found}, sort_keys=True)


class Trace:
    """One question's trace. With no arguments it records nothing, so code can use it without asking if tracing is on."""

    def __init__(self, tracer: Tracer | None = None, now: Callable[[], int] = time.time_ns, **fields):
        self._tracer = tracer or NoOpTracer()
        self._chunks: list = []
        self._cited: set = set()
        started, tick = now(), time.perf_counter_ns()  # the clock can be adjusted while a step runs; perf_counter cannot
        self._time = lambda: started + time.perf_counter_ns() - tick
        self._root = self._tracer.start_span("question", Context(), attributes=_present(fields), start_time=started)
        self._context = set_span_in_context(self._root, Context())
        context = self._root.get_span_context()
        self.id = format_trace_id(context.trace_id) if context.is_valid else ""  # empty when nothing is recorded

    @contextmanager
    def step(self, name: str) -> Iterator[Span]:
        span = self._tracer.start_span(name, self._context, start_time=self._time())
        try:
            yield span
        except BaseException as exc:
            span.set_status(StatusCode.ERROR)
            span.set_attribute(ERROR_TYPE, type(exc).__name__)  # never the message, which can repeat the question
            raise
        finally:
            span.end(self._time())

    @contextmanager
    def lookup(self, tool: str | None, chosen_by: str) -> Iterator[Span]:
        """One call to a tool, as a step. Its inputs and its reply are left out, because they say where and when someone travels."""
        with self.step("lookup") as step:
            step.set_attributes(_present({TOOL: tool, "chosen_by": chosen_by}))
            yield step

    def set(self, **fields) -> None:
        self._root.set_attributes(_present(fields))

    def add_chunk(self, **fields) -> None:
        self._root.add_event(_CHUNK, _present(fields), self._time())

    def guardrail(self, check: str, decision: str, reason: str, **numbers) -> None:
        """What one safety check decided, also when it let the question through. The reason is a fixed code, never free text."""
        self._root.add_event(_GUARDRAIL, _present({"check": check, "decision": decision, "reason": reason, **numbers}), self._time())

    def found(self, chunks: Sequence) -> None:
        """The chunks in use now, in order. The last call is the one saved, also when a later step fails."""
        self._chunks = list(chunks)

    def finish(self, answer) -> None:
        self.set(status=answer.status)
        self._cited = {citation.number for citation in answer.citations}

    def end(self) -> None:
        for number, chunk in enumerate(self._chunks, start=1):
            fields = {name: getattr(chunk, name) for name in CHUNK_FIELDS if name != "cited"}
            self.add_chunk(**fields, cited=number in self._cited)
        self._root.end(self._time())


class Tracing:
    """Starts a trace for each question. Without a store, tracing is off."""

    def __init__(self, store: TraceStore | None = None):
        self._now, self._tracer = time.time_ns, None
        if store:
            unlimited = SpanLimits.UNSET  # the defaults come from environment variables, and could cut a trace short
            limits = SpanLimits(max_events=unlimited, max_span_attributes=unlimited, max_event_attributes=unlimited,
                                max_attribute_length=unlimited)
            # Not registered as the program's tracer, so spans from other packages never reach the store.
            provider = TracerProvider(ALWAYS_ON, Resource({}), shutdown_on_exit=False, span_limits=limits)
            provider.add_span_processor(SimpleSpanProcessor(store))
            self._now, self._tracer = store.now, provider.get_tracer("ragandnobull")

    @contextmanager
    def question(self, **fields) -> Iterator[Trace]:
        """A trace that is saved when the block ends, however it ends."""
        trace = Trace(self._tracer, self._now, **fields)
        try:
            yield trace
        except BaseException as exc:
            trace.set(status=ERROR, **{ERROR_TYPE: type(exc).__name__})
            raise
        finally:
            trace.end()


def record_tokens(step: Span, usage: Mapping | None) -> None:
    for field, key in ((INPUT_TOKENS, "prompt_tokens"), (OUTPUT_TOKENS, "completion_tokens")):
        if isinstance(count := (usage or {}).get(key), int):  # only numbers: the server decides what is in here
            step.set_attribute(field, count)


def record_lookup(step: Span, result: Mapping | None) -> None:
    """How a lookup went and when its data was looked up, from what the tool returned."""
    result = result or {}
    found = {"outcome": result.get("status"), "looked_up_at": (result.get("source") or {}).get("looked_up_at")}
    step.set_attributes({name: value for name, value in found.items() if isinstance(value, str)})


def _present(fields: Mapping) -> dict:
    return {name: value for name, value in fields.items() if value is not None}
