"""What every eval shares: which golden questions to run, on which data, and how to report a proportion."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from app.golden import load_golden
from app.providers import Reranker
from app.store import Store


class EvalError(Exception):
    """The eval cannot give a trustworthy result."""


def select_rows(corpus_dir: Path, answerable: set[str], include_unverified: bool) -> tuple[list[dict], int]:
    """The golden questions to run, and how many were skipped as unverified. Held-out questions are never returned."""
    rows = [row for row in load_golden(corpus_dir) if row["answerable"] in answerable and row["held_out"] in ("", "no")]
    chosen = [row for row in rows if include_unverified or row["verified"] == "yes"]
    if not chosen:
        kind = " answerable" if answerable == {"yes"} else ""
        raise EvalError(f"no verified{kind} questions in {corpus_dir / 'golden.csv'} "
                        f"({len(rows)} unverified; --include-unverified runs them for debugging)")
    return chosen, len(rows) - len(chosen)


def describe_search(hybrid: bool, reranker: Reranker | None) -> str:
    """How the chunks were found, for the saved results."""
    kind = "hybrid" if hybrid else "vector"
    return f"{kind}, top {reranker.candidates} reranked by {reranker.model_name}" if reranker else kind


def file_hash(path: Path) -> str:
    """Short checksum that does not depend on the platform's line endings."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def check_index(store: Store, manifest: dict) -> None:
    indexed = {source.source_id: source.metadata.get("content_sha256") for source in store.list_sources()}
    expected = {source["id"]: source["sha256"] for source in manifest["sources"]}
    wrong = sorted(key for key in indexed.keys() | expected.keys() if indexed.get(key) != expected.get(key))
    if wrong:
        raise EvalError(f"the index does not match snapshot {manifest['snapshot']}: {', '.join(wrong)}. Run ingest again")


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson interval for a proportion."""
    p, scale = successes / total, 1 + z * z / total
    centre = (p + z * z / (2 * total)) / scale
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / scale
    return max(0.0, centre - margin), min(1.0, centre + margin)


def proportion(successes: int, total: int) -> dict:
    """A count with its interval; no interval when there is nothing to count."""
    return {"count": successes, "total": total, "interval": list(wilson(successes, total)) if total else None}
