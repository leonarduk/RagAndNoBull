"""The same store in PostgreSQL with the pgvector extension, for an index that several programs or computers share.

It compares the question with every chunk, as the SQLite store does, so both find the same results. pgvector's faster
approximate indexes can miss a match, and a few thousand chunks do not need them.

Each corpus has its own schema (rag_<corpus>), so one database can hold several. Needs: pip install -e '.[pgvector]'
"""
from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np

from app.store import Filters, NewChunk, SearchHit, SourceInfo, Store, StoreError, StoreModelMismatch, _unit


@dataclass(frozen=True)
class PostgresIndex:
    """Where an index is. Printing it never shows the address, which can hold a password."""

    url: str = field(repr=False)
    corpus: str

    def __str__(self) -> str:
        return f"PostgreSQL schema rag_{self.corpus}"

    def exists(self) -> bool:
        psycopg = _driver()
        with _clear_errors(psycopg), psycopg.connect(self.url, connect_timeout=10) as db:
            return db.execute("SELECT to_regnamespace(quote_ident(%s))", (f"rag_{self.corpus}",)).fetchone()[0] is not None


def _driver():
    try:
        import psycopg
    except ImportError as exc:
        raise StoreError("the pgvector store needs an optional package: pip install -e '.[pgvector]'") from exc
    return psycopg


@contextmanager
def _clear_errors(psycopg) -> Iterator[None]:
    try:
        yield
    except psycopg.Error as exc:
        raise StoreError(f"the PostgreSQL index failed: {exc}") from exc


class PgVectorStore(Store):
    def __init__(self, index: PostgresIndex, embedding_model: str):
        self.embedding_model = embedding_model
        self._psycopg = _driver()
        from psycopg import sql

        name = f"rag_{index.corpus}"
        schema = sql.Identifier(name)
        self._sql = lambda text: sql.SQL(text).format(s=schema)
        with self._errors():
            self._db = self._psycopg.connect(index.url, autocommit=True, connect_timeout=10)
        try:
            with self._errors():
                # Someone who may only read can open an index that exists. The tables are made in one transaction, so one means all.
                if self._db.execute("SELECT to_regclass(quote_ident(%s) || '.meta')", (name,)).fetchone()[0] is None:
                    self._create_tables()
                stored = self._get_meta("embedding_model")
            if stored != embedding_model:
                raise StoreModelMismatch(
                    f"index was built with embedding model '{stored}', not '{embedding_model}': re-index into a new store")
        except BaseException:
            self._db.close()
            raise

    def _errors(self):
        return _clear_errors(self._psycopg)

    def _create_tables(self) -> None:
        with self._db.transaction():
            self._lock()  # two programs may start together
            self._db.execute("SET LOCAL client_min_messages = warning")
            try:
                self._db.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
            except self._psycopg.errors.InsufficientPrivilege as exc:
                raise StoreError("this PostgreSQL user may not add the pgvector extension: ask an administrator to run "
                                 "CREATE EXTENSION vector WITH SCHEMA public; in this database, then try again") from exc
            self._db.execute(self._sql("CREATE SCHEMA IF NOT EXISTS {s}"))
            self._db.execute(self._sql("CREATE TABLE IF NOT EXISTS {s}.meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"))
            self._db.execute(self._sql(
                """
                CREATE TABLE IF NOT EXISTS {s}.chunks (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    metadata JSONB NOT NULL,
                    embedding public.vector NOT NULL,  -- length 1, so the inner product is the cosine similarity
                    UNIQUE (source_id, chunk_index)
                )
                """))
            self._db.execute(self._sql("INSERT INTO {s}.meta VALUES ('embedding_model', %s) ON CONFLICT DO NOTHING"),
                             (self.embedding_model,))

    def _lock(self) -> None:
        """One writer at a time, until the transaction ends."""
        self._db.execute("SELECT pg_advisory_xact_lock(hashtext('ragandnobull'))")

    def _get_meta(self, key: str) -> str | None:
        row = self._db.execute(self._sql("SELECT value FROM {s}.meta WHERE key = %s"), (key,)).fetchone()
        return row[0] if row else None

    def add_chunks(self, chunks: Sequence[NewChunk]) -> int:
        if not chunks:
            return 0
        vectors = [np.asarray(c.embedding, dtype=np.float32) for c in chunks]
        with self._errors():
            try:
                with self._db.transaction(), self._db.cursor() as cursor:
                    self._lock()  # so that two first writers cannot save vectors of different lengths
                    dim = int(self._get_meta("dim") or vectors[0].size)
                    if any(v.ndim != 1 or v.shape[0] != dim for v in vectors):
                        raise ValueError(f"embeddings must be 1-D with {dim} dimensions")
                    rows = [(c.source_id, c.chunk_index, c.text, json.dumps(c.metadata), _literal(v))
                            for c, v in zip(chunks, vectors)]
                    cursor.executemany(self._sql("INSERT INTO {s}.chunks (source_id, chunk_index, text, metadata, embedding) "
                                                 "VALUES (%s, %s, %s, %s::jsonb, %s::public.vector)"), rows)
                    cursor.execute(self._sql("INSERT INTO {s}.meta VALUES ('dim', %s) ON CONFLICT DO NOTHING"), (str(dim),))
            except self._psycopg.errors.UniqueViolation as exc:
                raise ValueError("chunk already exists for this source: delete the source before re-adding it") from exc
        return len(chunks)

    def search(self, query, k: int = 5, filters: Filters | None = None) -> list[SearchHit]:
        if k <= 0:
            return []
        q = np.asarray(query, dtype=np.float32)
        with self._errors():
            dim = self._get_meta("dim")
            if dim is None:
                return []
            if q.ndim != 1 or q.shape[0] != int(dim):
                raise ValueError(f"query must be 1-D with {dim} dimensions")
            conditions: list[str] = []
            values: list = []
            for key, wanted in (filters or {}).items():
                accepted = list(wanted) if isinstance(wanted, (list, tuple, set, frozenset)) else [wanted]
                if key == "source_id":
                    conditions.append("source_id = ANY(%s::text[])")
                    values.append(accepted)
                else:  # a missing key counts as null, as it does in the SQLite store
                    conditions.append("COALESCE(metadata -> %s, 'null'::jsonb) = ANY(%s::jsonb[])")
                    values += [key, [json.dumps(value) for value in accepted]]
            where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            # <#> is the negative inner product, because PostgreSQL sorts from low to high.
            rows = self._db.execute(self._sql(
                "SELECT id, source_id, chunk_index, text, metadata, -(embedding OPERATOR(public.<#>) %s::public.vector) AS score "
                f"FROM {{s}}.chunks {where} ORDER BY score DESC, id LIMIT %s"), (_literal(q), *values, k)).fetchall()
        return [SearchHit(row[0], row[1], row[2], row[3], row[4], float(row[5])) for row in rows]

    def list_sources(self) -> list[SourceInfo]:
        with self._errors():
            rows = self._db.execute(self._sql(
                """
                SELECT DISTINCT ON (source_id COLLATE "C") source_id, COUNT(*) OVER (PARTITION BY source_id), metadata
                FROM {s}.chunks ORDER BY source_id COLLATE "C", id
                """)).fetchall()
        return [SourceInfo(*row) for row in rows]

    def delete_source(self, source_id: str) -> int:
        with self._errors():
            return self._db.execute(self._sql("DELETE FROM {s}.chunks WHERE source_id = %s"), (source_id,)).rowcount

    def count(self) -> int:
        with self._errors():
            return self._db.execute(self._sql("SELECT COUNT(*) FROM {s}.chunks")).fetchone()[0]

    def close(self) -> None:
        self._db.close()


def _literal(vector: np.ndarray) -> str:
    """The unit vector in the text form pgvector reads, with every digit of a 32-bit number."""
    return "[" + ",".join(np.format_float_positional(x, trim="-") for x in _unit(vector)) + "]"
