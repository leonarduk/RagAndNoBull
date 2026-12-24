"""Retrieval check for CI: python -m evals.gate <corpus>. Exits with 1 when search finds fewer passages than it used to.

A CI runner has no downloads, index or embedding model. So <corpus>/ci/ holds the converted text of the sources marked
commit_text, and the vectors the embedding model gave for their chunks and for the questions. Everything else is the
real pipeline: the text is chunked, indexed and searched again on every run, with the settings in config.example.yaml.

The saved vectors never change by themselves, so the same code always gives the same scores and any drop is a real one.
After a change to the chunks, the page text or the questions, vectors are missing and the check stops. Then run --build on
a computer with the embedding model and commit the result. A build never lowers the minimum scores: that is a
separate edit to gate.json, where a reviewer will see it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Collection, Sequence

import numpy as np

from app.documents import read_document
from app.fetch import meta_path, read_meta
from app.golden import GoldenError, Passage, parse_passages
from app.ingest import IngestError, ingest_source
from app.providers import Config, ConfigError, Embedder, ProviderError, build_embedder, load_config
from app.rag import RetrievalError
from app.snapshot import SnapshotError, check_manifest
from app.sources import SourceEntry, SourceError, corpus_raw_dir, load_sources
from app.store import SQLiteStore
from evals.common import EvalError, select_rows
from evals.retrieval import QuestionResult, score_question

CUT_OFFS = (5, 10)
LICENCE_LINKS = {  # what the notice says about each licence; the attribution wording is the one the licence asks for
    "Open Government Licence v3.0": "Contains public sector information licensed under the [Open Government Licence v3.0]"
                                    "(https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).",
    "CC BY 4.0": "The CC BY 4.0 pages are used under the [Creative Commons Attribution 4.0 licence]"
                 "(https://creativecommons.org/licenses/by/4.0/).",
}
VECTORS, GATE, NOTICE = "vectors.npz", "gate.json", "NOTICE.md"


class SavedEmbedder:
    """Looks vectors up instead of calling a model. With `record`, it asks the model and remembers the answers."""

    hosted = False

    def __init__(self, like: Embedder, vectors: dict[str, np.ndarray], record: bool = False):
        self.model_name, self.index_name, self.add_headings = like.model_name, like.index_name, like.add_headings
        self.vectors, self._model = vectors, like if record else None

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        keys = [_key("document", text) for text in texts]
        if self._model:
            self.vectors.update(zip(keys, self._model.embed_documents(texts)))
        return np.stack([self._saved(key) for key in keys])

    def embed_query(self, text: str) -> np.ndarray:
        key = _key("query", text)
        if self._model:
            self.vectors[key] = self._model.embed_query(text)
        return self._saved(key)

    def _saved(self, key: str) -> np.ndarray:
        if key not in self.vectors:
            raise EvalError("a chunk or question has no saved vector, because the chunking, the page text or a question changed. "
                            "Run the check with --build on a computer with the embedding model, and commit the result")
        return self.vectors[key].astype(np.float32)


def _key(kind: str, text: str) -> str:
    return hashlib.sha256(f"{kind}\0{text}".encode("utf-8")).hexdigest()[:32]


def committed_sources(corpus_dir: Path) -> list[SourceEntry]:
    """The sources whose text is committed. Refuses one whose licence does not clearly allow it."""
    entries = [entry for entry in load_sources(corpus_dir / "sources.yaml") if entry.commit_text]
    if not entries:
        raise EvalError(f"no source in {corpus_dir / 'sources.yaml'} is marked commit_text")
    for entry in entries:
        if entry.local_only or not entry.licence_verified:
            raise EvalError(f"{entry.id} is marked commit_text, but it is local_only or its licence is not verified")
        if entry.licence not in LICENCE_LINKS:
            raise EvalError(f"{entry.id} is marked commit_text, but LICENCE_LINKS has no credit line for its licence, '{entry.licence}'")
    return entries


def checked_questions(corpus_dir: Path, committed: Collection[str]) -> list[tuple[dict, list[list[Passage]]]]:
    """The verified questions whose passages are each on at least one committed page, with those passages."""
    questions = []
    for row in select_rows(corpus_dir, {"yes"}, include_unverified=False)[0]:
        needed = [[p for p in alternatives if p.source_id in committed] for alternatives in parse_passages(row["expected_snippet"])]
        if needed and all(needed):
            questions.append((row, needed))
    return questions


def score(corpus_dir: Path, embedder: Embedder, config: Config) -> list[QuestionResult]:
    """Index the committed text in memory and run every development question it can answer."""
    folder, documents, store = corpus_dir / "ci", {}, SQLiteStore(":memory:", embedder.index_name)
    try:
        for entry in committed_sources(corpus_dir):
            meta = read_meta(folder, entry.id)
            if not isinstance(meta, dict) or "file" not in meta:
                raise EvalError(f"{folder} has no usable text for {entry.id}: run the check with --build")
            ingest_source(entry, folder, store, embedder, config.chunk_size, config.chunk_overlap)
            documents[entry.id] = read_document(folder / meta["file"]).text
        results = []
        for row, needed in checked_questions(corpus_dir, documents):
            results.append(score_question(row, needed, documents, store, embedder, max(CUT_OFFS), config.hybrid))
        if not results:
            raise EvalError("no verified question can be answered from the committed text")
        return results
    finally:
        store.close()


def complete(results: Sequence[QuestionResult]) -> dict[str, list[str]]:
    """For each cut-off, the questions with every passage found."""
    return {str(k): [r.id for r in results if r.recall(k) == 1] for k in CUT_OFFS}


def build(corpus_dir: Path, config: Config, model: Embedder, data_root: str | Path = "data",
          drop_questions: bool = False) -> None:
    """Write <corpus>/ci/ again from the downloads. The minimum can rise but not fall, and no question is dropped unless asked."""
    manifest = check_manifest(corpus_dir, data_root)
    entries, folder, raw_dir = committed_sources(corpus_dir), corpus_dir / "ci", corpus_raw_dir(corpus_dir, data_root)
    gate = json.loads((folder / GATE).read_text(encoding="utf-8")) if (folder / GATE).exists() else {}
    dropped = set(gate.get("questions") or []) - {row["id"] for row, _ in checked_questions(corpus_dir, {e.id for e in entries})}
    if dropped and not drop_questions:
        raise EvalError(f"this build would stop checking {', '.join('Q' + i for i in sorted(dropped, key=int))}, which makes the check "
                        "easier to pass. Nothing was written. If that is intended, add --drop-questions")
    folder.mkdir(exist_ok=True)
    wanted = {name for entry in entries for name in (f"{entry.id}.txt", meta_path(folder, entry.id).name)}
    for path in [*folder.glob("*.txt"), *folder.glob("*.meta.json")]:
        if path.name not in wanted:
            path.unlink()
    for entry in entries:
        page = read_meta(raw_dir, entry.id)
        text = read_document(raw_dir / page["file"]).text + "\n"
        _write(folder / f"{entry.id}.txt", text)
        meta = {"id": entry.id, "url": entry.url, "file": f"{entry.id}.txt", "retrieved_on": page["retrieved_on"],
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "page_sha256": page["sha256"]}
        _write(meta_path(folder, entry.id), json.dumps(meta, indent=2) + "\n")
    _write(folder / NOTICE, _notice(entries, folder))
    recorder = SavedEmbedder(model, {}, record=True)
    score(corpus_dir, recorder, config)
    keys = sorted(recorder.vectors)
    np.savez_compressed(folder / VECTORS, keys=np.array(keys), vectors=np.stack([recorder.vectors[k] for k in keys]).astype(np.float16))
    # The first minimum comes from the saved, rounded vectors, because those are what CI will use.
    results = score(corpus_dir, load_vectors(folder, model), config)
    found = complete(results)
    old = gate.get("minimum") or {}
    gate = {"embedding_model": model.index_name, "snapshot": manifest["snapshot"],
            "built_on": dt.datetime.now(dt.timezone.utc).date().isoformat(),
            "questions": [r.id for r in results],
            "minimum": {k: max(len(ids), old.get(k, 0)) for k, ids in found.items()}, "found": found}
    _write(folder / GATE, json.dumps(gate, indent=2) + "\n")


def load_vectors(folder: Path, like: Embedder) -> SavedEmbedder:
    if not (folder / VECTORS).exists():
        raise EvalError(f"{folder / VECTORS} not found: run the check with --build")
    with np.load(folder / VECTORS, allow_pickle=False) as saved:
        return SavedEmbedder(like, dict(zip(saved["keys"].tolist(), saved["vectors"])))


def check(corpus_dir: Path, config: Config) -> tuple[list[str], bool]:
    """Lines to print, and whether search still does as well as the minimum."""
    folder = corpus_dir / "ci"
    if not (folder / GATE).exists():
        raise EvalError(f"{folder / GATE} not found: run the check with --build")
    try:
        gate = json.loads((folder / GATE).read_text(encoding="utf-8"))
        missing = {"embedding_model", "snapshot", "questions"} - set(gate) or {str(k) for k in CUT_OFFS} - (set(gate["minimum"]) & set(gate["found"]))
        if not missing and not (isinstance(gate["questions"], list) and all(
                isinstance(gate["minimum"][str(k)], int) and isinstance(gate["found"][str(k)], list) for k in CUT_OFFS)):
            raise TypeError("questions and found must hold lists, and minimum must hold whole numbers")
    except (ValueError, KeyError, TypeError) as exc:
        raise EvalError(f"{folder / GATE} is damaged: {exc!r}") from exc
    if missing:
        raise EvalError(f"{folder / GATE} is damaged: it has no {', '.join(sorted(missing))}")
    like = build_embedder(config)
    if like.index_name != gate["embedding_model"]:
        raise EvalError(f"the saved vectors are from '{gate['embedding_model']}', not '{like.index_name}': run the check with --build")
    results = score(corpus_dir, load_vectors(folder, like), config)
    found, lines, passed = complete(results), [f"snapshot {gate['snapshot']}, {like.index_name}, {len(results)} questions"], True
    dropped = set(gate["questions"]) - {r.id for r in results}
    if dropped:  # a question that search already missed would otherwise vanish without lowering the count
        passed = False
        lines.append(f"FAILED  no longer checked: {', '.join('Q' + i for i in sorted(dropped, key=int))}. If that is intended, add --build --drop-questions")
    for k, ids in found.items():
        minimum, before = gate["minimum"][k], gate["found"][k]
        good = len(ids) >= minimum
        passed &= good
        lines.append(f"{'ok    ' if good else 'FAILED'}  every passage found in the top {k}: {len(ids)}/{len(results)}, minimum {minimum}")
        for label, changed in (("no longer found", set(before) - set(ids)), ("newly found", set(ids) - set(before))):
            if changed:
                lines.append(f"        {label}: {', '.join('Q' + i for i in sorted(changed, key=int))}")
    return lines, passed


def _notice(entries: Sequence[SourceEntry], folder: Path) -> str:
    lines = ["# Text in this folder", "",
             "The `.txt` files are public pages converted to plain text, for the retrieval check in CI. Layout, images and links "
             "were removed and nothing else was changed. They are not covered by this repository's licence: each keeps its own, "
             "listed here. Copyright stays with each page's owner, and no publisher endorses this project. The live pages may have changed since."]
    lines += [line for name, text in LICENCE_LINKS.items() if any(e.licence == name for e in entries) for line in ("", text)]
    lines += ["", "| File | Page | Publisher | Licence | Retrieved |", "|---|---|---|---|---|"]
    for entry in entries:
        retrieved = read_meta(folder, entry.id)["retrieved_on"]
        lines.append(f"| `{entry.id}.txt` | [{entry.title}]({entry.url}) | {entry.publisher or 'not stated'} | {entry.licence} | {retrieved} |")
    return "\n".join(lines) + "\n"


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.gate", description="Check that search has not got worse.")
    parser.add_argument("corpus", type=Path, help="corpus folder with a ci folder, for example travel")
    parser.add_argument("--build", action="store_true", help="write the ci folder again; needs the downloads and the embedding model")
    parser.add_argument("--drop-questions", action="store_true", help="with --build: accept that a question can no longer be checked")
    parser.add_argument("--config", default="config.example.yaml", help="default: config.example.yaml, which is what CI has")
    parser.add_argument("--data-root", default="data")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        if args.build:
            build(args.corpus, config, build_embedder(config), args.data_root, args.drop_questions)
        lines, passed = check(args.corpus, config)
    except (ConfigError, ProviderError, SnapshotError, GoldenError, IngestError, RetrievalError, SourceError, EvalError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
