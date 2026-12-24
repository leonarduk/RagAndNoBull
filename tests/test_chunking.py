import random
from itertools import pairwise

import pytest

from app.chunking import chunk_text


def words(n, seed=0):
    rng = random.Random(seed)
    return " ".join("w" + str(rng.randint(0, 9999)) for _ in range(n))


def test_empty_and_whitespace_only_input_give_no_chunks():
    assert chunk_text("") == []
    assert chunk_text(" \n\t ") == []


def test_short_text_is_one_chunk():
    chunks = chunk_text("hello world", size=800, overlap=100)
    assert [c.text for c in chunks] == ["hello world"]
    assert (chunks[0].start, chunks[0].end) == (0, 11)


def test_chunks_respect_size_and_offsets_match_text():
    text = words(600)
    chunks = chunk_text(text, size=200, overlap=40)
    assert len(chunks) > 5
    for i, chunk in enumerate(chunks):
        assert chunk.index == i
        assert len(chunk.text) <= 200
        assert text[chunk.start : chunk.end] == chunk.text


def test_every_word_is_covered_and_words_are_not_cut():
    text = words(500, seed=1)
    chunks = chunk_text(text, size=150, overlap=30)
    covered = set()
    for chunk in chunks:
        assert not chunk.text[0].isspace() and not chunk.text[-1].isspace()
        covered.update(range(chunk.start, chunk.end))
    for match_start in [i for i in range(len(text)) if not text[i].isspace()]:
        assert match_start in covered
    # No chunk begins or ends in the middle of a word.
    for chunk in chunks:
        assert chunk.start == 0 or text[chunk.start - 1].isspace()
        assert chunk.end == len(text) or text[chunk.end].isspace()


def test_consecutive_chunks_overlap_by_about_the_overlap():
    text = words(400, seed=2)
    chunks = chunk_text(text, size=200, overlap=50)
    for previous, current in pairwise(chunks):
        shared = previous.end - current.start
        assert 0 < shared <= 50
        assert current.start > previous.start


def test_zero_overlap_chunks_do_not_overlap():
    text = words(300, seed=3)
    chunks = chunk_text(text, size=120, overlap=0)
    for previous, current in pairwise(chunks):
        assert current.start >= previous.end


def test_a_word_longer_than_the_window_is_split_rather_than_looping():
    text = "x" * 1000
    chunks = chunk_text(text, size=100, overlap=10)
    assert all(len(c.text) <= 100 for c in chunks)
    assert chunks[0].start == 0 and chunks[-1].end == 1000


def test_invalid_parameters_raise():
    with pytest.raises(ValueError):
        chunk_text("abc", size=0)
    with pytest.raises(ValueError):
        chunk_text("abc", size=10, overlap=10)
    with pytest.raises(ValueError):
        chunk_text("abc", size=10, overlap=-1)
