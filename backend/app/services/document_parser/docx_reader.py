"""Word (.docx) reader backed by python-docx (SRS §2.5)."""

import docx
from docx.opc.exceptions import PackageNotFoundError

from app.services.document_parser.base import BaseReader, ParsedDocument
from app.services.document_parser.errors import (
    CorruptedFileError,
    EmptyDocumentError,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


class DocxReader(BaseReader):
    """Extract paragraph and table text from a .docx file."""

    def read(self, path: str) -> ParsedDocument:
        try:
            document = docx.Document(path)
        except PackageNotFoundError as exc:
            raise CorruptedFileError(
                "File is not a valid .docx document (corrupt or wrong format)."
            ) from exc
        except Exception as exc:
            raise CorruptedFileError(f"Could not open .docx: {exc}") from exc

        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.append("\t".join(cell.text for cell in row.cells))

        text = "\n".join(parts)
        if not text.strip():
            raise EmptyDocumentError("No extractable text found in the .docx file.")

        logger.debug("Parsed DOCX %s", path)
        return ParsedDocument(text=text, source_path=path, file_type="docx")
