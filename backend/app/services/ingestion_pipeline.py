"""Input ingestion pipeline: parse → clean → chunk.

A thin orchestration over the document_parser and text_processor services,
producing the chunks that feed the ontology / knowledge-graph stage.
"""

import os
from dataclasses import dataclass, field
from typing import List, Optional

from app.services.document_parser import ParsedDocument, parse_document
from app.services.document_parser.errors import EmptyDocumentError
from app.services.text_processor import Chunk, chunk_text, clean_text
from app.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class IngestionResult:
    """Outcome of ingesting one document."""

    source_path: str
    file_type: str
    page_count: int
    cleaned_text: str
    chunks: List[Chunk] = field(default_factory=list)

    @property
    def chunk_count(self) -> int:
        return len(self.chunks)


def ingest_file(
    path: str,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
) -> IngestionResult:
    """Parse, clean, and chunk a single document file.

    Propagates UnsupportedFormatError / CorruptedFileError / EmptyDocumentError
    from the parser; also raises EmptyDocumentError if cleaning removes all text.
    """
    parsed: ParsedDocument = parse_document(path)
    cleaned = clean_text(parsed.text)
    if not cleaned.strip():
        raise EmptyDocumentError("Document contained no usable text after cleaning.")

    chunks = chunk_text(
        cleaned,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        source=os.path.basename(path),
    )
    logger.info(
        "Ingested %s (%s, %d page(s)) -> %d chunk(s)",
        path,
        parsed.file_type,
        parsed.page_count,
        len(chunks),
    )
    return IngestionResult(
        source_path=parsed.source_path,
        file_type=parsed.file_type,
        page_count=parsed.page_count,
        cleaned_text=cleaned,
        chunks=chunks,
    )
