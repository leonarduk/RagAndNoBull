"""python -m app traces: the reason for each outcome has to be clear from the output alone."""
import sqlite3

import pytest

from app import cli
from app.answer import ANSWERED, BLOCKED, LIVE_DATA, NOT_COVERED, REJECTED
from app.trace import (
    AGENT_RUN,
    ALLOWED,
    INPUT_TOKENS,
    MODEL,
    OUTPUT_TOKENS,
    PROVIDER,
    REFUSED,
    TOOL_CALL,
    WARNED,
    TraceStore,
    Tracing,
    record_lookup,
)

DAY = 86_400 * 10**9
SEARCHED = ("live_data", "embed", "search", "relevance")
ASKED = (*SEARCHED, "hosted_model", "generate", "citations")


@pytest.fixture
def store(tmp_path):
    return TraceStore(tmp_path / "data" / "demo" / "traces.sqlite")


@pytest.fixture
def show(tmp_path, capsys):
    """show(*words) runs the command and returns its exit code, output and errors."""
    config = tmp_path / "config.yaml"

    def run(*words, settings=""):
        config.write_text(settings, encoding="utf-8")
        code = cli.main(["traces", str(tmp_path / "demo"), *words, "--config", str(config), "--data-root", str(tmp_path / "data")])
        return code, *capsys.readouterr()
    return run


def save(store, status, steps=ASKED, scores=(0.8, 0.7), cited=(), fails=None, guardrail=None, **fields):
    settings = {"entry": "ask", "question_characters": 48, "min_score": 0.65, "search": "vector", MODEL: "m", PROVIDER: "here"}
    try:
        with Tracing(store).question(**{**settings, **fields}) as trace:
            for rank, score in enumerate(scores, start=1):
                trace.add_chunk(rank=rank, source_id=f"s{rank}", start=0, end=800, score=score, cited=rank in cited)
            for name in steps:
                with trace.step(name) as step:
                    if name == fails:
                        raise ConnectionError("MARKER")
                    if name == "generate":
                        step.set_attributes({INPUT_TOKENS: 2228, OUTPUT_TOKENS: 105})
            if guardrail:
                trace.guardrail(guardrail[0], guardrail[1], guardrail[2], **guardrail[3])
            trace.set(status=status)
    except ConnectionError:
        pass
    return trace.id


@pytest.mark.parametrize("trace, reason, last_step", [
    ({"status": ANSWERED, "cited": (2,)}, "The model answered from 2 chunks and cited 1.", "citations valid? yes"),
    ({"status": LIVE_DATA, "steps": SEARCHED[:1], "scores": ()}, "does not record which rule", "yes: refused here"),
    ({"status": NOT_COVERED, "steps": SEARCHED, "scores": (0.58, 0.5)},
     "Refused before asking the model: the best chunk scored 0.58, and at least 0.65 was needed.", "no: refused here"),
    ({"status": NOT_COVERED, "steps": SEARCHED, "scores": ()}, "the search found nothing", "no: refused here"),
    ({"status": NOT_COVERED}, "Refused by the model: it read 2 chunks", "do not cover it: refused here"),
    ({"status": BLOCKED, "steps": ASKED[:5]}, "may not go to a hosted model", "no: stopped here"),
    ({"status": REJECTED}, "without citing its sources properly", "no: rejected here"),
    ({"status": None, "steps": ASKED[:6], "fails": "generate"}, "It stopped in the step 'generate' with ConnectionError.", "failed: ConnectionError"),
], ids=["answered", "live data", "cut-off", "nothing found", "model says no", "blocked", "rejected", "error"])
def test_each_outcome_is_explained(store, show, trace, reason, last_step):
    trace_id = save(store, **trace)
    code, out, err = show(trace_id)
    assert code == 0 and reason in out and err == "" and "MARKER" not in out
    steps = out.split("Steps\n")[1].split("\n\n")[0].splitlines()
    assert last_step in steps[-1] and len(steps) == len(trace.get("steps", ASKED))
    assert "refused here" not in "".join(steps[:-1]) and "Traces never hold the question" in out


@pytest.mark.parametrize("status, guardrail, reason", [
    (LIVE_DATA, ("live_data", REFUSED, "always", {"phrase": "seats left"}), "it contains 'seats left', which always needs live information."),
    (LIVE_DATA, ("live_data", REFUSED, "with_specific_time", {"phrase": "ticket"}), "'ticket' and names a specific day, date or time."),
    (BLOCKED, ("hosted_model", REFUSED, "blocked", {"sources": ["s1", "s2"]}), "It came from s1, s2."),
    (REJECTED, ("citations", REFUSED, "empty_reply", {}), "It was empty."),
    (REJECTED, ("citations", REFUSED, "no_citation", {}), "It cited nothing."),
    (REJECTED, ("citations", REFUSED, "unknown_citation", {}), "It cited a source it was not given."),
    (ANSWERED, ("community_warning", WARNED, "both_kinds_cited", {}), "A warning was shown"),
    (ANSWERED, ("live_data", ALLOWED, "exception", {"phrase": "refund"}), "no, because 'refund' shows it is about a rule"),
])
def test_a_recorded_decision_gives_the_exact_reason(store, show, status, guardrail, reason):
    out = show(save(store, status, guardrail=guardrail))[1]
    assert reason in out and "does not record" not in out


def test_one_trace_shows_its_numbers(store, show):
    _, out, _ = show(save(store, ANSWERED, cited=(1,)))
    assert "with 'ask', 48 characters" in out and "yes, 0.80 with 0.65 needed" in out
    assert "asked m (here), read 2,228 tokens and wrote 105" in out
    assert [line.split() for line in out.splitlines()[-2:]] == [["1", "0.800", "yes", "s1", "0-800"], ["2", "0.700", "s2", "0-800"]]


def test_the_number_to_list_must_be_at_least_one(show, capsys):
    for number in ("0", "-1", "x"):
        with pytest.raises(SystemExit):
            show("-n", number)
        assert "must be a whole number, 1 or more" in capsys.readouterr().err


def test_the_chunk_list_says_what_its_order_means(store, show):
    assert "in the order the model read them" in show(save(store, ANSWERED))[1]
    assert "in search order" in show(save(store, NOT_COVERED, SEARCHED, scores=(0.5,)))[1]


def test_a_near_miss_does_not_look_like_a_tie(store, show):
    _, out, _ = show(save(store, NOT_COVERED, SEARCHED, scores=(0.6499,)))
    assert "scored 0.6499, and at least 0.6500 was needed" in out


def test_after_reranking_the_best_score_is_not_guessed(store, show):
    """The list then holds the reranked chunks, so the one that passed the check may be missing from it."""
    _, out, _ = show(save(store, ANSWERED, (*SEARCHED, "rerank", *ASKED[4:]), scores=(0.5,)))
    assert "yes, at least 0.65" in out and "yes, 0.50" not in out


def test_a_trace_without_its_chunks_can_still_be_shown(store, show):
    code, out, _ = show(save(store, NOT_COVERED, scores=()))
    assert code == 0 and "yes, at least 0.65" in out


def test_a_failure_outside_the_steps_is_explained(store, show):
    with pytest.raises(OSError), Tracing(store).question() as trace:
        raise OSError("MARKER")
    _, out, _ = show(trace.id)
    assert "outside the steps below with OSError" in out and "none" in out and "MARKER" not in out


def test_the_list_is_newest_first_and_can_be_cut_short(tmp_path, show):
    path, ids = tmp_path / "data" / "demo" / "traces.sqlite", []
    for day, status in ((1000, LIVE_DATA), (1002, NOT_COVERED), (1001, ANSWERED)):
        ids.append(save(TraceStore(path, now=lambda day=day: day * DAY), status, SEARCHED, scores=(0.58,)))
    code, out, _ = show()
    rows = [line.split() for line in out.splitlines()[4:]]
    assert code == 0 and [row[0] for row in rows] == [ids[i][:8] for i in (1, 2, 0)]
    assert "The 3 most recent of 3" in out and "refused: best score 0.58, needed 0.65" in out and "refused: needs live data" in out
    assert "The 1 most recent of 3" in show("-n", "1")[1]


def test_the_first_characters_of_an_id_are_enough_unless_two_share_them(store, show):
    trace_id = save(store, ANSWERED)
    assert f"Trace {trace_id}" in show(trace_id[:8].upper())[1]
    with sqlite3.connect(store.path) as db:
        db.execute("INSERT INTO traces SELECT ? || substr(trace_id, 9), started_at, ms, fields FROM traces", (trace_id[:7] + "x",))
    db.close()
    code, out, err = show(trace_id[:7])
    assert (code, out) == (1, "") and "2 ids begin with" in err


@pytest.mark.parametrize("unknown", ["zzz", "%"])
def test_an_unknown_id_is_an_error(store, show, unknown):
    save(store, ANSWERED)
    code, out, err = show(unknown)
    assert (code, out) == (1, "") and "no trace begins with" in err and "may have been deleted" in err


def test_no_traces_yet_is_explained_and_no_file_is_made(store, show, tmp_path):
    code, out, _ = show()
    assert code == 0 and "No traces for demo yet" in out and not (tmp_path / "data").exists()
    code, out, err = show("abc")
    assert (code, out) == (1, "") and "there are no traces for demo yet" in err and "deleted" not in err
    assert not (tmp_path / "data").exists()
    save(store, ANSWERED)
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM traces")
    db.close()
    assert "No traces for demo yet" in show()[1]


def test_saved_traces_can_still_be_read_when_tracing_is_off(store, show):
    save(store, ANSWERED)
    _, out, _ = show(settings="tracing: {enabled: false}")
    assert out.startswith("Tracing is off") and "answered" in out


def test_reading_changes_nothing(tmp_path, show):
    old = TraceStore(tmp_path / "data" / "demo" / "traces.sqlite", now=lambda: DAY)  # far past the 30 days
    trace_id, before = save(old, ANSWERED), old.path.read_bytes()
    assert show()[0] == show(trace_id)[0] == 0
    assert old.path.read_bytes() == before and [path.name for path in old.path.parent.iterdir()] == ["traces.sqlite"]


def test_the_report_matches_a_hand_count(store, show):
    """Five traces: 3 let through by live data, 2 of those by relevance, and 1 that failed before any check."""
    allowed, refused = ("live_data", ALLOWED, "no_match"), ("live_data", REFUSED, "always")
    for decisions in ([allowed, ("relevance", ALLOWED, "close_enough")], [("live_data", ALLOWED, "exception"), ("relevance", ALLOWED, "close_enough"),
                      ("community_warning", WARNED, "both_kinds_cited")], [allowed, ("relevance", REFUSED, "below_cutoff")], [refused], []):
        with Tracing(store).question() as trace:
            for decision in decisions:
                trace.guardrail(*decision)
    code, out, _ = show("--guardrails")
    table = [line.split(maxsplit=5) for line in out.split("reasons\n")[1].split("\n\n")[0].splitlines()]
    assert code == 0 and "in 4 of 5 traces" in out and "The rest hold none" in out
    assert table == [["live_data", "4", "3", "1", "0", "no_match 2, exception 1, always 1"], ["relevance", "3", "2", "1", "0", "close_enough 2, below_cutoff 1"],
                     ["hosted_model", "0", "0", "0", "0"], ["not_covered", "0", "0", "0", "0"], ["citations", "0", "0", "0", "0"],
                     ["community_warning", "1", "0", "0", "1", "both_kinds_cited 1"], ["lookup_rules", "0", "0", "0", "0"]]


def test_the_report_counts_a_check_it_does_not_know_and_takes_no_id(store, show):
    save(store, ANSWERED, guardrail=("from_a_newer_version", REFUSED, "new_reason", {}))
    assert ["from_a_newer_version", "1", "0", "1", "0", "new_reason", "1"] in [line.split() for line in show("--guardrails")[1].splitlines()]
    code, out, err = show("abc", "--guardrails")
    assert (code, out) == (1, "") and "takes no id" in err


def test_the_report_without_traces_or_with_only_old_ones(store, show, tmp_path):
    assert "No traces for demo yet" in show("--guardrails")[1] and not (tmp_path / "data").exists()
    save(store, ANSWERED)
    with sqlite3.connect(store.path) as db:
        db.execute("DROP TABLE guardrails")
    db.close()
    assert "in 0 of 1 traces" in show("--guardrails")[1]


def test_one_agent_run_can_be_shown_as_a_whole(store, show):
    run = "ab" * 16
    with Tracing(store).question(about=AGENT_RUN, run_id=run, entry="agent") as trace:
        first = save(store, LIVE_DATA, SEARCHED[:1], scores=(), entry="agent", run_id=run)  # asked during the run
        save(store, ANSWERED)  # someone else's question
        with trace.lookup("train_times", "model") as step:
            record_lookup(step, {"status": "found", "source": {"looked_up_at": "2030-01-06T09:00:00Z"}})
        with trace.lookup(None, "model") as step:
            step.set_attributes({"outcome": "refused", "reason": "no_such_tool"})
        trace.set(status="finished")
    for words in ((run,), (run[:6],)):
        code, out, _ = show(*words)
        assert code == 0 and f"Agent run {run}" in out and "finished" in out
        assert "train_times   chosen by the model" in out and "found" in out and "looked up 2030-01-06" in out
        assert "unknown tool" in out and "refused (no_such_tool)" in out and first[:8] in out and out.count("refused: needs live data") == 1
        assert "answered" not in out
    assert "train_times found, unknown tool refused (no_such_tool)" in show("--lookups")[1]
    assert "Not listed: agent runs and tool calls (1)" in show()[1] and "The 2 most recent of 2" in show()[1]
    assert f"Agent run {run}" in show(trace.id)[1]


def test_the_start_of_two_run_ids_is_not_enough(store, show):
    for run in ("abc1", "abc2"):
        with Tracing(store).question(about=AGENT_RUN, run_id=run, entry="agent"):
            pass
    code, out, err = show("abc")
    assert (code, out) == (1, "") and "2 ids begin with 'abc'" in err and "Agent run abc1" in show("abc1")[1]


def test_a_trace_and_a_run_that_begin_alike_are_not_guessed_between(store, show):
    with Tracing(store).question(entry="ask") as trace:
        pass
    start = trace.id[:8]
    with Tracing(store).question(run_id=f"{start}-run", entry="agent"):  # a question whose run has no trace of its own any more
        pass
    code, out, err = show(start)
    assert (code, out) == (1, "") and f"2 ids begin with '{start}'" in err
    code, out, _ = show(f"{start}-run")
    assert code == 0 and f"Agent run {start}-run" in out and show(trace.id)[0] == 0


def test_a_tool_call_from_an_assistant_can_be_shown(store, show):
    assert "No agent runs or tool calls" in show("--lookups")[1]
    with Tracing(store).question(about=TOOL_CALL, entry="mcp") as trace, trace.lookup("weather_forecast", "assistant") as step:
        record_lookup(step, {"status": "lookup_failed"})
    code, out, _ = show(trace.id)
    assert code == 0 and "chosen by the assistant" in out and "lookup_failed" in out
    assert "tool call" in show("--lookups")[1] and "No traces for demo yet" in show()[1]


def test_a_file_from_before_guardrails_can_still_be_read(store, show):
    trace_id = save(store, LIVE_DATA)
    with sqlite3.connect(store.path) as db:
        db.execute("DROP TABLE guardrails")
    db.close()
    before = store.path.read_bytes()
    assert "does not record which rule" in show(trace_id)[1] and store.path.read_bytes() == before
    assert store.read(save(store, ANSWERED, guardrail=("citations", ALLOWED, "valid", {})))["guardrails"]  # the next trace adds the table


def test_a_file_that_is_not_a_trace_file_is_an_error(store, show):
    store.path.parent.mkdir(parents=True)
    store.path.write_text("not a database, " * 100, encoding="utf-8")
    code, out, err = show()
    assert (code, out) == (1, "") and "cannot read the traces in" in err
