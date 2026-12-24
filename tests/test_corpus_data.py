"""Consistency checks over every corpus folder (any top-level <corpus>/sources.yaml)."""
import csv
import datetime
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

from app.golden import load_golden, parse_passages
from app.live_data import load_live_data
from app.sources import load_sources
from evals import gate
from evals.answers import SUPPORT_PROMPT, correctness_prompt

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


@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_golden_passages_match_answerability_and_licences(corpus):
    if not (corpus / "golden.csv").exists():
        pytest.skip("no golden set yet")
    entries = {entry.id: entry for entry in load_sources(corpus / "sources.yaml")}
    for row in load_golden(corpus):
        needed = parse_passages(row["expected_snippet"])
        assert bool(needed) == (row["answerable"] == "yes"), f"golden row {row['id']}"
        named = {part.split(":")[0].strip() for part in row["expected_source"].split(";")}
        for passage in (p for alternatives in needed for p in alternatives):
            assert passage.source_id in named, f"golden row {row['id']} quotes a source it does not name"
            if not entries[passage.source_id].licence_verified:
                assert passage.sha256, f"golden row {row['id']} copies text from {passage.source_id}, whose licence is not verified"


@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_live_data_settings_do_not_refuse_answerable_golden_questions(corpus):
    rules = load_live_data(corpus)
    if rules is None or not (corpus / "golden.csv").exists():
        pytest.skip("no live-data settings or golden set")
    refused = [row["id"] for row in load_golden(corpus) if row["answerable"] == "yes" and rules.matches(row["question"])]
    assert refused == []


def test_the_travel_judge_gets_the_instructions_behind_the_published_scores():
    prompts = correctness_prompt(ROOT / "travel") + SUPPORT_PROMPT
    assert hashlib.sha256(prompts.encode("utf-8")).hexdigest()[:12] == "381b7832c53e", (
        "the judge's instructions for travel changed, so new scores can't be compared with those in the README: "
        "run the answer eval again and record it before changing this hash")


def test_the_notice_for_the_committed_pages_is_up_to_date():
    folder = ROOT / "travel" / "ci"
    assert (folder / gate.NOTICE).read_text(encoding="utf-8") == gate._notice(gate.committed_sources(folder.parent), folder)


def test_the_travel_notice_credits_every_page_the_golden_set_quotes():
    """Quoted text keeps its publisher's licence, so each quoted page needs its credit in travel/NOTICE.md."""
    corpus = ROOT / "travel"
    entries = {entry.id: entry for entry in load_sources(corpus / "sources.yaml")}
    retrieved = {s["id"]: s["retrieved_on"] for s in json.loads((corpus / "snapshot.json").read_text(encoding="utf-8"))["sources"]}
    quoted = Counter(passage.source_id for row in load_golden(corpus) for alternatives in parse_passages(row["expected_snippet"])
                     for passage in alternatives if not passage.sha256)
    expected = {f"| `{i}` | [{entries[i].title}]({entries[i].url}) | {entries[i].publisher} | {entries[i].licence} | {retrieved[i]} | {count} |"
                for i, count in quoted.items()}
    notice = (corpus / "NOTICE.md").read_text(encoding="utf-8")
    listed = {line for line in notice.splitlines() if line.startswith("| `")}
    assert listed == expected, f"travel/NOTICE.md and the quotes in golden.csv differ: {sorted(listed ^ expected)}"
    assert f"quotes {sum(quoted.values())} short passages" in notice


def test_a_python_version_question_is_live_only_next_to_a_date():
    rules = load_live_data(ROOT / "python-docs")
    assert not rules.matches("Which version of Python added pathlib?") and not rules.matches("What changed in that release?")
    assert not rules.matches("Which Python versions have pathlib?") and rules.matches("Which versions are supported today?")
    assert rules.matches("Which version is out today?") and rules.matches("What is the latest version?")


@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_sources_without_reuse_terms_stay_on_this_computer(corpus):
    for entry in load_sources(corpus / "sources.yaml"):
        if entry.licence.startswith(("None stated", "All rights reserved")):
            assert entry.local_only, f"{entry.id} has no licence to reuse it, so mark it local_only"


@pytest.mark.parametrize("corpus", CORPORA, ids=lambda p: p.name)
def test_a_verified_licence_has_its_evidence_and_the_date_it_was_checked(corpus):
    """licence_verified lets a source into the committed pages and the public page, so it must say what was read, and when."""
    for item in yaml.safe_load((corpus / "sources.yaml").read_text(encoding="utf-8"))["sources"]:
        if not item.get("licence_verified"):
            continue
        evidence = str(item.get("licence_evidence") or "").strip()
        assert evidence and not evidence.lower().startswith("not yet checked"), f"{item['id']} is marked licence_verified without licence_evidence"
        assert type(item.get("checked_on")) is datetime.date, f"{item['id']} is marked licence_verified without a checked_on date (YYYY-MM-DD)"


def test_the_licence_document_and_the_travel_manifest_list_the_same_sources():
    """docs/source-licences.md is the record behind licence_verified in travel/sources.yaml. Its table has one row per source."""
    rows = re.findall(r"^\| \[([^\]]+)\]\(([^)]+)\) \|", (ROOT / "docs" / "source-licences.md").read_text(encoding="utf-8"), re.MULTILINE)
    documented = dict(rows)
    assert len(documented) == len(rows), "docs/source-licences.md lists a source twice"
    listed = {entry.id: entry.url for entry in load_sources(ROOT / "travel" / "sources.yaml")}
    assert set(documented) == set(listed), (
        f"only in docs/source-licences.md: {sorted(set(documented) - set(listed))}; only in travel/sources.yaml: {sorted(set(listed) - set(documented))}")
    assert documented == listed, f"a different address in the two files: {sorted(i for i in listed if documented[i] != listed[i])}"
