"""Plain-text and Markdown reader with robust encoding detection.

CatRAG reads text as UTF-8 directly; we extend that to sniff the encoding
(charset-normalizer, then chardet) so non-UTF-8 inputs still decode, falling
back to a lossy UTF-8 decode rather than crashing (SRS §2.6 encoding errors).
"""

import chardet
from charset_normalizer import from_bytes

from app.services.document_parser.base import BaseReader, ParsedDocument
from app.services.document_parser.errors import (
    CorruptedFileError,
    EmptyDocumentError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


def decode_bytes(raw: bytes) -> str:
    """Decode raw bytes to text, detecting the encoding; UTF-8 preferred.

    Order: UTF-8 (with BOM handling) → charset-normalizer → chardet →
    lossy UTF-8. Never raises on decoding — the worst case replaces bad bytes.
    """
    if not raw:
        return ""

    # Fast path: valid UTF-8 (utf-8-sig also strips a BOM if present).
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass

    best = from_bytes(raw).best()
    if best is not None:
        return str(best)

    detected = chardet.detect(raw).get("encoding")
    if detected:
        try:
            return raw.decode(detected, errors="replace")
        except (LookupError, UnicodeDecodeError):
            pass

    return raw.decode("utf-8", errors="replace")


class TextReader(BaseReader):
    """Reader for plain-text (.txt) and Markdown (.md) files."""

    def __init__(self, file_type: str = "txt"):
        self.file_type = file_type

    def read(self, path: str) -> ParsedDocument:
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
        except OSError as exc:
            raise CorruptedFileError(f"Could not read file: {exc}") from exc

        text = decode_bytes(raw)
        if not text.strip():
            raise EmptyDocumentError("The file is empty.")

        logger.debug("Parsed %s file %s", self.file_type, path)
        return ParsedDocument(
            text=text, source_path=path, file_type=self.file_type
        )
