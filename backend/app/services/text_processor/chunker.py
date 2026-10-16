"""Recursive text splitter for document chunking with overlap."""

from dataclasses import dataclass
from typing import List, Optional

from app.config import Config

# Boundaries from coarsest to finest; empty string splits by character.
_SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", ""]
# Delimiters are retained during split, so joining requires no extra separator.
_JOIN = ""


@dataclass
class Chunk:
    """A text chunk with metadata."""

    index: int
    text: str
    char_count: int
    source: Optional[str] = None


def _split_keep_sep(text: str, sep: str) -> List[str]:
    """Split text on delimiter while retaining it with the preceding piece."""
    parts = text.split(sep)
    out: List[str] = []
    for i, p in enumerate(parts):
        if i < len(parts) - 1:
            out.append(p + sep)
        elif p:
            out.append(p)
    return out


def _recursive_split(text: str, separators: List[str], size: int) -> List[str]:
    """Recursively split text into pieces within the size limit."""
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
    for part in _split_keep_sep(text, separator):
        if part == "":
            continue
        if len(part) <= size:
            pieces.append(part)
        else:
            pieces.extend(_recursive_split(part, remaining or [""], size))
    return pieces


def _merge(splits: List[str], size: int, overlap: int) -> List[str]:
    """Merge splits into overlapping chunks, folding tiny trailing stubs into predecessor."""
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
            # Trim window from front to stay within overlap limit.
            while window and total > overlap:
                removed = len(window[0]) + (sep_len if len(window) > 1 else 0)
                total -= removed
                window.pop(0)
        window.append(piece)
        total += len(piece) + (sep_len if len(window) > 1 else 0)

    merged = _JOIN.join(window).strip()
    if merged:
        chunks.append(merged)

    # Fold undersized trailing chunk (< 30% of size) into predecessor.
    min_chunk = max(1, int(size * 0.3))
    if len(chunks) >= 2 and len(chunks[-1]) < min_chunk:
        tail = chunks.pop()
        chunks[-1] = (chunks[-1] + tail).strip()

    return chunks


def chunk_text(
    text: str,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
    *,
    source: Optional[str] = None,
) -> List[Chunk]:
    """Split cleaned text into overlapping chunks."""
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
