"""Keeping the page healthy: download the sources again, repeat the evals, and raise an alert when quality drops.

A run compares each golden question with a baseline that somebody chose. It raises an alert when more questions got
worse than better by at least the number set in <corpus>/showcase.yaml, and also when it could not finish: a check
that did not run says nothing about quality. A new download only goes on the page when its run is clean.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

from app.documents import read_document
from app.fetch import FetchError, Opener, _urllib_opener, fetch_source, read_meta
from app.providers import Config
from app.sources import SourceEntry, corpus_raw_dir
from showcase import release as releases
from showcase.release import GetPages, Release, ReleaseError, write_json
from showcase.scores import measure
from showcase.service import Models
from showcase.settings import Page

PARTS = {"search": "every passage found", "outcomes": "right outcome, answer or refuse"}


def baseline_path(corpus_dir: Path) -> Path:
    return corpus_dir / "showcase-baseline.json"


def read_baseline(corpus_dir: Path) -> dict:
    path = baseline_path(corpus_dir)
    if not path.exists():
        raise ReleaseError(f"{path} not found: when the scores are good, run 'python -m showcase baseline {corpus_dir.name}'")
    return json.loads(path.read_text(encoding="utf-8"))


def set_baseline(corpus_dir: Path, scores: dict | None) -> Path:
    if not scores or not set(PARTS) <= set(scores):
        raise ReleaseError(f"the release in use has no full scores: run 'python -m showcase score {corpus_dir.name}' first")
    write_json(baseline_path(corpus_dir), scores)
    return baseline_path(corpus_dir)


def compare(baseline: dict, scores: dict, alert_at: dict[str, int]) -> tuple[list[str], list[str]]:
    """(problems, notes). A problem raises the alert; a note is a change too small for that."""
    problems, notes = [], []
    for part, label in PARTS.items():
        if part not in scores:
            continue
        for key in ("k", "embedding_model", *(("generation_model",) if part == "outcomes" else ())):
            if baseline.get(key) != scores.get(key):
                problems.append(f"{label}: cannot compare, because {key} was {baseline.get(key)} and is now {scores.get(key)}. "
                                "If that was meant, set a new baseline")
                break
        else:
            old, new = baseline[part]["passed"], scores[part]["passed"]
            if old.keys() != new.keys():
                problems.append(f"{label}: cannot compare, because the questions changed ({_names(old.keys() ^ new.keys())}). Set a new baseline")
                continue
            worse, better = [i for i in old if old[i] and not new[i]], [i for i in old if new[i] and not old[i]]
            if worse or better:
                text = (f"{label}: {sum(new.values())} of {len(new)}, from {sum(old.values())}. Worse: {_names(worse)}. Better: {_names(better)}")
                (problems if len(worse) - len(better) >= alert_at[part] else notes).append(text)
    return problems, notes


def check(corpus_dir: Path, root: Path, page: Page, models: Models, search_only: bool = False) -> tuple[list[str], list[str]]:
    """Run the evals again on the release in use. This finds changes in the models and the code, not in the sources."""
    baseline, release = read_baseline(corpus_dir), releases.current(root, corpus_dir.name)
    scores = measure(release, models, search_only)
    if not search_only:  # also when they are worse: the page says that it shows the latest results
        release.write("scores.json", scores)
    return compare(baseline, scores, page.alert_when_worse_by)


def refresh(corpus_dir: Path, root: Path, page: Page, config: Config, models: Models, opener: Opener | None = None,
            search_only: bool = False) -> tuple[list[str], list[str]]:
    """Download the sources, test the result beside the release in use, and switch to it if nothing got worse. A test of search alone never switches."""
    baseline = read_baseline(corpus_dir)
    new = releases.build(corpus_dir, root, config, models.embedder, download(opener))
    try:
        notes = [f"the text changed, so read it and check the expected answers that use it: {', '.join(changed)}"
                 ] if (changed := changed_sources(root, new)) else []
        scores = measure(new, models, search_only)
        new.write("scores.json", scores)
        problems, smaller = compare(baseline, scores, page.alert_when_worse_by)
    except BaseException:
        shutil.rmtree(new.folder, ignore_errors=True)
        raise
    if problems or search_only:
        shutil.rmtree(new.folder, ignore_errors=True)
    if problems:
        return [*problems, "the new pages were not put on the site: it still uses the earlier ones"], notes + smaller
    if search_only:  # nobody knows yet how the model answers from these pages
        return [], [*notes, *smaller, "only search was tested, so the new pages were not put on the site"]
    releases.use(root, new)
    return [], [*notes, *smaller, f"now using release {new.name}"]


def download(opener: Opener | None = None) -> GetPages:
    def get(entries: list[SourceEntry], raw_dir: Path) -> None:
        for entry in entries:
            fetch_source(entry, raw_dir, opener=opener)
    return get


def changed_sources(root: Path, new: Release) -> list[str]:
    """Sources with lines that were not there before, or are gone, and how many, then the sources taken out. The order does not count, because some
    pages shuffle their links. The files nearly always differ, because pages hold codes that change every time."""
    try:
        old = releases.current(root, new.corpus)
    except ReleaseError:
        return []
    counts = {source: len(_lines(old, source) ^ _lines(new, source)) for source in _ids(new)}
    return [f"{source} ({count} line{'' if count == 1 else 's'})" for source, count in counts.items() if count] + [
        f"{source} (removed)" for source in _ids(old) if source not in counts]


def _ids(release: Release) -> list[str]:
    manifest = json.loads((release.corpus_dir / "snapshot.json").read_text(encoding="utf-8"))
    return [source["id"] for source in manifest["sources"]]


def _lines(release: Release, source: str) -> set[str]:
    raw_dir = corpus_raw_dir(release.corpus_dir, release.data_root)
    meta = read_meta(raw_dir, source)
    return set(read_document(raw_dir / meta["file"]).text.splitlines()) if meta else set()


def record(root: Path, kind: str, problems: list[str], notes: list[str], now: dt.datetime | None = None) -> None:
    """The page shows visitors only the date and whether a problem was found."""
    now = now or dt.datetime.now(dt.timezone.utc)
    write_json(root / "health.json", {"checked_at": now.isoformat(timespec="seconds"), "kind": kind, "ok": not problems,
                                      "problems": problems, "notes": notes})


def watch(url: str, days: int, opener: Opener | None = None, now: dt.datetime | None = None) -> list[str]:
    """Ask the page itself, from somewhere else. This also notices a page that is down, or checks that stopped running."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if not url.startswith(("https://", "http://")):
        return [f"not a web address: {url}"]
    try:
        about = json.loads((opener or _urllib_opener)(url.rstrip("/") + "/about")[0])
        is_open = about["open"]
        last = about["check"] and (about["check"]["ok"], now - dt.datetime.fromisoformat(about["check"]["on"]))
    except (FetchError, ValueError, KeyError, TypeError) as exc:
        return [f"the page did not say how it is: {type(exc).__name__}: {exc}"]
    if not last:
        return ["the page has never been checked"]
    ok, age = last
    return [*([] if ok else ["the last check found a problem: its server has the details in health.json"]),
            *([f"the last check was {age.days} days ago, so checks have stopped running"] if age > dt.timedelta(days=days) else []),
            *([] if is_open else ["the page is closed: the spending cap was reached"])]


def _names(ids) -> str:
    return ", ".join(f"Q{i}" for i in sorted(ids, key=lambda i: (len(i), i))) or "none"
