"""Corpus source manifest: <corpus>/sources.yaml."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

REQUIRED = ("id", "title", "url", "licence")


class SourceError(Exception):
    """The manifest is malformed."""


@dataclass(frozen=True)
class SourceEntry:
    id: str
    title: str
    url: str
    licence: str
    publisher: str = ""
    licence_verified: bool = False
    commit_text: bool = False
    local_only: bool = False  # its text may not be sent to a model on another computer
    community: bool = False  # written by volunteers: when sources disagree, the others win
    notes: str = ""


def load_sources(path: str | Path) -> list[SourceEntry]:
    path = Path(path)
    if not path.exists():
        raise SourceError(f"{path} not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SourceError(f"{path} is not valid YAML: {exc}") from exc
    items = data.get("sources")
    if not isinstance(items, list) or not items:
        raise SourceError(f"{path} has no 'sources' list")
    entries: list[SourceEntry] = []
    seen: set[str] = set()
    for position, item in enumerate(items, start=1):
        missing = [key for key in REQUIRED if not (item or {}).get(key)]
        if missing:
            raise SourceError(f"{path} entry {position} is missing {', '.join(missing)}")
        if item["id"] in seen:
            raise SourceError(f"{path} has a duplicate id '{item['id']}'")
        if not isinstance(item.get("local_only", False), bool):
            raise SourceError(f"{path} entry {position}: local_only must be true or false")
        seen.add(item["id"])
        entries.append(
            SourceEntry(
                id=str(item["id"]),
                title=str(item["title"]),
                url=str(item["url"]),
                licence=str(item["licence"]),
                publisher=str(item.get("publisher", "")),
                licence_verified=bool(item.get("licence_verified", False)),
                commit_text=bool(item.get("commit_text", False)),
                local_only=item.get("local_only", False),
                community=bool(item.get("community", False)),
                notes=str(item.get("notes", "")),
            )
        )
    return entries


def community_ids(corpus_dir: str | Path) -> frozenset[str]:
    """Sources marked community in the manifest. Read when answering, so changing the mark needs no new index."""
    return frozenset(entry.id for entry in load_sources(Path(corpus_dir) / "sources.yaml") if entry.community)


def shareable_ids(corpus_dir: str | Path) -> frozenset[str]:
    """Sources whose text may be sent to a hosted model: every listed one that is not local_only.

    It lists what may leave, not what may not, so a source that is still in the index but no longer in the manifest stays here.
    """
    return frozenset(entry.id for entry in load_sources(Path(corpus_dir) / "sources.yaml") if not entry.local_only)


def corpus_raw_dir(corpus_dir: str | Path, data_root: str | Path = "data") -> Path:
    """Where downloaded documents for a corpus live (git-ignored)."""
    return Path(data_root) / Path(corpus_dir).name / "raw"
