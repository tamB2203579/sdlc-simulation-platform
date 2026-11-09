"""Assign stable SRS requirement IDs and build the Requirements Traceability Matrix.

Ids are numbered per requirement kind — FR-001 (functional), NFR-001 (quality), IF-001 (interface),
DR-001 (data), CON-001 (constraint). An id never changes once given, even if the kind is edited later.
Reports compiled before this scheme keep their ``SRS-<DOMAIN>-NNN`` ids; ``REQ_ID_PATTERN`` matches both.

This layer is deterministic (no LLM): it turns the standard-neutral ``RequirementSet`` (from
``RequirementNormalizer``) into numbered requirement records that every template renders and that the
RTM and the report ↔ graph two-way sync rely on. Each record keeps its canonical id, the graph node ids
and the meeting source rowids so traceability survives into the exported document.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Set

from app.services.requirements.model import CanonicalItem, RequirementSet
from app.utils.language import strip_diacritics

_SLUG_STRIP = re.compile(r"[^A-Za-z0-9]+")

# Placeholder names that carry no domain meaning.
_GENERIC_NAMES = {"UNNAMED", "UNNAMEDPROJECT", "PROJECT", "UNTITLED", "NEW", "DRAFT", "SYSTEM", "APP", "PLATFORM", "APPLICATION"}
# "Build <Product>" / "Phát triển <Product>" lead-ins that name the product in the brief.
# Only the lead-in ignores case: a product name must start with a capital, so "build the platform" names none.
_BUILD_VERB = re.compile(
    r"\b(?i:build|create|develop|design|implement|xây dựng|xây|dựng|phát triển)\s+"
    r"(?i:an?\s+|the\s+|một\s+)?([A-Z][A-Za-z0-9]+)",
)
# A product-looking token: CamelCase (MediTrack) or ALL-CAPS acronym.
_PROPER = re.compile(r"\b([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|[A-Z]{2,}[0-9]*)\b")


def _name_token(name: str) -> str:
    """Uppercase alphanumerics of a name, or '' when the name is generic/empty."""
    cleaned = _SLUG_STRIP.sub("", strip_diacritics(name).upper())
    return "" if not cleaned or cleaned in _GENERIC_NAMES else cleaned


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


KIND_PREFIX = {"functional": "FR", "quality": "NFR", "interface": "IF", "data": "DR", "constraint": "CON"}
PREFIX_KIND = {prefix: kind for kind, prefix in KIND_PREFIX.items()}
DEFAULT_PREFIX = "FR"

# Every requirement id the documents may carry: the kind-based scheme and the legacy SRS-<DOMAIN>-NNN one.
REQ_ID_PATTERN = r"(?:SRS-[A-Z0-9]+|NFR|FR|IF|DR|CON)-\d{3,}"


def srs_id(domain: str, number: int) -> str:
    """Format one legacy requirement id, e.g. SRS-COURTB-001 (reports compiled before kind-based ids)."""
    return f"SRS-{domain}-{number:03d}"


def kind_id(prefix: str, number: int) -> str:
    """Format one kind-based requirement id, e.g. NFR-007."""
    return f"{prefix}-{number:03d}"


def id_prefix(req_id: str) -> str:
    """The part before the number: "NFR" for NFR-007, "SRS-COURTB" for a legacy id."""
    return req_id.rsplit("-", 1)[0]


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


def assign_srs_ids(req_set: RequirementSet) -> List[Dict[str, Any]]:
    """Number the canonical items per kind (FR-001.., NFR-001.., ...) and return requirement records.

    Items keep the order produced by the normalizer (by thread, then item), so ids are stable for a
    given meeting result.
    """
    counters: Dict[str, int] = {}
    requirements: List[Dict[str, Any]] = []
    for item in req_set.items:
        prefix = KIND_PREFIX.get(item.kind, DEFAULT_PREFIX)
        counters[prefix] = counters.get(prefix, 0) + 1
        requirements.append(_requirement_record(item, kind_id(prefix, counters[prefix])))
    return requirements


def carry_over_ids(
    requirements: List[Dict[str, Any]], previous: List[Dict[str, Any]], issued: Iterable[str] = ()
) -> Set[str]:
    """Renumber a recompile in place so ids survive it: a requirement from the same meeting item
    (same ``canonical_id``) keeps its previous id, and every other one gets a number above all ids
    the report ever issued. Returns the updated set of issued ids."""
    ever = set(issued) | {str(r["req_id"]) for r in previous if r.get("req_id")}
    if not ever:
        return {r["req_id"] for r in requirements}
    old_by_canonical = {
        r["canonical_id"]: str(r["req_id"]) for r in previous
        if r.get("canonical_id") and r.get("req_id") and id_prefix(str(r["req_id"])) in PREFIX_KIND
    }
    kept: Set[str] = set()
    fresh: List[Dict[str, Any]] = []
    for record in requirements:
        old = old_by_canonical.get(record.get("canonical_id"))
        if old and old not in kept:
            record["req_id"] = old
            kept.add(old)
        else:
            fresh.append(record)
    top: Dict[str, int] = {}
    for rid in ever | kept:
        prefix, _, number = rid.rpartition("-")
        if number.isdigit():
            top[prefix] = max(top.get(prefix, 0), int(number))
    for record in fresh:
        prefix = id_prefix(record["req_id"])
        top[prefix] = top.get(prefix, 0) + 1
        record["req_id"] = kind_id(prefix, top[prefix])
    return ever | {r["req_id"] for r in requirements}


def canonical_to_srs(requirements: List[Dict[str, Any]]) -> Dict[str, str]:
    """Map canonical item id -> SRS id, for resolving cross-references between items."""
    return {r["canonical_id"]: r["req_id"] for r in requirements}


def build_rtm(requirements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Requirements Traceability Matrix: each SRS id to its graph nodes, thread and meeting evidence."""
    return [
        {
            "req_id": r["req_id"],
            "thread_id": r.get("thread_id"),
            "graph_node_ids": list(r.get("graph_node_ids") or []),
            "source_rowids": list(r.get("source_rowids") or []),
            "diagram_ids": [],
        }
        for r in requirements
    ]
