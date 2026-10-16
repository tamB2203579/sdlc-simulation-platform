"""Multi-format document parsing (PDF, Word, Markdown, plain text)."""

from app.services.document_parser.base import BaseReader, ParsedDocument
from app.services.document_parser.errors import (
    CorruptedFileError,
    DocumentParserError,
    EmptyDocumentError,
    UnsupportedFormatError,
)
from app.services.document_parser.factory import (
    SUPPORTED_EXTENSIONS,
    get_reader,
    parse_document,
)

__all__ = [
    "BaseReader",
    "ParsedDocument",
    "DocumentParserError",
    "UnsupportedFormatError",
    "CorruptedFileError",
    "EmptyDocumentError",
    "parse_document",
    "get_reader",
    "SUPPORTED_EXTENSIONS",
]
