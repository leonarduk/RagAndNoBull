"""Fixed-size chunking with overlap, snapped to whitespace."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    index: int
    start: int  # offsets into the original text; text == original[start:end]
    end: int
    text: str


def chunk_text(text: str, size: int = 800, overlap: int = 100) -> list[Chunk]:
    """Split text into windows of at most `size` characters sharing about `overlap` characters.

    Boundaries are moved to whitespace so words are not cut (unless a word is longer than the
    window). Every non-whitespace character of the input falls in at least one chunk.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap must be at least 0 and smaller than size")

    n = len(text)
    chunks: list[Chunk] = []
    start = _skip_whitespace(text, 0)
    while start < n:
        end = min(start + size, n)
        if end < n and not text[end].isspace():
            # Snap back to the last whitespace in the second half of the window.
            cut = _last_whitespace(text, start + size // 2, end)
            if cut is not None:
                end = cut
        stripped_end = end
        while stripped_end > start and text[stripped_end - 1].isspace():
            stripped_end -= 1
        if stripped_end > start:
            chunks.append(Chunk(len(chunks), start, stripped_end, text[start:stripped_end]))
        if end >= n:
            break
        # Step back by the overlap, then move forward to a word start; always make progress.
        next_start = max(end - overlap, start + 1)
        if next_start > 0 and not text[next_start - 1].isspace():
            while next_start < end and not text[next_start].isspace():
                next_start += 1
        start = _skip_whitespace(text, next_start)  # next_start > start, so this always advances
    return chunks


def _skip_whitespace(text: str, position: int) -> int:
    while position < len(text) and text[position].isspace():
        position += 1
    return position


def _last_whitespace(text: str, low: int, high: int) -> int | None:
    for position in range(high, low - 1, -1):
        if position < len(text) and text[position].isspace():
            return position
    return None
