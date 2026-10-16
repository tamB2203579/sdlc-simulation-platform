"""Semantic-ish chunking.

A dependency-free recursive splitter in the spirit of CatRAG's
MarkdownTextSplitter: it splits on the coarsest boundary that keeps pieces
within the size limit (paragraphs → lines → sentences → words → characters),
then merges adjacent pieces into overlapping chunks. Size/overlap default to
Config.DEFAULT_CHUNK_SIZE / DEFAULT_CHUNK_OVERLAP but are injectable.
"""

from dataclasses import dataclass
from typing import List, Optional

from app.config import Config

# Ordered from coarsest to finest boundary; "" means a hard character split.
_SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", ""]
_JOIN = " "


@dataclass
class Chunk:
    """A contiguous slice of cleaned text ready for the AI stage."""

    index: int
    text: str
    char_count: int
    source: Optional[str] = None


def _recursive_split(text: str, separators: List[str], size: int) -> List[str]:
    """Split text into atomic pieces, each ideally <= ``size`` characters."""
    if len(text) <= size:
        return [text] if text.strip() else []

    separator = ""
    remaining: List[str] = []
    for i, candidate in enumerate(separators):
        if candidate == "":
            separator = ""
            remaining = []
            break
        if candidate in text:
            separator = candidate
            remaining = separators[i + 1:]
            break

    if separator == "":
        return [text[i:i + size] for i in range(0, len(text), size)]

    pieces: List[str] = []
    for part in text.split(separator):
        if part == "":
            continue
        if len(part) <= size:
            pieces.append(part)
        else:
            pieces.extend(_recursive_split(part, remaining or [""], size))
    return pieces


def _merge(splits: List[str], size: int, overlap: int) -> List[str]:
    """Greedily pack atomic splits into chunks of <= ``size`` with overlap."""
    sep_len = len(_JOIN)
    chunks: List[str] = []
    window: List[str] = []
    total = 0

    for piece in splits:
        addition = len(piece) + (sep_len if window else 0)
        if window and total + addition > size:
            merged = _JOIN.join(window).strip()
            if merged:
                chunks.append(merged)
            # Drop from the front until the carried-over tail is <= overlap.
            while window and total > overlap:
                removed = len(window[0]) + (sep_len if len(window) > 1 else 0)
                total -= removed
                window.pop(0)
        window.append(piece)
        total += len(piece) + (sep_len if len(window) > 1 else 0)

    merged = _JOIN.join(window).strip()
    if merged:
        chunks.append(merged)
    return chunks


def chunk_text(
    text: str,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
    *,
    source: Optional[str] = None,
) -> List[Chunk]:
    """Split cleaned ``text`` into overlapping chunks.

    Raises ValueError for a non-positive ``chunk_size``. Returns [] for empty
    input. Overlap is clamped below the size.
    """
    size = int(chunk_size if chunk_size is not None else Config.DEFAULT_CHUNK_SIZE)
    overlap = int(
        chunk_overlap if chunk_overlap is not None else Config.DEFAULT_CHUNK_OVERLAP
    )
    if size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0:
        overlap = 0
    if overlap >= size:
        overlap = size // 5

    text = (text or "").strip()
    if not text:
        return []

    splits = _recursive_split(text, _SEPARATORS, size)
    merged = _merge(splits, size, overlap)
    return [
        Chunk(index=i, text=chunk, char_count=len(chunk), source=source)
        for i, chunk in enumerate(merged)
    ]
