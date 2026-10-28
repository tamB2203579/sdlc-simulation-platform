"""SRS standard templates and the registry that resolves a standard key to its template."""

from __future__ import annotations

from typing import Dict

from app.services.report.templates.agile import AgileTemplate
from app.services.report.templates.base import (
    RenderContext,
    Section,
    SrsTemplate,
)
from app.services.report.templates.ieee import IeeeTemplate
from app.services.report.templates.nasa import NasaTemplate

_TEMPLATES: Dict[str, SrsTemplate] = {
    NasaTemplate.key: NasaTemplate(),
    IeeeTemplate.key: IeeeTemplate(),
    AgileTemplate.key: AgileTemplate(),
}

DEFAULT_TEMPLATE = NasaTemplate.key


def get_template(standard: str) -> SrsTemplate:
    """Return the template for a standard key, falling back to the default (NASA)."""
    return _TEMPLATES.get((standard or "").lower(), _TEMPLATES[DEFAULT_TEMPLATE])


def available_standards() -> list[str]:
    """Standard keys the UI can offer."""
    return list(_TEMPLATES.keys())


__all__ = [
    "RenderContext",
    "Section",
    "SrsTemplate",
    "get_template",
    "available_standards",
    "DEFAULT_TEMPLATE",
]
