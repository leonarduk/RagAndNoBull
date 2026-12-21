"""Consistency checks over every corpus folder (any top-level <corpus>/sources.yaml)."""
import csv
from pathlib import Path

import pytest

from app.sources import load_sources

ROOT = Path(__file__).resolve().parent.parent
CORPORA = sorted(p.parent for p in ROOT.glob("*/sources.yaml"))


@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_manifest_loads(corpus):
    assert load_sources(corpus / "sources.yaml")


@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_golden_set_references_known_sources(corpus):
    golden = corpus / "golden.csv"
    if not golden.exists():
        pytest.skip("no golden set yet")
    ids = {entry.id for entry in load_sources(corpus / "sources.yaml")}
    rows = list(csv.DictReader(golden.open(encoding="utf-8", newline="")))
    assert len({row["id"] for row in rows}) == len(rows)
    for row in rows:
        if row["expected_source"] == "none":
            continue
        for part in row["expected_source"].split(";"):
            assert part.split(":")[0].strip() in ids, f"golden row {row['id']} cites an unknown source"
