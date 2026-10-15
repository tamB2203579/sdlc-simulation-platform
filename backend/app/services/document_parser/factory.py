"""Dispatch a file to the right reader based on its extension."""

import os
from typing import Callable, Dict

from app.services.document_parser.base import BaseReader, ParsedDocument
from app.services.document_parser.docx_reader import DocxReader
from app.services.document_parser.errors import (
    CorruptedFileError,
    UnsupportedFormatError,
)
from app.services.document_parser.pdf_reader import PdfReader
from app.services.document_parser.text_reader import TextReader

# Extension → reader factory. Add a new entry to support a new format.
_READERS: Dict[str, Callable[[], BaseReader]] = {
    "pdf": PdfReader,
    "docx": DocxReader,
    "md": lambda: TextReader("md"),
    "txt": lambda: TextReader("txt"),
}

SUPPORTED_EXTENSIONS = frozenset(_READERS)


def _extension(path: str) -> str:
    _, ext = os.path.splitext(path)
    return ext.lstrip(".").lower()


def get_reader(extension: str) -> BaseReader:
    """Return a reader for the given extension, or raise UnsupportedFormatError."""
    factory = _READERS.get(extension.lower())
    if factory is None:
        raise UnsupportedFormatError(
            f"Unsupported file type '.{extension}'. "
            f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}."
        )
    return factory()


def parse_document(path: str) -> ParsedDocument:
    """Parse a document file into a ParsedDocument.

    Raises UnsupportedFormatError, CorruptedFileError, or EmptyDocumentError.
    """
    if not os.path.isfile(path):
        raise CorruptedFileError(f"File not found: {path}")
    reader = get_reader(_extension(path))
    return reader.read(path)
