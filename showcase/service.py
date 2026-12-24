"""What the public page's server does with a question, and what it says about itself."""
from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from app.answer import SYSTEM_PROMPT, Answer, answer_question
from app.api import answer_json
from app.fetch import read_meta
from app.live_data import load_live_data
from app.providers import (
    Config,
    ConfigError,
    Embedder,
    Generator,
    Reranker,
    Transport,
    _urllib_transport,
    build_embedder,
    build_generator,
    build_reranker,
    is_hosted,
)
from app.rag import RetrievalError, describe_search
from app.snapshot import file_hash
from app.sources import community_ids, corpus_raw_dir, load_sources, shareable_ids
from app.store import SQLiteStore
from app.trace import MODEL, PROVIDER, TraceError, TraceStore, Tracing
from showcase.evidence import explain, track_record
from showcase.release import Release, current
from showcase.settings import Credit, Page, Serving, load_page, load_serving, prices_for
from showcase.spending import Ledger, metered

K = 10  # chunks the model may use, as in the ask command


@dataclass(frozen=True)
class Models:
    embedder: Embedder
    generator: Generator
    min_score: float | None = None
    hybrid: bool = False
    reranker: Reranker | None = None

    @property
    def search(self) -> str:
        return describe_search(self.hybrid, self.reranker)


def paid_models(config: Config, root: Path, transport: Transport = _urllib_transport) -> tuple[Models, Ledger]:
    """The configured models, with every call going through the spending cap."""
    roles, spending = [config.role("embed"), config.role("generate")], load_serving(config).spending
    prices = prices_for(roles, spending)
    free = not any(price.input or price.output for price in prices.values())
    ledger = Ledger(root / "spending.sqlite", spending.monthly_cap, free=free)
    pay = metered(transport, ledger, prices, spending)
    models = Models(build_embedder(config, transport=pay), build_generator(config, transport=pay), config.role("embed").min_score,
                    config.hybrid, build_reranker(config))
    return models, ledger


class Service:
    def __init__(self, corpus_dir: Path, root: Path, config: Config, models: Models, ledger: Ledger):
        self.root, self.models, self.ledger = root, models, ledger
        self.corpus = corpus_dir.name
        self.page: Page = load_page(corpus_dir)
        self.serving: Serving = load_serving(config)
        self.keep_days = config.keep_traces_days
        self.traces = TraceStore(root / "traces.sqlite", config.keep_traces_days)
        self.traces.delete_old()
        if not config.tracing:
            raise ConfigError("the public page explains each answer from its trace: set 'tracing: enabled' to true in config.yaml")
        self.tracing = Tracing(self.traces)
        self._check(current(root, self.corpus))

    def _check(self, release: Release) -> None:
        """A licence without a credit line would put a page on show without the credit its publisher asks for."""
        missing = {entry.licence for entry in load_sources(release.corpus_dir / "sources.yaml")} - set(self.page.credits)
        if missing:
            raise ConfigError(f"showcase.yaml has no credit for: {', '.join(sorted(missing))}")
        self._open(release).close()

    def _open(self, release: Release) -> SQLiteStore:
        if not release.index.exists():
            raise RetrievalError(f"{release.index} not found: build a release again")
        return SQLiteStore(release.index, self.models.embedder.index_name)

    def ask(self, question: str) -> Answer:
        """Reads the name of the release each time, so a new one takes over without a restart."""
        release, models = current(self.root, self.corpus), self.models
        with self.tracing.question(**self._setup(release), question_characters=len(question)) as trace:
            store = self._open(release)
            try:
                answer = answer_question(question, store, models.embedder, models.generator, K, load_live_data(release.corpus_dir),
                                         models.min_score, community_ids(release.corpus_dir), models.hybrid,
                                         shareable_ids(release.corpus_dir), models.reranker, trace)
            finally:
                store.close()
            trace.finish(answer)
        return replace(answer, trace_id=trace.id)

    def _setup(self, release: Release) -> dict:
        """What each trace says about the setup, under the names that the other commands use."""
        models, settings = self.models, release.corpus_dir / "settings.yaml"
        role = getattr(models.generator, "assignment", None)
        return {"corpus": self.corpus, "entry": "showcase", "k": K, "min_score": models.min_score, "search": models.search,
                "embedding_model": models.embedder.index_name, MODEL: models.generator.model_name,
                PROVIDER: role.profile.name if role else None, "reasoning_effort": role.reasoning_effort or None if role else None,
                "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12],
                "settings_sha256": file_hash(settings) if settings.exists() else None}

    def is_open(self) -> bool:
        return self.ledger.is_open()

    def reply(self, answer: Answer) -> dict:
        """What the page is sent: the API's reply, the credit that each source's licence asks for, and how it came about."""
        body = answer_json(answer)
        for source in body["sources"]:
            source.update(self._credit(source["licence"], source["url"]))
        body["notes"] = sorted({note for source in body["sources"] if (note := self.page.credits[source["licence"]].answer_note)})
        body["evidence"] = self._evidence(answer)
        body["track_record"] = track_record(answer.status, current(self.root, self.corpus).read("scores.json"))
        return body

    def _evidence(self, answer: Answer) -> dict | None:
        """A trace that cannot be saved or read must not cost the visitor the answer."""
        try:
            return explain(self.traces.read(answer.trace_id), answer.chunks, self._credit)
        except (TraceError, LookupError, TypeError, ValueError, AttributeError) as exc:
            print(f"warning: no explanation for this answer: {type(exc).__name__}", file=sys.stderr)
            return None

    def _credit(self, licence: str, url: str) -> dict:
        credit: Credit = self.page.credits[licence]
        return {"credit": credit.text, "licence_url": credit.licence_url, "history_url": credit.history_url.replace("{url}", url) or None}

    def about(self) -> dict:
        release = current(self.root, self.corpus)
        details, raw_dir = release.read("release.json"), corpus_raw_dir(release.corpus_dir, release.data_root)
        limits = self.serving.limits
        return {
            "title": self.page.title, "intro": self.page.intro, "advice": self.page.advice, "examples": list(self.page.examples),
            "privacy": self._privacy(), "open": self.is_open(), "model": self.models.generator.model_name,
            "limits": {"characters": limits.question_characters, "hour": limits.questions_per_hour, "day": limits.questions_per_day},
            "sources": [{"title": entry.title, "url": entry.url, "publisher": entry.publisher, "licence": entry.licence,
                         "community": entry.community, "retrieved_on": read_meta(raw_dir, entry.id)["retrieved_on"],
                         **self._credit(entry.licence, entry.url)} for entry in load_sources(release.corpus_dir / "sources.yaml")],
            "check": self._last_check(), "sources_left_out": details["sources_left_out"], "scores": release.read("scores.json"),
        }

    def _last_check(self) -> dict | None:
        """Only the date and the result: the details name golden questions and failures."""
        path = self.root / "health.json"
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
            return {"on": found["checked_at"], "ok": found["ok"]}
        except (OSError, ValueError, KeyError):  # never checked, or damaged: "watch" raises an alert for both
            return None

    def _privacy(self) -> str:
        hosted = sorted({client.assignment.profile.name for client in (self.models.embedder, self.models.generator) if is_hosted(client)})
        where = (f"Your question is sent to an AI service run by another company ({', '.join(hosted)})." if hosted
                 else "Your question is answered by an AI model on this server.")
        saved = (f"For {self.keep_days} days we keep the time, the question's length, which passages were used and what each of our safety "
                 "checks decided, with the word on our list that matched, if one did. That can hint at the topic.")
        return (f"{where} Don't include names, passport numbers, bookings or anything else personal. We don't save your question or its "
                f"answer. {saved} To limit how many questions each visitor asks, a scrambled form of your network address is held in "
                "memory for up to a day.")
