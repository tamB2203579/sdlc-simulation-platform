"""Typed document-parsing exceptions so callers can report why a file could not be read."""


class DocumentParserError(Exception):
    """Base class for all document-parsing failures."""


class UnsupportedFormatError(DocumentParserError):
    """Raised when a file's extension is not a supported document type."""


class CorruptedFileError(DocumentParserError):
    """Raised when a file cannot be opened/decoded (corrupt, encrypted, etc.)."""


class EmptyDocumentError(DocumentParserError):
    """Raised when a file parses but yields no extractable text (e.g. a scanned-image PDF)."""
