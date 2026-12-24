"""Releases: the smaller corpus that a public server may hold, built from a full one.

Only sources with a verified licence are used, and never one marked local_only. The files of the others are not copied
or opened. Golden questions that need a left-out source go too, and so do all held-out questions, so that a server
cannot leak or run them.

Each release is a folder of its own holding the pages, the index and the scores measured on them, so they cannot get
out of step. A small file names the one in use. A new release takes over by changing that name.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import shutil
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.fetch import read_meta
from app.golden import load_golden, parse_passages, review_sheet
from app.ingest import ingest_corpus
from app.providers import Config, Embedder
from app.snapshot import write_manifest
from app.sources import SourceEntry, corpus_raw_dir, load_sources
from app.store import SQLiteStore

GetPages = Callable[[list[SourceEntry], Path], None]  # puts each source's page and its details in the folder


class ReleaseError(Exception):
    """There is no release, or a new one is not fit to use."""


@dataclass(frozen=True)
class Release:
    folder: Path
    corpus: str

    @property
    def name(self) -> str:
        return self.folder.name

    @property
    def corpus_dir(self) -> Path:
        return self.folder / "corpus" / self.corpus

    @property
    def data_root(self) -> Path:
        return self.folder / "data"

    @property
    def index(self) -> Path:
        return self.folder / "index.sqlite"

    def read(self, name: str) -> dict | None:
        path = self.folder / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def write(self, name: str, data: dict) -> None:
        write_json(self.folder / name, data)


def write_json(path: Path, data: dict) -> None:
    """All of it or nothing, because the server may be reading the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(draft, path)


def current(root: Path, corpus: str) -> Release:
    try:
        name = json.loads((root / "current.json").read_text(encoding="utf-8"))["release"]
    except FileNotFoundError:
        raise ReleaseError(f"there is no release in {root}: run 'python -m showcase build {corpus}' first") from None
    return Release(root / "releases" / name, corpus)


def use(root: Path, release: Release, keep: int = 3) -> None:
    """Make this release the one in use, and delete all but the newest few. A question that is being answered has already
    opened its index, and the release it uses is among those kept."""
    write_json(root / "current.json", {"release": release.name})
    others = sorted((path for path in (root / "releases").iterdir() if path.name != release.name), key=lambda path: path.stat().st_mtime)
    for path in others[: max(0, len(others) - keep + 1)]:
        shutil.rmtree(path, ignore_errors=True)  # a file still in use on Windows goes next time


def public_sources(corpus_dir: Path) -> list[SourceEntry]:
    return [entry for entry in load_sources(corpus_dir / "sources.yaml") if entry.licence_verified and not entry.local_only]


def public_golden(rows: list[dict], sources: Collection[str]) -> tuple[list[dict], list[str]]:
    """The questions the smaller corpus can be scored on, and the ids of those that lost a page they need."""
    kept, lost = [], []
    for row in rows:
        if row["held_out"] not in ("", "no"):
            continue
        lines = []
        for line, alternatives in zip((line for line in row["expected_snippet"].splitlines() if line.strip()),
                                      parse_passages(row["expected_snippet"])):
            usable = [text for text, passage in zip(line.split(" || "), alternatives) if passage.source_id in sources]
            lines.append(" || ".join(usable))
        if all(lines):
            kept.append({**row, "expected_snippet": "\n".join(lines)})
        else:
            lost.append(row["id"])
    return kept, lost


def build(corpus_dir: Path, root: Path, config: Config, embedder: Embedder, get_pages: GetPages,
          now: dt.datetime | None = None) -> Release:
    """A new release, checked but not yet in use. A page that is missing or no longer holds a golden passage is an error."""
    entries = public_sources(corpus_dir)
    if not entries:
        raise ReleaseError(f"no source in {corpus_dir / 'sources.yaml'} has a verified licence")
    ids = {entry.id for entry in entries}
    now = now or dt.datetime.now(dt.UTC)
    release = Release(root / "releases" / f"{now:%Y%m%dT%H%M%S%fZ}", corpus_dir.name)
    release.corpus_dir.mkdir(parents=True)
    try:
        _write_corpus(corpus_dir, release, ids)
        get_pages(entries, corpus_raw_dir(release.corpus_dir, release.data_root))
        manifest = write_manifest(release.corpus_dir, release.data_root)
        problems = review_sheet(release.corpus_dir, release.data_root)[1]
        if problems:
            raise ReleaseError("golden passages are no longer on their pages: " + "; ".join(problems))
        store = SQLiteStore(release.index, embedder.index_name)
        try:
            report = ingest_corpus(release.corpus_dir, store, embedder, config.chunk_size, config.chunk_overlap, release.data_root)
        finally:
            store.close()
        if report.failed:
            raise ReleaseError("not indexed: " + "; ".join(f"{key}: {why}" for key, why in report.failed.items()))
    except BaseException:
        shutil.rmtree(release.folder, ignore_errors=True)
        raise
    about = release.read("release.json")
    release.write("release.json", {**about, "snapshot": manifest["snapshot"], "chunks": report.total_chunks,
                                   "built_at": now.isoformat(timespec="seconds")})
    return release


def _write_corpus(corpus_dir: Path, release: Release, ids: set[str]) -> None:
    listed = yaml.safe_load((corpus_dir / "sources.yaml").read_text(encoding="utf-8"))["sources"]
    (release.corpus_dir / "sources.yaml").write_text(
        yaml.safe_dump({"sources": [item for item in listed if item["id"] in ids]}, sort_keys=False, allow_unicode=True), encoding="utf-8")
    if (corpus_dir / "settings.yaml").exists():
        shutil.copyfile(corpus_dir / "settings.yaml", release.corpus_dir / "settings.yaml")
    rows = load_golden(corpus_dir)
    kept, lost = public_golden(rows, ids)
    with (release.corpus_dir / "golden.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(kept)
    release.write("release.json", {"sources": len(ids), "sources_left_out": len(listed) - len(ids), "questions_lost": lost})


def copy_pages(downloads: Path) -> GetPages:
    """Take the pages that were downloaded before, so that scores can be compared with earlier ones."""
    def get(entries: list[SourceEntry], raw_dir: Path) -> None:
        raw_dir.mkdir(parents=True, exist_ok=True)
        for entry in entries:
            meta = read_meta(downloads, entry.id)
            if meta is None:
                raise ReleaseError(f"{entry.id} is not downloaded: run 'python -m app fetch' first")
            for name in (meta["file"], f"{entry.id}.meta.json"):
                shutil.copyfile(downloads / name, raw_dir / name)
    return get
