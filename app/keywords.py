"""Keyword search (BM25), and merging its ranking with the vector ranking.

Vector search matches meaning and can miss exact terms; BM25 matches words and rewards rare ones. Scores from the two
cannot be compared, so the merge uses ranks only (reciprocal rank fusion). The constants are the usual defaults, not tuned.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

K1 = 1.2  # how quickly repeats of a word stop adding to the score
B = 0.75  # how much longer texts are marked down, 0 to 1
FUSION = 60  # reciprocal rank fusion: a higher number makes the top few ranks count for less
DEPTH = 50  # how many results from each search take part in the merge

_WORD = re.compile(r"\w+")


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def bm25(question: str, texts: Sequence[str]) -> list[float]:
    """One score per text: 0 when it shares no word with the question."""
    counts = [Counter(words(text)) for text in texts]
    lengths = [sum(count.values()) for count in counts]
    average = sum(lengths) / len(texts) if texts else 0
    scores = [0.0] * len(texts)
    for word in set(words(question)):
        holders = sum(word in count for count in counts)
        rarity = math.log(1 + (len(texts) - holders + 0.5) / (holders + 0.5))
        for i, count in enumerate(counts):
            if word in count:
                scores[i] += rarity * count[word] * (K1 + 1) / (count[word] + K1 * (1 - B + B * lengths[i] / average))
    return scores


def fuse(*rankings: Sequence[int]) -> list[int]:
    """Merge rankings of the same items: each adds 1 / (FUSION + rank) for its top DEPTH. Ties keep the first ranking's order."""
    totals: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking[:DEPTH], start=1):
            totals[item] = totals.get(item, 0.0) + 1 / (FUSION + rank)
    return sorted(totals, key=lambda item: -totals[item])
