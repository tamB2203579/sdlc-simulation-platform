"""Tests for text cleaning, chunking, and the ingestion pipeline (TS-06)."""

import pytest

from app.services.ingestion_pipeline import ingest_file
from app.services.text_processor import chunk_text, clean_text


def test_clean_collapses_whitespace():
    assert clean_text("a    b\t\tc") == "a b c"


def test_clean_unifies_newlines_and_blank_lines():
    assert clean_text("a\r\n\n\n\nb") == "a\n\nb"


def test_clean_dehyphenates_line_wrap():
    assert clean_text("require-\nment") == "requirement"


def test_clean_strips_control_chars_keeps_unicode():
    # NULL and a zero-width char are junk; Vietnamese letters must survive.
    assert clean_text("He\x00llo​ Yêu") == "Hello Yêu"


def test_clean_is_idempotent():
    messy = "Line one.\r\n\n\n  Line   two-\nword.\x00"
    once = clean_text(messy)
    assert clean_text(once) == once


def test_clean_empty():
    assert clean_text("") == ""


def test_chunk_empty_returns_nothing():
    assert chunk_text("") == []


def test_short_text_is_single_chunk():
    chunks = chunk_text("Just a short brief.", chunk_size=500)
    assert len(chunks) == 1
    assert chunks[0].index == 0
    assert chunks[0].text == "Just a short brief."


def test_long_text_splits_with_overlap():
    text = ". ".join(f"Sentence number {i}" for i in range(200))
    chunks = chunk_text(text, chunk_size=200, chunk_overlap=40)
    assert len(chunks) > 1
    # All but the last stay within budget; the anti-stub fold may enlarge the last.
    assert all(c.char_count <= 200 for c in chunks[:-1])
    assert chunks[-1].char_count <= int(200 * 1.3)
    # Contiguous indices.
    assert [c.index for c in chunks] == list(range(len(chunks)))
    # Consecutive chunks overlap.
    first_tail = set(chunks[0].text.split()[-3:])
    second_words = set(chunks[1].text.split())
    assert first_tail & second_words


def test_separators_are_preserved():
    # Sentence terminators survive chunking (not collapsed to spaces).
    chunks = chunk_text("Alpha. Beta. Gamma.", chunk_size=10)
    assert len(chunks) > 1
    joined = "".join(c.text for c in chunks)
    assert joined.count(".") >= 3


def test_no_stub_trailing_chunk():
    # A tiny trailing chunk is folded into its predecessor, not shipped alone.
    size = 100
    text = ". ".join(f"Sentence {i}" for i in range(40))
    chunks = chunk_text(text, chunk_size=size, chunk_overlap=10)
    assert len(chunks) > 1
    assert chunks[-1].char_count >= int(size * 0.3)


def test_chunk_source_is_tagged():
    chunks = chunk_text("hello world", source="brief.txt")
    assert chunks[0].source == "brief.txt"


def test_chunk_rejects_bad_size():
    with pytest.raises(ValueError):
        chunk_text("hello", chunk_size=0)


def test_ingest_file_end_to_end(tmp_path):
    p = tmp_path / "brief.txt"
    paragraph = "The system shall allow booking. " * 60
    p.write_text(paragraph, encoding="utf-8")

    result = ingest_file(str(p), chunk_size=200, chunk_overlap=40)
    assert result.file_type == "txt"
    assert result.chunk_count > 1
    assert result.cleaned_text.startswith("The system shall allow booking.")
    assert all(c.source == "brief.txt" for c in result.chunks)
