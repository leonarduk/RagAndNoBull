"""Command line: python -m app fetch <corpus> | snapshot <corpus> | golden <corpus> | ingest <corpus> | search <corpus> <question> |
ask <corpus> <question> | serve <corpus> | mcp <corpus> | agent <corpus> <request> |
traces <corpus> [<id>] | audit <corpus> [<id>]."""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from textwrap import shorten

import yaml

from app.agent_settings import AgentConfigError
from app.answer import ANSWERED, COMMUNITY_LABEL, LIVE_DATA, NOT_COVERED, SYSTEM_PROMPT, Answer, answer_question
from app.api import AskServer
from app.approval import Ask, ask_at_keyboard
from app.audit import AuditError, AuditTrail, by_action
from app.audit_text import action_text
from app.audit_text import list_text as audit_list_text
from app.fetch import FetchError, Opener, fetch_source
from app.golden import GoldenError, review_sheet
from app.ingest import ingest_corpus
from app.live import LiveConfigError
from app.live_data import LiveDataError, load_live_data
from app.providers import (
    Config,
    ConfigError,
    Embedder,
    Generator,
    HashEmbedder,
    ProviderError,
    Reranker,
    build_embedder,
    build_generator,
    build_reranker,
    check_role,
    load_config,
    require_local,
)
from app.rag import RetrievalError, depth, describe_search, rerank, retrieve
from app.snapshot import SnapshotError, check_manifest, file_hash, write_manifest
from app.sources import SourceError, community_ids, corpus_raw_dir, load_sources, shareable_ids
from app.store import SQLiteStore, Store, StoreError
from app.store_pgvector import PgVectorStore, PostgresIndex
from app.trace import AGENT_RUN, MODEL, PROVIDER, QUESTION, TOOL_CALL, TraceError, TraceStore, Tracing
from app.trace_text import NO_TEXT, guardrail_text, list_text, lookups_text, run_text, trace_text
from app.train_status import TrainStatus, load_status_source
from app.train_times import TrainTimes, load_timetable_source
from app.weather import Weather, load_weather_source


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app")
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch", help="download the sources listed in <corpus>/sources.yaml")
    fetch.add_argument("corpus", help="corpus folder, for example travel")
    fetch.add_argument("--refresh", action="store_true", help="download again, archiving the old copy")
    fetch.add_argument("--data-root", default="data")
    snapshot = sub.add_parser("snapshot", help="record the downloads' checksums in <corpus>/snapshot.json")
    snapshot.add_argument("corpus")
    snapshot.add_argument("--check", action="store_true", help="compare the downloads with the recorded snapshot instead")
    snapshot.add_argument("--data-root", default="data")
    golden = sub.add_parser("golden", help="check golden-set passages against the downloads and write a review sheet")
    golden.add_argument("corpus")
    golden.add_argument("--data-root", default="data")
    ingest = sub.add_parser("ingest", help="chunk, embed and store the downloaded sources")
    ingest.add_argument("corpus")
    ingest.add_argument("--config", default="config.yaml")
    ingest.add_argument("--data-root", default="data")
    ingest.add_argument("--embedder", choices=["configured", "hash"], default="configured",
                        help="'hash' uses the offline test embedder (no model server); its index is only for dry runs")
    search = sub.add_parser("search", help="show the indexed chunks closest to a question")
    search.add_argument("corpus")
    search.add_argument("question")
    search.add_argument("-k", type=int, default=5, help="how many chunks to show (default 5)")
    search.add_argument("--config", default="config.yaml")
    search.add_argument("--data-root", default="data")
    search.add_argument("--embedder", choices=["configured", "hash"], default="configured",
                        help="must match the embedder the index was built with")
    ask = sub.add_parser("ask", help="answer a question from the indexed sources, with citations")
    ask.add_argument("corpus")
    ask.add_argument("question")
    serve = sub.add_parser("serve", help="answer questions over HTTP, on this computer only: POST /ask")
    serve.add_argument("corpus")
    serve.add_argument("--port", type=int, default=8000)
    mcp = sub.add_parser("mcp", help="offer live train times, weather and cited answers to an AI assistant, over stdin and stdout")
    mcp.add_argument("corpus")
    agent = sub.add_parser("agent", help="look up what a trip needs and write a report, asking before it saves anything")
    agent.add_argument("corpus")
    agent.add_argument("request", help="the trip in plain words; leave out names, passport numbers and booking references")
    traces = sub.add_parser("traces", help="list recent questions, or show what happened to one and why",
                            description=f"List recent questions, or show what happened to one and why. {NO_TEXT}")
    traces.add_argument("corpus")
    traces.add_argument("id", nargs="?", help="the id from the list or of an agent run, or its first characters")
    traces.add_argument("--lookups", action="store_true", help="list agent runs and tool calls from an assistant, instead of questions")
    traces.add_argument("--guardrails", action="store_true", help="count what each safety check decided, over all the traces kept")
    traces.add_argument("-n", type=_positive, default=20, help="how many to list (default 20)")
    traces.add_argument("--config", default="config.yaml")
    traces.add_argument("--data-root", default="data")
    audit = sub.add_parser("audit", help="list what the agent asked to do, or show who allowed one action and what came of it")
    audit.add_argument("corpus")
    audit.add_argument("id", nargs="?", help="the id from the list, or its first characters")
    audit.add_argument("--verify", nargs="?", const="", metavar="CHECKSUM",
                       help="check that no record was changed; with a checksum you noted earlier, also that it is still there")
    audit.add_argument("-n", type=_positive, default=20, help="how many to list (default 20)")
    audit.add_argument("--data-root", default="data")
    for command in (ask, serve, mcp, agent):
        command.add_argument("-k", type=int, default=10, help="how many chunks the model may use (default 10)")
        command.add_argument("--config", default="config.yaml")
        command.add_argument("--data-root", default="data")
        command.add_argument("--embedder", choices=["configured", "hash"], default="configured",
                             help="must match the embedder the index was built with")
    return parser


def _positive(text: str) -> int:
    if not (text.isascii() and text.isdigit() and int(text)):
        raise argparse.ArgumentTypeError(f"must be a whole number, 1 or more, not '{text}'")
    return int(text)


def main(argv: list[str] | None = None, opener: Opener | None = None, generator: Generator | None = None,
         ask: Ask = ask_at_keyboard) -> int:
    args = _parser().parse_args(argv)
    corpus = Path(args.corpus)
    try:
        if args.command == "fetch":
            return _fetch(corpus, args, opener)
        if args.command == "snapshot":
            manifest = (check_manifest if args.check else write_manifest)(corpus, args.data_root)
            print(f"snapshot {manifest['snapshot']}: {len(manifest['sources'])} sources {'match' if args.check else 'recorded'}")
            return 0
        if args.command == "golden":
            return _golden(corpus, args)
        if args.command == "search":
            return _search(corpus, args)
        if args.command == "ask":
            return _ask(corpus, args, generator)
        if args.command == "serve":
            return _serve(corpus, args, generator)
        if args.command == "mcp":
            return _mcp(corpus, args, generator)
        if args.command == "agent":
            return _agent(corpus, args, generator, ask)
        if args.command == "traces":
            return _traces(corpus, args)
        if args.command == "audit":
            return _audit(corpus, args)
        return _ingest(corpus, args)
    except (ConfigError, ProviderError, FetchError, SnapshotError, GoldenError, RetrievalError, LiveDataError,
            LiveConfigError, AgentConfigError, SourceError, StoreError, TraceError, AuditError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except yaml.YAMLError as exc:  # the loaders that know their file name say so themselves
        print(f"error: a YAML file in {corpus} cannot be read. Check it for typing mistakes: {exc}", file=sys.stderr)
        return 1


def _golden(corpus: Path, args) -> int:
    sheet, problems = review_sheet(corpus, args.data_root)
    path = Path(args.data_root) / corpus.name / "golden-check.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sheet, encoding="utf-8")
    for problem in problems:
        print(f"FAILED  {problem}", file=sys.stderr)
    print(f"{len(problems)} problems; review sheet written to {path}")
    return 1 if problems else 0


def _fetch(corpus: Path, args, opener: Opener | None) -> int:
    raw_dir = corpus_raw_dir(corpus, args.data_root)
    failures = 0
    for entry in load_sources(corpus / "sources.yaml"):
        try:
            path = fetch_source(entry, raw_dir, opener=opener, refresh=args.refresh)
            print(f"ok      {entry.id} -> {path}")
        except FetchError as exc:
            failures += 1
            print(f"FAILED  {entry.id}: {exc}", file=sys.stderr)
    return 1 if failures else 0


def embedder_and_index(corpus: Path, args) -> tuple[Embedder, Path | PostgresIndex, Config | None]:
    """The embedder chosen on the command line and the index that belongs to it."""
    if args.embedder == "hash":
        print("embedder: offline hash embedder (dry run)")
        return HashEmbedder(), Path(args.data_root) / corpus.name / "index-hash.sqlite", None
    config = load_config(args.config)
    print(check_role(config.role("embed"), probe=True))
    return build_embedder(config), index_location(config, corpus.name), config


def index_location(config: Config, corpus: str) -> Path | PostgresIndex:
    if not config.store_url_env:
        return Path(config.store_path.format(corpus=corpus))
    url = os.environ.get(config.store_url_env)
    if not url:
        raise ConfigError(f"the index is set to be in PostgreSQL: put its address in the environment variable {config.store_url_env}")
    return PostgresIndex(url, corpus)


def open_index(location: Path | PostgresIndex, embedder: Embedder, create: bool = False) -> Store:
    if not create and not location.exists():
        raise RetrievalError(f"{location} not found: run ingest first")
    if isinstance(location, PostgresIndex):
        return PgVectorStore(location, embedder.index_name)
    return SQLiteStore(location, embedder.index_name)


def configured_reranker(config: Config | None) -> Reranker | None:
    """The reranker, once its server answers, or None when reranking is off."""
    reranker = build_reranker(config)
    if config and reranker:
        print(check_role(config.role("rerank"), probe=True))
    return reranker


def _trace_store(corpus: Path, args, config: Config | None = None) -> tuple[TraceStore, bool]:
    """Where the traces are, and whether tracing is on."""
    if config is None and Path(args.config).exists():
        config = load_config(args.config)
    config = config or Config({}, {})  # the hash embedder works without a config.yaml
    return TraceStore(Path(args.data_root) / corpus.name / "traces.sqlite", config.keep_traces_days), config.tracing


def open_tracing(corpus: Path, args, config: Config | None = None) -> Tracing:
    """Tracing as config.yaml sets it. Old traces are deleted now, also when tracing is off."""
    store, on = _trace_store(corpus, args, config)
    store.delete_old()
    return Tracing(store if on else None)


def _trace_settings(corpus: Path, args, embedder: Embedder, generator: Generator, min_score: float | None, search: str,
                    run_id: str | None) -> dict:
    """What every question's trace says about the setup. Settings that evals also save have the same names there."""
    settings, role = corpus / "settings.yaml", getattr(generator, "assignment", None)
    return {"corpus": corpus.name, "entry": args.command, "run_id": run_id, "k": args.k, "min_score": min_score, "search": search,
            "embedding_model": embedder.index_name, MODEL: generator.model_name, PROVIDER: role.profile.name if role else None,
            "reasoning_effort": role.reasoning_effort or None if role else None,
            "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12],
            "settings_sha256": file_hash(settings) if settings.exists() else None}


def build_ask(corpus: Path, args, generator: Generator | None, run_id: str | None = None) -> Callable[[str], Answer]:
    """Check the index and the models now, and return a function that answers one question. run_id links the traces of one agent run.

    It opens the index for each question, because SQLite connections cannot be shared between the server's threads.
    """
    live_data = load_live_data(corpus)
    embedder, store_path, config = embedder_and_index(corpus, args)
    min_score = config.role("embed").min_score if config else None  # the hash embedder's scores are on another scale
    community, hybrid = community_ids(corpus), bool(config and config.hybrid)
    shareable, reranker = shareable_ids(corpus), configured_reranker(config)
    open_index(store_path, embedder).close()
    if generator is None:
        config = config or load_config(args.config)
        print(check_role(config.role("generate"), probe=True))
        generator = build_generator(config)
    tracing = open_tracing(corpus, args, config)
    settings = _trace_settings(corpus, args, embedder, generator, min_score, describe_search(hybrid, reranker), run_id)

    def ask(question: str) -> Answer:
        with tracing.question(**settings, question_characters=len(question)) as trace:
            store = open_index(store_path, embedder)
            try:
                answer = answer_question(question, store, embedder, generator, args.k, live_data, min_score, community, hybrid,
                                         shareable, reranker, trace)
            finally:
                store.close()
            trace.finish(answer)
        return replace(answer, trace_id=trace.id)

    return ask


def _serve(corpus: Path, args, generator: Generator | None) -> int:
    ask = build_ask(corpus, args, generator)
    try:
        server = AskServer(ask, args.port)
    except (OSError, OverflowError) as exc:
        print(f"error: cannot use port {args.port}: {exc}", file=sys.stderr)
        return 1
    host = str(server.server_address[0])
    with server:
        print(f"answering questions about {corpus.name} at http://{host}:{server.server_port}/ask "
              "(Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("stopped")
    return 0


def _mcp(corpus: Path, args, generator: Generator | None) -> int:
    tracing = open_tracing(corpus, args)  # deletes old traces now: the documents are only opened when the first question comes
    server = tool_server(corpus, args, generator, tracing)
    server.run()
    return 0


def tool_server(corpus: Path, args, generator: Generator | None, tracing: Tracing | None = None, run_id: str | None = None):
    """The MCP server with every tool this corpus has. The command and the agent both use it. See build_server about tracing."""
    try:
        from app.mcp_server import build_server
    except ImportError as exc:
        raise ConfigError(f"the MCP server and the agent need the optional packages (pip install -e '.[mcp]'), in a virtual "
                          f"environment if another program needs an older mcp: {exc}") from exc
    live_data = load_live_data(corpus)
    message = live_data.message if live_data else "Check the operator's website."
    trains = TrainTimes(load_timetable_source(corpus), Path(args.data_root) / corpus.name / "live", message)
    weather_source = load_weather_source(corpus)
    status_source = load_status_source(corpus)

    def open_documents() -> Callable[[str], Answer]:
        """Called on the first question, so train times work without the index and models."""
        return build_ask(corpus, args, generator, run_id)

    return build_server(trains, open_documents, Weather(weather_source, message) if weather_source else None,
                        TrainStatus(status_source, trains, message) if status_source else None, tracing)


def _agent(corpus: Path, args, generator, ask: Ask) -> int:
    run_id = uuid.uuid4().hex
    server = tool_server(corpus, args, generator, run_id=run_id)  # first, because it says so when the optional packages are missing
    from app import agent_run
    tracing = open_tracing(corpus, args)
    if generator is None:
        config = load_config(args.config)
        for role in ("generate",) if args.embedder == "hash" else ("embed", "generate"):
            require_local(config.role(role))
        print(check_role(config.role("generate"), probe=True))
        generator = build_generator(config)
    return agent_run.run(args.request, corpus, Path(args.data_root) / corpus.name, generator, server, ask, tracing=tracing, run_id=run_id)


def _ask(corpus: Path, args, generator: Generator | None) -> int:
    answer = build_ask(corpus, args, generator)(args.question)
    print()
    if answer.status == LIVE_DATA:
        print(f"Not answered: {answer.text}")
        return 0
    if answer.status == NOT_COVERED:
        print("Not covered: the sources do not answer this question.")
        return 0
    if answer.status != ANSWERED:
        print(f"No supported answer: {answer.problem}.", file=sys.stderr)
        return 1
    print(answer.text)
    if answer.community_note:
        print(f"\nNote: {answer.community_note}")
    print("\nSources:")
    for citation in answer.citations:
        chunk = citation.chunk
        label = f"{COMMUNITY_LABEL}, " if citation.community else ""
        print(f"[{citation.number}] {chunk.title} ({label}retrieved {chunk.retrieved_on}, {chunk.licence})")
        print(f"    {chunk.url}")
        print("    " + shorten(chunk.text, width=200, placeholder=" ..."))
    return 0


def _search(corpus: Path, args) -> int:
    embedder, store_path, config = embedder_and_index(corpus, args)
    reranker = configured_reranker(config)
    store = open_index(store_path, embedder)
    try:
        found = retrieve(args.question, store, embedder, depth(args.k, reranker), hybrid=bool(config and config.hybrid))
        results = rerank(args.question, found, reranker, args.k)
    finally:
        store.close()
    for result in results:
        print(f"{result.rank}. {result.score:.3f}  {result.title} (retrieved {result.retrieved_on})")
        print(f"   {result.url}  chunk {result.chunk_index}")
        print("   " + shorten(result.text, width=300, placeholder=" ..."))
    return 0


def _traces(corpus: Path, args) -> int:
    """Only reads: it does not even delete old traces."""
    store, on = _trace_store(corpus, args)
    if not on:
        print("Tracing is off in the configuration, so new questions are not recorded.")
    if args.guardrails and args.id:
        raise TraceError("--guardrails counts all the traces, so it takes no id")
    if args.guardrails:
        rows, held, total = store.guardrail_counts()
        print(guardrail_text(rows, held, total) if total else f"No traces for {corpus.name} yet, in {store.path}.")
        return 0
    if args.id:
        found, runs = store.find(args.id), store.find_runs(args.id)
        if len(found) + len(runs) > 1:
            raise TraceError(f"{len(found) + len(runs)} ids begin with '{args.id}': give more of the id")
        if runs:
            print(run_text(store.run(runs[0])))
            return 0
        trace = store.read(found[0]) if found else None
        if trace is None and not store.recent(1, (QUESTION, AGENT_RUN, TOOL_CALL))[1]:
            raise TraceError(f"there are no traces for {corpus.name} yet, in {store.path}")
        if trace is None:
            raise TraceError(f"no trace begins with '{args.id}'. It may have been deleted: traces are only kept for a set number of days")
        print(trace_text(trace))
        return 0
    others = store.recent(1, (AGENT_RUN, TOOL_CALL))[1]
    if args.lookups:
        traces, total = store.recent(args.n, (AGENT_RUN, TOOL_CALL))
        print(lookups_text(traces, total) if traces else f"No agent runs or tool calls for {corpus.name} yet, in {store.path}.")
        return 0
    traces, total = store.recent(args.n)
    print(list_text(traces, total) if traces else f"No traces for {corpus.name} yet, in {store.path}. Each question you ask leaves one.")
    if others:
        print(f"\nNot listed: agent runs and tool calls ({others}). Add --lookups to see those instead.")
    return 0


def _audit(corpus: Path, args) -> int:
    """Only reads."""
    trail = AuditTrail(Path(args.data_root) / corpus.name / "audit")
    if not trail.files():
        print(f"No audit records for {corpus.name} yet, in {trail.folder}. The agent leaves one when it asks to save something.")
        return 1 if args.verify else 0
    records = {path: trail.read(path) for path in trail.files()}
    problems = [f"{path}: {problem}" for path in records for problem in trail.verify(path)]
    if args.verify and not any(record["checksum"] == args.verify for found in records.values() for record in found):
        problems.append(f"no record has the checksum {args.verify}: records were removed or rewritten since you noted it")
    for problem in problems:
        print(f"CHANGED  {problem}", file=sys.stderr)
    if args.verify is not None:
        for path, found in records.items():
            print(f"{path}: {len(found)} records, latest checksum {found[-1]['checksum'] if found else 'none'}")
        print("Something was changed: do not rely on these records." if problems else
              "No record was changed. To be able to show later that none was cut off the end, note the latest checksum somewhere else.")
        return 1 if problems else 0
    actions = [action for found in records.values() for action in by_action(found).values()]
    if args.id:
        chosen = [action for action in actions if action[0]["action_id"].startswith(args.id.lower())]
        if len(chosen) != 1:
            raise AuditError(f"{len(chosen) or 'no'} actions begin with '{args.id}'{': give more of the id' if chosen else ''}")
        print(action_text(chosen[0]))
    else:
        print(audit_list_text(actions[::-1][:args.n], len(actions)))
    return 1 if problems else 0


def _ingest(corpus: Path, args) -> int:
    embedder, store_path, config = embedder_and_index(corpus, args)
    chunk_size, chunk_overlap = (config.chunk_size, config.chunk_overlap) if config else (800, 100)
    store = open_index(store_path, embedder, create=True)
    try:
        report = ingest_corpus(corpus, store, embedder, chunk_size, chunk_overlap, args.data_root)
    finally:
        store.close()
    for source_id, count in report.ingested.items():
        print(f"ok      {source_id}: {count} chunks")
    for source_id, reason in report.failed.items():
        print(f"FAILED  {source_id}: {reason}", file=sys.stderr)
    print(f"{report.total_chunks} chunks from {len(report.ingested)} sources into {store_path} "
          f"(embedding model {embedder.model_name})")
    return 1 if report.failed else 0
