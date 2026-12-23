"""Ingestion pipeline: downloaded document -> text -> chunks -> embeddings -> store."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from app.chunking import chunk_text
from app.documents import read_document
from app.fetch import read_meta
from app.providers import Embedder, is_hosted
from app.sources import SourceEntry, corpus_raw_dir, load_sources
from app.store import NewChunk, Store


class IngestError(Exception):
    """A source could not be ingested."""


@dataclass
class IngestReport:
    ingested: dict[str, int] = field(default_factory=dict)  # source_id -> chunks stored
    failed: dict[str, str] = field(default_factory=dict)  # source_id -> reason

    @property
    def total_chunks(self) -> int:
        return sum(self.ingested.values())


_HEADING = re.compile(r"^(#{1,6}) (.+)$", re.MULTILINE)


def heading_path(text: str, position: int) -> list[str]:
    """The headings a position sits under, outermost first. A heading that starts at the position is left out."""
    path: list[tuple[int, str]] = []
    for match in _HEADING.finditer(text):
        if match.start() > position:
            break
        level = len(match[1])
        path = [item for item in path if item[0] < level]
        if match.start() < position:
            path.append((level, match[2]))
    return [heading for _, heading in path]


def ingest_source(
    entry: SourceEntry,
    raw_dir: str | Path,
    store: Store,
    embedder: Embedder,
    chunk_size: int = 800,
    chunk_overlap: int = 100,
) -> int:
    """Index one downloaded source, replacing any earlier chunks for it. Returns the chunk count.

    Embedding happens before the old chunks are deleted, so a failed run leaves the index unchanged.
    """
    if entry.local_only and is_hosted(embedder):
        raise IngestError("marked local_only, so its text is not sent to a hosted embedding model: use a local one")
    raw_dir = Path(raw_dir)
    meta = read_meta(raw_dir, entry.id)
    if meta is None:
        raise IngestError("not downloaded yet: run fetch first")
    try:
        document = read_document(raw_dir / meta["file"])
    except Exception as exc:  # a PDF library can raise almost anything on a damaged file
        raise IngestError(f"cannot read {meta['file']}: {exc}") from exc
    chunks = chunk_text(document.text, chunk_size, chunk_overlap)
    if not chunks:
        raise IngestError("no text extracted (empty page, or content loaded by scripts)")
    texts = [chunk.text for chunk in chunks]
    if getattr(embedder, "add_headings", False):  # only the vectors change: the stored text stays as it is on the page
        texts = [" > ".join([entry.title, *heading_path(document.text, chunk.start)]) + "\n\n" + chunk.text for chunk in chunks]
    vectors = embedder.embed_documents(texts)
    if len(vectors) != len(chunks):
        raise IngestError(f"embedder returned {len(vectors)} vectors for {len(chunks)} chunks")
    common = {
        "title": entry.title,
        "url": entry.url,
        "licence": entry.licence,
        "licence_verified": entry.licence_verified,
        "retrieved_on": meta["retrieved_on"],
        "content_sha256": meta["sha256"],
    }
    new_chunks = [
        NewChunk(entry.id, chunk.index, chunk.text, vector, {**common, "start": chunk.start, "end": chunk.end})
        for chunk, vector in zip(chunks, vectors)
    ]
    store.delete_source(entry.id)
    return store.add_chunks(new_chunks)


def ingest_corpus(
    corpus_dir: str | Path,
    store: Store,
    embedder: Embedder,
    chunk_size: int = 800,
    chunk_overlap: int = 100,
    data_root: str | Path = "data",
) -> IngestReport:
    """Index every source in <corpus_dir>/sources.yaml. A failing source is reported, not fatal."""
    report = IngestReport()
    raw_dir = corpus_raw_dir(corpus_dir, data_root)
    for entry in load_sources(Path(corpus_dir) / "sources.yaml"):
        try:
            report.ingested[entry.id] = ingest_source(entry, raw_dir, store, embedder, chunk_size, chunk_overlap)
        except IngestError as exc:
            report.failed[entry.id] = str(exc)
    return report
