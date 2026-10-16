"""Shared types for document readers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class ParsedDocument:
    """The raw text and metadata extracted from a single source document."""

    text: str
    source_path: str
    file_type: str
    page_count: int = 1
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseReader(ABC):
    """Interface every format reader implements.

    Keeping a common interface makes the parser extensible — a new format is
    added by writing a reader and registering it in the factory (NFR-17).
    """

    @abstractmethod
    def read(self, path: str) -> ParsedDocument:
        """Extract text from the file at ``path`` into a ParsedDocument."""
        raise NotImplementedError
