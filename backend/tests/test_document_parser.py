"""Tests for the multi-format document parser (TS-05)."""

import docx
import pymupdf
import pytest

from app.services.document_parser import (
    CorruptedFileError,
    EmptyDocumentError,
    UnsupportedFormatError,
    parse_document,
)
from app.services.document_parser.text_reader import decode_bytes


# ---- fixtures -------------------------------------------------------------

def _make_pdf(path, text="Functional requirement: the system shall log in users."):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


def _make_docx(path, paragraphs=("Requirement one.", "Requirement two.")):
    document = docx.Document()
    for para in paragraphs:
        document.add_paragraph(para)
    document.save(str(path))


# ---- readers --------------------------------------------------------------

def test_parse_txt_utf8(tmp_path):
    p = tmp_path / "brief.txt"
    p.write_text("Build a booking app — fast & reliable.", encoding="utf-8")
    result = parse_document(str(p))
    assert result.file_type == "txt"
    assert "booking app" in result.text


def test_parse_markdown(tmp_path):
    p = tmp_path / "notes.md"
    p.write_text("# Title\n\nSome **requirement** text.", encoding="utf-8")
    result = parse_document(str(p))
    assert result.file_type == "md"
    assert "requirement" in result.text


def test_parse_pdf(tmp_path):
    p = tmp_path / "spec.pdf"
    _make_pdf(p)
    result = parse_document(str(p))
    assert result.file_type == "pdf"
    assert result.page_count == 1
    assert "Functional requirement" in result.text


def test_parse_docx(tmp_path):
    p = tmp_path / "spec.docx"
    _make_docx(p)
    result = parse_document(str(p))
    assert result.file_type == "docx"
    assert "Requirement one." in result.text
    assert "Requirement two." in result.text


# ---- encoding detection ---------------------------------------------------

def test_decode_bytes_utf8_with_bom():
    assert decode_bytes("héllo".encode("utf-8-sig")) == "héllo"


def test_decode_bytes_non_utf8_falls_back():
    # A realistic latin-1 passage (invalid UTF-8) should decode recognizably.
    # Short samples are inherently ambiguous, so use enough text to detect.
    original = "Le café est déjà prêt. Les élèves étudient à l'école. " * 5
    decoded = decode_bytes(original.encode("latin-1"))
    assert "caf" in decoded and "cole" in decoded


# ---- error handling -------------------------------------------------------

def test_unsupported_extension(tmp_path):
    p = tmp_path / "data.exe"
    p.write_bytes(b"\x00\x01")
    with pytest.raises(UnsupportedFormatError):
        parse_document(str(p))


def test_missing_file_raises():
    with pytest.raises(CorruptedFileError):
        parse_document("nope/does-not-exist.pdf")


def test_corrupt_pdf(tmp_path):
    p = tmp_path / "broken.pdf"
    p.write_bytes(b"this is not really a pdf")
    with pytest.raises(CorruptedFileError):
        parse_document(str(p))


def test_empty_txt(tmp_path):
    p = tmp_path / "empty.txt"
    p.write_text("   \n\t  ", encoding="utf-8")
    with pytest.raises(EmptyDocumentError):
        parse_document(str(p))
