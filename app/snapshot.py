"""Snapshot manifest: which exact downloads a result was measured on.

The documents stay git-ignored; <corpus>/snapshot.json holds only their URLs, dates and checksums and is committed.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.fetch import read_meta
from app.sources import corpus_raw_dir, load_sources

FIELDS = ("id", "url", "retrieved_on", "sha256", "bytes")


class SnapshotError(Exception):
    """The downloads are incomplete or do not match the committed manifest."""


def file_hash(path: Path) -> str:
    """Short checksum that does not depend on the platform's line endings."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def build_manifest(corpus_dir: str | Path, data_root: str | Path = "data") -> dict:
    """Describe the current downloads. Hashes the files themselves, so a changed file is not missed."""
    raw_dir = corpus_raw_dir(corpus_dir, data_root)
    sources, missing = [], []
    for entry in load_sources(Path(corpus_dir) / "sources.yaml"):
        meta = read_meta(raw_dir, entry.id)
        if meta is None or not (raw_dir / meta["file"]).exists():
            missing.append(entry.id)
            continue
        body = (raw_dir / meta["file"]).read_bytes()
        sources.append({**{key: meta[key] for key in FIELDS}, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)})
    if missing:
        raise SnapshotError(f"not downloaded: {', '.join(missing)}")
    sources.sort(key=lambda source: source["id"])
    digest = hashlib.sha256("".join(f"{s['id']}:{s['sha256']}\n" for s in sources).encode()).hexdigest()
    return {"snapshot": digest[:12], "sources": sources}


def write_manifest(corpus_dir: str | Path, data_root: str | Path = "data") -> dict:
    manifest = build_manifest(corpus_dir, data_root)
    path = Path(corpus_dir) / "snapshot.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def check_manifest(corpus_dir: str | Path, data_root: str | Path = "data") -> dict:
    """Return the committed manifest if the downloads match it, else raise naming the sources that differ."""
    path = Path(corpus_dir) / "snapshot.json"
    if not path.exists():
        raise SnapshotError(f"{path} not found: run 'python -m app snapshot {Path(corpus_dir).name}' first")
    committed = json.loads(path.read_text(encoding="utf-8"))
    current = build_manifest(corpus_dir, data_root)
    old = {s["id"]: s["sha256"] for s in committed["sources"]}
    new = {s["id"]: s["sha256"] for s in current["sources"]}
    changed = sorted(key for key in old.keys() | new.keys() if old.get(key) != new.get(key))
    if changed:
        raise SnapshotError(f"downloads differ from snapshot {committed['snapshot']}: {', '.join(changed)}")
    return committed
