"""A small corpus with one source that may be shown and one that may not, for the showcase tests."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

from app.fetch import fetch_source
from app.providers import Config, FakeGenerator, HashEmbedder
from app.sources import load_sources
from showcase import release as releases
from showcase.service import Models, Service
from showcase.spending import Ledger

SECRET = "zebra crossing"  # only in the page that may not be shown
SOURCES = """sources:
  - {id: luggage, title: Luggage rules, url: 'https://example.test/luggage', licence: Open, licence_verified: true, publisher: Rail Office}
  - {id: wiki, title: Wiki guide, url: 'https://example.test/wiki', licence: Share, licence_verified: true, community: true}
  - {id: private, title: Private page, url: 'https://example.test/private', licence: Closed, licence_verified: true, local_only: true}
  - {id: unchecked, title: Unchecked page, url: 'https://example.test/unchecked', licence: Unknown}
"""
PAGES = {
    "luggage": b"Each passenger may carry three suitcases on the train.\n\nA folded bicycle travels free of charge.",
    "wiki": b"Trains in the south are often late, so allow extra time for a change.",
    "private": f"The {SECRET} costs twenty euros for a surfboard.".encode(),
    "unchecked": b"Nobody has read this licence yet.",
}
GOLDEN = """id,question,answerable,verified,held_out,expected_answer_notes,expected_snippet
1,How many suitcases may each passenger carry on the train?,yes,yes,,,luggage: three suitcases
2,Any seats left tomorrow?,no,yes,,,
3,What does a surfboard cost?,yes,yes,,,private: twenty euros
4,Does a folded bicycle travel free of charge?,yes,yes,,,"luggage: travels free of charge || private: twenty euros"
5,Held out: three suitcases?,yes,yes,yes,,luggage: three suitcases
6,Suitcases and a surfboard?,yes,yes,,,"luggage: three suitcases
private: twenty euros"
"""
SHOWCASE = """title: Trains
intro: Ask about trains.
advice: A demo, not official advice.
examples: ['How many suitcases?']
credits:
  Open: {text: Contains open text., licence_url: 'https://example.test/open'}
  Share: {text: From the wiki., licence_url: 'https://example.test/share', history_url: '{url}?history', answer_note: Reuse under Share.}
"""


def write_corpus(folder: Path) -> Path:
    corpus = folder / "demo"
    corpus.mkdir()
    for name, text in (("sources.yaml", SOURCES), ("golden.csv", GOLDEN), ("showcase.yaml", SHOWCASE),
                       ("settings.yaml", "live_data: {message: Ask the operator., always: [seats left]}\n")):
        (corpus / name).write_text(text, encoding="utf-8")
    return corpus


def opener(pages: dict = PAGES):
    return lambda url: (pages[url.rsplit("/", 1)[1]], "text/plain")


def download(corpus: Path, raw: Path, pages: dict = PAGES) -> Path:
    for entry in load_sources(corpus / "sources.yaml"):
        fetch_source(entry, raw, opener=opener(pages), today=dt.date(2027, 1, 4))
    return raw


def make_models(replies=("Three suitcases [1].",)) -> Models:
    return Models(HashEmbedder(), FakeGenerator(replies))


def build_release(corpus: Path, folder: Path, models: Models | None = None):
    root = folder / "showcase"
    release = releases.build(corpus, root, Config({}, {}), (models or make_models()).embedder,
                             releases.copy_pages(download(corpus, folder / "raw")))
    releases.use(root, release)
    return root, release


def make_service(folder: Path, replies=("Three suitcases [1].",), showcase: dict | None = None, ledger: Ledger | None = None) -> Service:
    corpus, models = write_corpus(folder), make_models(replies)
    root, _ = build_release(corpus, folder, models)
    return Service(corpus, root, Config({}, {}, raw={"showcase": showcase or {}}), models,
                   ledger or Ledger(root / "spending.sqlite", Decimal(0), free=True))
