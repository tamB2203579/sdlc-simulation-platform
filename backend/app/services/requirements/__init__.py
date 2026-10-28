"""Canonical requirements package: neutral intermediate model and normalizer."""

from app.services.requirements.model import (
    CanonicalItem,
    OpenItem,
    ProjectMeta,
    RequirementSet,
    ThreadSummary,
)
from app.services.requirements.normalizer import RequirementNormalizer

__all__ = [
    "CanonicalItem",
    "OpenItem",
    "ProjectMeta",
    "RequirementNormalizer",
    "RequirementSet",
    "ThreadSummary",
]
