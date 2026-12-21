"""Golden set passages: the exact source text that answers each question.

In <corpus>/golden.csv the expected_snippet column holds one line per passage the answer needs. A line may list
alternatives, any one of which is enough, separated by ' || '. Each passage is written as

    source-id: text copied from the converted page (whitespace is ignored when matching)
    source-id: @START-END sha256:HASH    for sources whose text may not be republished

START and END are character offsets into the converted text, and HASH is the start of that slice's SHA-256.
"""
from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from app.documents import read_document
from app.fetch import read_meta
from app.sources import corpus_raw_dir, load_sources

_LOCATION = re.compile(r"@(\d+)-(\d+) sha256:([0-9a-f]{12})")


class GoldenError(Exception):
    """A golden-set passage is malformed or does not match the downloaded page."""


@dataclass(frozen=True)
class Passage:
    source_id: str
    text: str = ""
    start: int = 0
    end: int = 0
    sha256: str = ""

    def span(self, document: str) -> tuple[int, int]:
        """Where the passage is in the converted page. Raises unless it is there exactly once."""
        if self.sha256:
            if passage_hash(document[self.start : self.end]) != self.sha256:
                raise GoldenError(f"{self.source_id}: the text at {self.start}-{self.end} has changed")
            return self.start, self.end
        pattern = r"\s+".join(re.escape(word) for word in self.text.split())
        found = [match.span() for match in re.finditer(pattern, document)]
        if len(found) != 1:
            raise GoldenError(f"{self.source_id}: found {len(found)} times, expected once: {self.text[:80]!r}")
        return found[0]


def passage_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def parse_passages(cell: str) -> list[list[Passage]]:
    """Every inner list is one needed passage, given as its accepted alternatives."""
    return [[_parse(item) for item in line.split(" || ")] for line in cell.splitlines() if line.strip()]


def _parse(item: str) -> Passage:
    source_id, separator, text = item.strip().partition(": ")
    text = text.strip()
    if not separator or not text or " " in source_id:
        raise GoldenError(f"expected 'source-id: passage', got {item[:80]!r}")
    if text.startswith("@"):
        location = _LOCATION.fullmatch(text)
        if not location or int(location[1]) >= int(location[2]):
            raise GoldenError(f"{source_id}: malformed location {text!r}")
        return Passage(source_id, start=int(location[1]), end=int(location[2]), sha256=location[3])
    return Passage(source_id, text)


def load_golden(corpus_dir: str | Path) -> list[dict]:
    with (Path(corpus_dir) / "golden.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def review_sheet(corpus_dir: str | Path, data_root: str | Path = "data") -> tuple[str, list[str]]:
    """Check every passage against the downloads. Returns a sheet for checking answers by hand, and the problems.

    The sheet can quote sources that may not be republished, so it belongs in the git-ignored data folder.
    """
    raw_dir = corpus_raw_dir(corpus_dir, data_root)
    entries = {entry.id: entry for entry in load_sources(Path(corpus_dir) / "sources.yaml")}
    documents: dict[str, str] = {}
    problems: list[str] = []
    out = ["# Golden set check", "", "Generated from the downloaded pages. Do not commit: it may quote restricted sources.", ""]
    for row in load_golden(corpus_dir):
        out += [f"## Q{row['id']}. {row['question']}", "",
                f"Answerable: {row['answerable']}. Verified: {row['verified']}.", "",
                f"**Expected answer:** {row['expected_answer_notes']}", ""]
        for number, alternatives in enumerate(parse_passages(row.get("expected_snippet") or ""), start=1):
            for position, passage in enumerate(alternatives):
                label = "or" if position else f"Passage {number}"
                try:
                    entry = entries[passage.source_id]
                    if entry.id not in documents:
                        meta = read_meta(raw_dir, entry.id)
                        if meta is None:
                            raise GoldenError(f"{entry.id}: not downloaded, run fetch first")
                        documents[entry.id] = read_document(raw_dir / meta["file"]).text
                    start, end = passage.span(documents[entry.id])
                except KeyError:
                    problems.append(f"Q{row['id']}: unknown source {passage.source_id}")
                    continue
                except GoldenError as exc:
                    problems.append(f"Q{row['id']}: {exc}")
                    continue
                quote = documents[entry.id][start:end].strip().replace("\n", "\n> ")
                out += [f"**{label}**, [{entry.title}]({entry.url}):", "", f"> {quote}", ""]
    return "\n".join(out) + "\n", problems
