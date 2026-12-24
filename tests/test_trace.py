import sqlite3
import threading

import pytest

from app.trace import AGENT_RUN, ERROR_TYPE, INPUT_TOKENS, Trace, TraceStore, Tracing

DAY = 86_400 * 10**9


class Clock:
    def __init__(self, days=1000):
        self.time = days * DAY

    def __call__(self):
        return self.time


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    return TraceStore(tmp_path / "demo" / "traces.sqlite", keep_days=30, now=clock, timeout=0.1)


def ask(store, *steps, **fields):
    with Tracing(store).question(**fields) as trace:
        for name in steps:
            with trace.step(name):
                pass
    return trace.id


def test_the_file_is_made_by_the_first_trace_and_is_not_kept_open(store):
    assert store.recent(5) == ([], 0) and not store.path.parent.exists()
    ask(store)
    assert store.recent(5)[1] == 1
    store.path.unlink()  # Windows refuses this while the file is open


def test_an_agent_run_is_not_listed_among_the_questions(store):
    question = ask(store)
    run = ask(store, about=AGENT_RUN)
    assert [[trace["trace_id"] for trace in store.recent(5, *about)[0]] for about in ((), (AGENT_RUN,))] == [[question], [run]]
    assert store.recent(5)[1] == 1


def raw(store):
    """Every byte of the trace file and any journal beside it."""
    return b"".join(path.read_bytes() for path in store.path.parent.iterdir())


def test_a_trace_is_saved_and_read_back(store):
    with Tracing(store).question(corpus="demo", k=3, min_score=None) as trace:
        with trace.step("search"):
            pass
        with trace.step("generate") as step:
            step.set_attribute(INPUT_TOKENS, 12)
        trace.add_chunk(rank=1, source_id="s1", score=0.5, cited=True)
        trace.set(status="answered")
    saved = TraceStore(store.path).read(trace.id)
    assert (saved["trace_id"], saved["corpus"], saved["k"], saved["status"]) == (trace.id, "demo", 3, "answered")
    assert saved["started_at"] == "1972-09-27T00:00:00.000+00:00" and "min_score" not in saved
    assert [(step["name"], step["status"]) for step in saved["steps"]] == [("search", "ok"), ("generate", "ok")]
    assert saved["steps"][1][INPUT_TOKENS] == 12 and 0 <= sum(step["ms"] for step in saved["steps"]) <= saved["ms"]
    assert saved["chunks"] == [{"rank": 1, "source_id": "s1", "score": 0.5, "cited": True}]
    assert store.read("0" * 32) is None


def test_a_failed_step_records_the_kind_of_error_but_not_its_message(store):
    with pytest.raises(ValueError):
        with Tracing(store).question() as trace:
            with trace.step("generate"):
                raise ValueError("MARKER")
    saved = store.read(trace.id)
    assert (saved["status"], saved[ERROR_TYPE]) == ("error", "ValueError")
    assert (saved["steps"][0]["status"], saved["steps"][0][ERROR_TYPE]) == ("error", "ValueError")
    assert b"MARKER" not in raw(store)


def test_only_the_listed_fields_are_saved(store):
    with Tracing(store).question(question="MARKER", corpus="demo") as trace:
        with trace.step("search") as step:
            step.set_attribute("prompt", "MARKER")
            step.add_event("note", {"text": "MARKER"})
            step.record_exception(ValueError("MARKER"))
        trace.add_chunk(text="MARKER", rank=1)
    assert store.read(trace.id)["chunks"] == [{"rank": 1}]
    assert b"MARKER" not in raw(store) and b"demo" in raw(store)


def test_old_traces_are_deleted_and_overwritten(store, clock):
    old = ask(store, "old_step", corpus="old_corpus")
    clock.time += 20 * DAY
    kept = ask(store, "new_step")
    clock.time += 11 * DAY
    store.delete_old()
    assert store.read(old) is None and store.read(kept)
    assert not any(text in raw(store) for text in (b"old_step", b"old_corpus", old.encode())) and b"new_step" in raw(store)


def test_a_program_left_running_also_deletes_old_traces(store, clock):
    old = ask(store)
    clock.time += 31 * DAY
    ask(store)
    assert store.read(old) is None


def test_deleting_does_not_create_a_file(store):
    store.delete_old()
    assert not store.path.exists()


def test_a_trace_that_cannot_be_saved_is_only_a_warning(store, capsys):
    ask(store)
    other = sqlite3.connect(store.path)
    other.execute("BEGIN EXCLUSIVE")
    lost = ask(store, "search")
    store.delete_old()
    other.close()
    captured = capsys.readouterr()
    assert "this question's trace was not saved" in captured.err and "old traces were not deleted" in captured.err
    assert captured.out == ""  # stdout belongs to the MCP protocol
    assert store.read(lost) is None and store.read(ask(store))


def test_an_unusable_file_or_folder_is_only_a_warning(tmp_path, capsys):
    (tmp_path / "file").write_text("not a database, " * 100, encoding="utf-8")
    for path in (tmp_path / "file", tmp_path / "file" / "traces.sqlite"):
        assert ask(TraceStore(path))
    assert capsys.readouterr().err.count("was not saved") == 2


def test_questions_asked_at_the_same_time_get_separate_complete_traces(tmp_path):
    store = TraceStore(tmp_path / "traces.sqlite", timeout=30)
    tracing, start, ids = Tracing(store), threading.Barrier(8), {}

    def run(number):
        start.wait()
        with tracing.question(k=number) as trace:
            for step in range(number):
                with trace.step(f"q{number}s{step}"):
                    pass
        ids[number] = trace.id

    threads = [threading.Thread(target=run, args=(number,)) for number in range(1, 9)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for number in range(1, 9):
        saved = TraceStore(store.path).read(ids[number])
        assert saved["k"] == number and [step["name"] for step in saved["steps"]] == [f"q{number}s{i}" for i in range(number)]


def test_nothing_is_recorded_when_tracing_is_off():
    with Tracing().question(corpus="demo") as trace:
        with trace.step("search") as step:
            step.set_attribute(INPUT_TOKENS, 1)
    assert trace.id == "" and Trace().id == ""


def test_settings_in_the_environment_cannot_cut_a_trace_short(store, monkeypatch):
    for name in ("OTEL_SPAN_EVENT_COUNT_LIMIT", "OTEL_SPAN_ATTRIBUTE_COUNT_LIMIT", "OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT"):
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "always_off")
    with Tracing(store).question(corpus="demo", k=2) as trace:
        for rank in range(1, 201):
            trace.add_chunk(rank=rank)
    saved = store.read(trace.id)
    assert (saved["corpus"], saved["k"], len(saved["chunks"])) == ("demo", 2, 200)
