"""Command line: python -m showcase build <corpus> | score <corpus> | serve <corpus>."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml

from app.golden import GoldenError
from app.live_data import LiveDataError
from app.providers import Config, ConfigError, ProviderError, check_role, load_config
from app.rag import RetrievalError
from app.snapshot import SnapshotError
from app.sources import SourceError, corpus_raw_dir
from app.store import StoreError
from evals.common import EvalError
from showcase import release as releases
from showcase.release import Release, ReleaseError
from showcase.scores import measure
from showcase.server import HOST, PageServer
from showcase.service import Models, Service, paid_models
from showcase.spending import Ledger

ERRORS = (ConfigError, ProviderError, SnapshotError, GoldenError, RetrievalError, LiveDataError, SourceError, StoreError,
          EvalError, ReleaseError, yaml.YAMLError)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m showcase", description="The public demo: a page anyone can ask, and what keeps it safe.")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="make a release from the downloaded sources that may be shown, and use it")
    build.add_argument("--downloads", default="data", help="where 'python -m app fetch' put the pages (default data)")
    score = sub.add_parser("score", help="run the free evals on the release in use, for the page to show")
    score.add_argument("--search-only", action="store_true", help="skip the questions that need the answer model")
    serve = sub.add_parser("serve", help="serve the page")
    serve.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8000), help="default 8000, or the PORT variable")
    serve.add_argument("--bind", default=HOST, help=f"the network address to listen on (default {HOST}, this computer only)")
    for command in (build, score, serve):
        command.add_argument("corpus", help="corpus folder, for example travel")
        command.add_argument("--config", default="config.yaml")
        command.add_argument("--root", default="data/showcase", help="where releases, traces and the spending record are kept")
    return parser


def main(argv: list[str] | None = None, models: Models | None = None) -> int:
    args = _parser().parse_args(argv)
    corpus, root = Path(args.corpus), Path(args.root) / Path(args.corpus).name
    try:
        config = load_config(args.config)
        if models is None:
            models, ledger = _start_models(config, root, ("embed",) if args.command == "build" or getattr(args, "search_only", False)
                                           else ("embed", "generate"))
        else:
            ledger = Ledger(root / "spending.sqlite", None, free=True)
        if args.command == "build":
            return _build(corpus, root, config, models, args)
        if args.command == "score":
            return _score(releases.current(root, corpus.name), models, args)
        return _serve(Service(corpus, root, config, models, ledger), args)
    except ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _start_models(config: Config, root: Path, needed: tuple[str, ...]) -> tuple[Models, Ledger]:
    out = paid_models(config, root)
    for role in needed:
        print(check_role(config.role(role), probe=True))
    return out


def _build(corpus: Path, root: Path, config: Config, models: Models, args) -> int:
    release = releases.build(corpus, root, config, models.embedder, releases.copy_pages(corpus_raw_dir(corpus, args.downloads)))
    releases.use(root, release)
    _describe(release)
    return 0


def _describe(release: Release) -> None:
    about = release.read("release.json")
    lost = ", ".join(f"Q{number}" for number in about["questions_lost"]) or "none"
    print(f"release {release.name}: snapshot {about['snapshot']}, {about['sources']} sources, {about['chunks']} chunks\n"
          f"left out: {about['sources_left_out']} sources whose licence does not allow it; questions that needed them: {lost}")


def _score(release: Release, models: Models, args) -> int:
    scores = measure(release, models, args.search_only)
    release.write("scores.json", scores)
    print_scores(scores)
    return 0


def print_scores(scores: dict) -> None:
    print(f"snapshot {scores['snapshot']}, golden set {scores['golden_sha256']}, {scores['embedding_model']}, k {scores['k']}")
    rows = [("every passage found", "search"), ("refused, of those that should be", "refused_when_it_should"),
            ("wrongly refused, of those with an answer", "refused_when_it_should_not"), ("right outcome, answer or refuse", "outcomes")]
    for label, key in rows:
        if key in scores:
            part = scores[key]
            interval = "{:.0%}-{:.0%}".format(*part["interval"]) if part["interval"] else "nothing to count"
            print(f"{label:<42}{part['count']}/{part['total']}  {interval}")
    for key in ("search", "outcomes"):
        missed = [f"Q{number}" for number, passed in scores.get(key, {}).get("passed", {}).items() if not passed]
        if missed:
            print(f"not passed in {key}: {', '.join(missed)}")


def _serve(service: Service, args) -> int:
    if args.bind not in (HOST, "localhost") and not service.serving.hosts:
        raise ConfigError("to be reached from other computers, the server needs the names visitors use: add 'hosts' under "
                          "'showcase' in config.yaml")
    try:
        server = PageServer(service, args.port, args.bind)
    except (OSError, OverflowError) as exc:
        print(f"error: cannot use port {args.port}: {exc}", file=sys.stderr)
        return 1
    with server:
        print(f"the page is at http://{args.bind}:{server.server_port}/ (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("stopped")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    sys.exit(main())
