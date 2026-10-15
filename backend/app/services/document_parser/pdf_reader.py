"""PDF reader backed by PyMuPDF (SRS §2.5: PyMuPDF for PDF processing)."""

import pymupdf

from app.services.document_parser.base import BaseReader, ParsedDocument
from app.services.document_parser.errors import (
    CorruptedFileError,
    EmptyDocumentError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


class PdfReader(BaseReader):
    """Extract text from a PDF, page by page."""

    def read(self, path: str) -> ParsedDocument:
        try:
            doc = pymupdf.open(path)
        except Exception as exc:  # pymupdf raises various low-level errors
            raise CorruptedFileError(f"Could not open PDF: {exc}") from exc

        try:
            if doc.needs_pass:
                raise CorruptedFileError(
                    "PDF is password-protected and cannot be read."
                )
            pages = [page.get_text("text") for page in doc]
            page_count = doc.page_count
        except CorruptedFileError:
            raise
        except Exception as exc:
            raise CorruptedFileError(f"Failed to read PDF content: {exc}") from exc
        finally:
            doc.close()

        text = "\n".join(pages)
        if not text.strip():
            raise EmptyDocumentError(
                "No extractable text found in PDF "
                "(it may be a scanned image without OCR)."
            )

        logger.debug("Parsed PDF %s (%d pages)", path, page_count)
        return ParsedDocument(
            text=text,
            source_path=path,
            file_type="pdf",
            page_count=page_count,
        )
