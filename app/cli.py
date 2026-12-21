"""Command line: python -m app fetch <corpus> | snapshot <corpus> | golden <corpus> | ingest <corpus> | search <corpus> <question>."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from textwrap import shorten

from app.fetch import FetchError, Opener, fetch_source
from app.golden import GoldenError, review_sheet
from app.ingest import ingest_corpus
from app.providers import Config, ConfigError, Embedder, HashEmbedder, ProviderError, build_embedder, check_role, load_config
from app.snapshot import SnapshotError, check_manifest, write_manifest
from app.rag import RetrievalError, retrieve
from app.sources import corpus_raw_dir, load_sources
from app.store import SQLiteStore, StoreModelMismatch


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
    return parser


def main(argv: list[str] | None = None, opener: Opener | None = None) -> int:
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
        return _ingest(corpus, args)
    except (ConfigError, ProviderError, FetchError, SnapshotError, GoldenError, RetrievalError, StoreModelMismatch) as exc:
        print(f"error: {exc}", file=sys.stderr)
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


def _embedder_and_index(corpus: Path, args) -> tuple[Embedder, Path, Config | None]:
    """The embedder chosen on the command line and the index file that belongs to it."""
    if args.embedder == "hash":
        print("embedder: offline hash embedder (dry run)")
        return HashEmbedder(), Path(args.data_root) / corpus.name / "index-hash.sqlite", None
    config = load_config(args.config)
    print(check_role(config.role("embed"), probe=True))
    return build_embedder(config), Path(config.store_path.format(corpus=corpus.name)), config


def _search(corpus: Path, args) -> int:
    embedder, store_path, _ = _embedder_and_index(corpus, args)
    if not store_path.exists():
        raise RetrievalError(f"{store_path} not found: run ingest first")
    store = SQLiteStore(store_path, embedder.index_name)
    try:
        results = retrieve(args.question, store, embedder, args.k)
    finally:
        store.close()
    for result in results:
        print(f"{result.rank}. {result.score:.3f}  {result.title} (retrieved {result.retrieved_on})")
        print(f"   {result.url}  chunk {result.chunk_index}")
        print("   " + shorten(result.text, width=300, placeholder=" ..."))
    return 0


def _ingest(corpus: Path, args) -> int:
    embedder, store_path, config = _embedder_and_index(corpus, args)
    chunk_size, chunk_overlap = (config.chunk_size, config.chunk_overlap) if config else (800, 100)
    store = SQLiteStore(store_path, embedder.index_name)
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
