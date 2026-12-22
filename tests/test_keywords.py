import pytest

from app import keywords
from app.keywords import bm25, fuse


def test_bm25_matches_the_formula_by_hand():
    # "etias" is in one of two texts, and both are two words long, so the length factor is 1.
    score, other = bm25("ETIAS?", ["etias fee", "passport fee"])
    assert score == pytest.approx(0.6931, abs=1e-4)  # ln(1 + 1.5 / 1.5) * 1 * 2.2 / 2.2
    assert other == 0


def test_rare_words_count_more_and_long_texts_less():
    rare, common = bm25("etias fee", ["etias rule", "fee rule", "fee rule", "fee rule"])[:2]
    assert rare > common
    short, long = bm25("fee", ["fee rule", "fee " + "rule " * 20])
    assert short > long > 0


def test_no_shared_words_and_no_texts():
    assert bm25("visa", ["fee"]) == [0] and bm25("visa", []) == []


def test_fuse_rewards_items_both_rankings_like(monkeypatch):
    assert fuse([1, 2, 3], [3, 2, 4]) == [3, 2, 1, 4]
    assert fuse([1, 2], []) == [1, 2]
    assert fuse([1, 2], [2, 1]) == [1, 2]  # a tie keeps the first ranking's order
    monkeypatch.setattr(keywords, "DEPTH", 1)
    assert fuse([1, 2], [3, 2]) == [1, 3]
