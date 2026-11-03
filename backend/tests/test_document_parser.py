"""Tests for the multi-format document parser."""

import docx
import pymupdf
import pytest

from app.services.document_parser import (
    CorruptedFileError,
    EmptyDocumentError,
    UnsupportedFormatError,
    parse_document,
)
from app.services.document_parser import docx_reader, pdf_reader, text_reader
from app.services.document_parser.docx_reader import DocxReader
from app.services.document_parser.pdf_reader import PdfReader
from app.services.document_parser.text_reader import TextReader, decode_bytes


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


def test_decode_bytes_utf8_with_bom():
    assert decode_bytes("héllo".encode("utf-8-sig")) == "héllo"


def test_decode_bytes_non_utf8_falls_back():
    original = "Le café est déjà prêt. Les élèves étudient à l'école. " * 5
    decoded = decode_bytes(original.encode("latin-1"))
    assert "caf" in decoded and "cole" in decoded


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


def test_decode_bytes_of_nothing_is_empty():
    assert decode_bytes(b"") == ""


class _NoEncodingGuess:
    """Stands in for charset-normalizer when it cannot guess anything."""

    def best(self):
        return None


def test_decode_bytes_falls_back_to_chardet_when_sniffing_finds_nothing(monkeypatch):
    monkeypatch.setattr(text_reader, "from_bytes", lambda raw: _NoEncodingGuess())
    monkeypatch.setattr(text_reader.chardet, "detect", lambda raw: {"encoding": "latin-1"})

    assert decode_bytes("Le café est prêt".encode("latin-1")) == "Le café est prêt"


def test_decode_bytes_survives_a_detected_encoding_it_cannot_use(monkeypatch):
    monkeypatch.setattr(text_reader, "from_bytes", lambda raw: _NoEncodingGuess())
    monkeypatch.setattr(text_reader.chardet, "detect", lambda raw: {"encoding": "no-such-codec"})

    assert decode_bytes(b"caf\xe9") == "caf\ufffd"


def test_a_text_file_that_cannot_be_opened_is_reported_as_corrupt(tmp_path):
    with pytest.raises(CorruptedFileError, match="Could not read file"):
        TextReader().read(str(tmp_path))  # a folder cannot be read as a file


def test_a_junk_docx_is_reported_as_corrupt(tmp_path):
    p = tmp_path / "broken.docx"
    p.write_bytes(b"not really a word document")

    with pytest.raises(CorruptedFileError, match="not a valid .docx"):
        DocxReader().read(str(p))


def test_an_unexpected_docx_open_error_is_reported_as_corrupt(tmp_path, monkeypatch):
    p = tmp_path / "spec.docx"
    _make_docx(p)
    monkeypatch.setattr(docx_reader.docx, "Document", lambda path: (_ for _ in ()).throw(RuntimeError("locked")))

    with pytest.raises(CorruptedFileError, match="Could not open .docx: locked"):
        DocxReader().read(str(p))


def test_a_docx_table_is_read_row_by_row(tmp_path):
    p = tmp_path / "table.docx"
    document = docx.Document()
    document.add_paragraph("Requirements")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "ID"
    table.cell(0, 1).text = "Statement"
    document.save(str(p))

    result = DocxReader().read(str(p))

    assert "ID\tStatement" in result.text


def test_a_docx_with_no_text_is_empty(tmp_path):
    p = tmp_path / "empty.docx"
    docx.Document().save(str(p))

    with pytest.raises(EmptyDocumentError, match="No extractable text"):
        DocxReader().read(str(p))


def test_a_password_protected_pdf_is_reported_as_corrupt(tmp_path):
    p = tmp_path / "locked.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(p), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")
    doc.close()

    with pytest.raises(CorruptedFileError, match="password-protected"):
        PdfReader().read(str(p))


class _UnreadablePdf:
    """A PDF that opens but throws while its pages are read."""

    needs_pass = False
    page_count = 1

    def __iter__(self):
        raise RuntimeError("damaged page")

    def close(self):
        pass


def test_a_pdf_that_fails_while_reading_pages_is_reported_as_corrupt(monkeypatch):
    monkeypatch.setattr(pdf_reader.pymupdf, "open", lambda path: _UnreadablePdf())

    with pytest.raises(CorruptedFileError, match="Failed to read PDF content: damaged page"):
        PdfReader().read("spec.pdf")


def test_a_pdf_without_text_is_empty(tmp_path):
    p = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(p))
    doc.close()

    with pytest.raises(EmptyDocumentError, match="scanned image"):
        PdfReader().read(str(p))
