"""Typed exceptions for the document parsing layer.

These let callers (e.g. the ingestion API) distinguish *why* a file could not
be read and surface actionable messages, per the troubleshooting guidance in
SRS §2.6 (corrupted files, unsupported formats, encoding errors).
"""


class DocumentParserError(Exception):
    """Base class for all document-parsing failures."""


class UnsupportedFormatError(DocumentParserError):
    """Raised when a file's extension is not a supported document type."""


class CorruptedFileError(DocumentParserError):
    """Raised when a file cannot be opened/decoded (corrupt, encrypted, etc.)."""


class EmptyDocumentError(DocumentParserError):
    """Raised when a file parses but yields no extractable text.

    Typically a scanned-image PDF or an otherwise empty document.
    """
