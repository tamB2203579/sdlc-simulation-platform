"""Assign stable SRS requirement IDs ([SRS-<DOMAIN>-<NNN>]) and build the Requirements Traceability Matrix.

This layer is deterministic (no LLM): it turns the standard-neutral ``RequirementSet`` (from
``RequirementNormalizer``) into numbered requirement records that every template renders and that the
RTM and the Step 4 ↔ graph two-way sync rely on. Each record keeps its canonical id, the graph node ids
and the meeting source rowids so traceability survives into the exported document.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from app.services.requirements.model import CanonicalItem, RequirementSet

_SLUG_STRIP = re.compile(r"[^A-Za-z0-9]+")

# Placeholder names that carry no domain meaning.
_GENERIC_NAMES = {"UNNAMED", "UNNAMEDPROJECT", "PROJECT", "UNTITLED", "NEW", "DRAFT", "SYSTEM", "APP"}
# "Build <Product>" / "Phát triển <Product>" lead-ins that name the product in the brief.
_BUILD_VERB = re.compile(
    r"\b(?:build|create|develop|design|implement|xây dựng|xây|dựng|phát triển)\s+"
    r"(?:an?\s+|một\s+)?([A-Z][A-Za-z0-9]+)",
    re.IGNORECASE,
)
# A product-looking token: CamelCase (MediTrack) or ALL-CAPS acronym.
_PROPER = re.compile(r"\b([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|[A-Z]{2,}[0-9]*)\b")


def _name_token(name: str) -> str:
    """Uppercase alphanumerics of a name, or '' when the name is generic/empty."""
    cleaned = _SLUG_STRIP.sub("", (name or "").upper())
    return "" if not cleaned or cleaned in _GENERIC_NAMES else cleaned


def domain_slug(project_name: str, fallback: str = "SYS") -> str:
    """A short uppercase domain token for [SRS-<DOMAIN>-NNN] derived from the project name."""
    cleaned = _SLUG_STRIP.sub("", (project_name or "").upper())
    return (cleaned[:6] or fallback)


def derive_domain(project_name: str, summary: str = "", fallback: str = "SYS") -> str:
    """A meaningful domain code: the project name if it carries meaning, else the product name mined from
    the brief (e.g. "Build MediTrack, ..." -> "MEDITR"), else the fallback."""
    tok = _name_token(project_name)
    if tok:
        return tok[:6]
    text = summary or ""
    match = _BUILD_VERB.search(text)
    candidate = match.group(1) if match else (_PROPER.search(text).group(1) if _PROPER.search(text) else "")
    cleaned = _SLUG_STRIP.sub("", (candidate or "").upper())
    if cleaned and cleaned not in _GENERIC_NAMES:
        return cleaned[:6]
    return fallback


def srs_id(domain: str, number: int) -> str:
    """Format one requirement id, e.g. SRS-COURTB-001."""
    return f"SRS-{domain}-{number:03d}"


def _requirement_record(item: CanonicalItem, req_id: str) -> Dict[str, Any]:
    """One requirement row the templates render and the RTM/sync use, keyed by its SRS id."""
    return {
        "req_id": req_id,
        "canonical_id": item.id,
        "thread_id": item.thread_id,
        "status": item.status,
        "kind": item.kind,
        "statement": item.statement,
        "categories": list(item.categories),
        "rationale": item.rationale,
        "actors": list(item.actors),
        "priority": item.priority,
        "states_modes": list(item.states_modes),
        "main_flow": list(item.main_flow),
        "exception_flows": list(item.exception_flows),
        "interfaces": list(item.interfaces),
        "data_entities": list(item.data_entities),
        "constraints": list(item.constraints),
        "acceptance_criteria": list(item.acceptance_criteria),
        "verification_method": item.verification_method,
        "source_rowids": list(item.source_rowids),
        "graph_node_ids": list(item.graph_node_ids),
    }


def assign_srs_ids(req_set: RequirementSet, domain: str) -> List[Dict[str, Any]]:
    """Number the canonical items in order as SRS-<DOMAIN>-001.. and return requirement records.

    Items keep the order produced by the normalizer (by thread, then item), so ids are stable for a
    given meeting result.
    """
    requirements: List[Dict[str, Any]] = []
    for number, item in enumerate(req_set.items, start=1):
        requirements.append(_requirement_record(item, srs_id(domain, number)))
    return requirements


def canonical_to_srs(requirements: List[Dict[str, Any]]) -> Dict[str, str]:
    """Map canonical item id -> SRS id, for resolving cross-references between items."""
    return {r["canonical_id"]: r["req_id"] for r in requirements}


def build_rtm(requirements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Requirements Traceability Matrix: each SRS id to its graph nodes, thread and meeting evidence."""
    return [
        {
            "req_id": r["req_id"],
            "thread_id": r["thread_id"],
            "graph_node_ids": list(r["graph_node_ids"]),
            "source_rowids": list(r["source_rowids"]),
            "diagram_ids": [],
        }
        for r in requirements
    ]
