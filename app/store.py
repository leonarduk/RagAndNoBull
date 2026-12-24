"""Vector store interface and the SQLite implementation (exact cosine search with numpy).

The interface is deliberately small so a second implementation (pgvector, Week 2) can pass the
same contract tests: add chunks, top-k search with optional filters, list sources, delete a source.
The embedding model name is stored with the index; opening it with a different model is an error
because vectors from different models cannot be compared.
"""
from __future__ import annotations

import json
import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import Any

import numpy as np

Filters = Mapping[str, Any]  # key -> value, or a list/tuple/set of accepted values; keys are source_id or metadata keys


class StoreError(Exception):
    """The index cannot be opened or read."""


class StoreModelMismatch(StoreError):
    """The index was built with a different embedding model: re-index instead of mixing vectors."""


@dataclass(frozen=True)
class NewChunk:
    source_id: str
    chunk_index: int
    text: str
    embedding: Sequence[float] | np.ndarray
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SearchHit:
    id: int
    source_id: str
    chunk_index: int
    text: str
    metadata: dict
    score: float  # cosine similarity, -1 to 1


@dataclass(frozen=True)
class SourceInfo:
    source_id: str
    chunk_count: int
    metadata: dict  # metadata of the source's first chunk (title, url, licence, retrieval date, ...)


class Store(ABC):
    embedding_model: str

    @abstractmethod
    def add_chunks(self, chunks: Sequence[NewChunk]) -> int:
        """Add chunks and return how many were added. (source_id, chunk_index) must be unique:
        re-adding an existing pair raises ValueError, so delete the source first to re-index it."""

    @abstractmethod
    def search(self, query: Sequence[float] | np.ndarray, k: int = 5, filters: Filters | None = None) -> list[SearchHit]:
        """Top-k chunks by cosine similarity, best first, ties broken by insertion order."""

    @abstractmethod
    def list_sources(self) -> list[SourceInfo]:
        """One entry per source, sorted by source_id."""

    @abstractmethod
    def delete_source(self, source_id: str) -> int:
        """Delete all chunks of a source; return how many were removed (0 if unknown)."""

    @abstractmethod
    def count(self) -> int:
        """Total number of chunks."""

    @abstractmethod
    def close(self) -> None: ...


def _matches(source_id: str, metadata: dict, filters: Filters) -> bool:
    for key, wanted in filters.items():
        actual = source_id if key == "source_id" else metadata.get(key)
        accepted = wanted if isinstance(wanted, (list, tuple, set, frozenset)) else [wanted]
        if actual not in accepted:
            return False
    return True


def _unit(vector: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(vector)
    return vector / norm if norm else vector


def _clear_errors(method):
    """Turns a database error into one that says what to do. Deleting is advised only for a file that is not a sound database."""
    @wraps(method)
    def run(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except sqlite3.DatabaseError as exc:
            damaged = "malformed" in str(exc) or "not a database" in str(exc)
            advice = "The file is damaged: delete it and run ingest again" if damaged else "Check that no other program is using it"
            raise StoreError(f"the index {self._path} failed: {exc}. {advice}") from exc
    return run


class SQLiteStore(Store):
    def __init__(self, path: str | Path, embedding_model: str):
        self.embedding_model, self._path = embedding_model, path
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._dim: int | None = None
        self._db = sqlite3.connect(str(path))
        try:
            self._prepare()
        except StoreError:
            self._db.close()
            raise
        self._cache: tuple[np.ndarray, list[int], list[str], list[dict]] | None = None

    @_clear_errors
    def _prepare(self) -> None:
        self._create_tables()
        stored = self._get_meta("embedding_model")
        if stored is None:
            self._set_meta("embedding_model", self.embedding_model)
        elif stored != self.embedding_model:
            raise StoreModelMismatch(
                f"index was built with embedding model '{stored}', not '{self.embedding_model}': re-index into a new store"
            )
        self._dim = int(self._get_meta("dim")) if self._get_meta("dim") else None

    def _create_tables(self) -> None:
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                text TEXT NOT NULL,
                metadata TEXT NOT NULL,
                embedding BLOB NOT NULL,
                UNIQUE (source_id, chunk_index)
            );
            """
        )

    # ------------------------------------------------------------ meta helpers
    def _get_meta(self, key: str) -> str | None:
        row = self._db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    # ------------------------------------------------------------ interface
    @_clear_errors
    def add_chunks(self, chunks: Sequence[NewChunk]) -> int:
        if not chunks:
            return 0
        vectors = [np.asarray(c.embedding, dtype=np.float32) for c in chunks]
        dim = self._dim if self._dim is not None else vectors[0].shape[0]
        if any(v.ndim != 1 or v.shape[0] != dim for v in vectors):
            raise ValueError(f"embeddings must be 1-D with {dim} dimensions")
        try:
            with self._db:
                self._db.executemany(
                    "INSERT INTO chunks (source_id, chunk_index, text, metadata, embedding) VALUES (?, ?, ?, ?, ?)",
                    [
                        (c.source_id, c.chunk_index, c.text, json.dumps(c.metadata, sort_keys=True), v.tobytes())
                        for c, v in zip(chunks, vectors)
                    ],
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("chunk already exists for this source: delete the source before re-adding it") from exc
        if self._dim is None:
            self._dim = dim
            self._set_meta("dim", str(dim))
        self._cache = None
        return len(chunks)

    def _load(self) -> tuple[np.ndarray, list[int], list[str], list[dict]]:
        if self._cache is None:
            rows = self._db.execute("SELECT id, source_id, metadata, embedding FROM chunks ORDER BY id").fetchall()
            dim = self._dim or 0
            matrix = np.zeros((len(rows), dim), dtype=np.float32)
            for i, row in enumerate(rows):
                matrix[i] = _unit(np.frombuffer(row[3], dtype=np.float32))
            self._cache = (matrix, [r[0] for r in rows], [r[1] for r in rows], [json.loads(r[2]) for r in rows])
        return self._cache

    @_clear_errors
    def search(self, query, k: int = 5, filters: Filters | None = None) -> list[SearchHit]:
        if k <= 0:
            return []
        matrix, ids, sources, metadata = self._load()
        if not len(ids):
            return []
        q = np.asarray(query, dtype=np.float32)
        if q.ndim != 1 or q.shape[0] != matrix.shape[1]:
            raise ValueError(f"query must be 1-D with {matrix.shape[1]} dimensions")
        scores = matrix @ _unit(q)
        if filters:
            keep = np.array([_matches(s, m, filters) for s, m in zip(sources, metadata)], dtype=bool)
            candidates = np.flatnonzero(keep)
        else:
            candidates = np.arange(len(ids))
        if not len(candidates):
            return []
        # Best score first; equal scores keep insertion order (candidates are already in id order).
        order = candidates[np.argsort(-scores[candidates], kind="stable")][:k]
        hits = []
        for position in order:
            row = self._db.execute(
                "SELECT chunk_index, text FROM chunks WHERE id = ?", (ids[position],)
            ).fetchone()
            hits.append(SearchHit(ids[position], sources[position], row[0], row[1], metadata[position], float(scores[position])))
        return hits

    @_clear_errors
    def list_sources(self) -> list[SourceInfo]:
        rows = self._db.execute(
            """
            SELECT c.source_id, n.cnt, c.metadata
            FROM chunks c
            JOIN (SELECT source_id, COUNT(*) AS cnt, MIN(id) AS first_id FROM chunks GROUP BY source_id) n
              ON c.id = n.first_id
            ORDER BY c.source_id
            """
        ).fetchall()
        return [SourceInfo(source_id, count, json.loads(meta)) for source_id, count, meta in rows]

    @_clear_errors
    def delete_source(self, source_id: str) -> int:
        with self._db:
            removed = self._db.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,)).rowcount
        if removed:
            self._cache = None
        return removed

    @_clear_errors
    def count(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]

    def close(self) -> None:
        self._db.close()
