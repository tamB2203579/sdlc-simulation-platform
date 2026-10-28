"""Shared building blocks for SRS standard templates (NASA / IEEE / Agile).

A template is an ordered list of ``Section``s; each renders Markdown from a ``RenderContext``.
Requirement content is rendered deterministically from the numbered requirement records (so the SHALL
text, attributes and traceability come straight from the grounded ``RequirementSet``); only the
narrative prose sections call the LLM, and those fall back to a plain summary if the call fails, so a
report is always produced. Requirement headings carry the bracketed ``[SRS-<DOMAIN>-NNN]`` id that the
Step 4 editor turns into clickable badges for the two-way graph sync.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Callable, Dict, List

from app.utils.llm_client import LLMResponseError

_SLUG_NON_WORD = re.compile(r"[^a-z0-9]+")

# Meeting priority -> NASA-style precedence/criticality wording.
_CRITICALITY = {"must": "Critical (Must)", "should": "Major (Should)", "could": "Minor (Could)", "unknown": "TBD"}
_VERIFICATION = {"test": "Test", "demonstration": "Demonstration", "inspection": "Inspection", "analysis": "Analysis"}


def slug(title: str) -> str:
    """A URL/anchor-safe slug for a heading."""
    return _SLUG_NON_WORD.sub("-", (title or "").lower()).strip("-") or "section"


@dataclass
class RenderContext:
    """Everything a section needs to render, assembled once per report."""

    project_name: str
    domain: str
    standard: str
    project: Dict[str, Any]  # ProjectMeta dict: summary, stakeholders, source_documents, glossary
    requirements: List[Dict[str, Any]]
    rtm: List[Dict[str, Any]]
    open_items: List[Dict[str, Any]]
    llm: Any = None  # LLMClient, or None to force deterministic prose


@dataclass
class Section:
    """One top-level SRS chapter: a title plus a renderer returning its Markdown body."""

    title: str
    render: Callable[[RenderContext], str]
    anchor: str = ""

    def __post_init__(self) -> None:
        if not self.anchor:
            self.anchor = slug(self.title)


# --------------------------- narrative (LLM) ---------------------------

def llm_narrative(ctx: RenderContext, instruction: str, grounding: str, fallback: str) -> str:
    """One or two grounded paragraphs of prose; falls back to `fallback` if the LLM is unavailable."""
    if ctx.llm is None:
        return fallback
    system = (
        "You write one section of a Software Requirements Specification. Use only the grounding provided; "
        "do not invent facts, figures, laws or product names. Write plain prose with no Markdown headings, "
        "in the language of the grounding. Be concise and factual."
    )
    user = f"{instruction}\n\n# Grounding\n{grounding}"
    try:
        text = ctx.llm.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.3,
            max_tokens=1200,
        ).strip()
        return text or fallback
    except (LLMResponseError, Exception):  # noqa: BLE001 - prose must never break generation
        return fallback


# --------------------------- grounding text ---------------------------

def project_grounding(ctx: RenderContext) -> str:
    """Compact grounding block describing the project, stakeholders and requirement coverage."""
    p = ctx.project
    stakeholders = "; ".join(
        f"{s.get('name') or s.get('role')} ({s.get('role')})" for s in (p.get("stakeholders") or [])
    )
    kinds: Dict[str, int] = {}
    for r in ctx.requirements:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    coverage = ", ".join(f"{n} {k}" for k, n in kinds.items()) or "no requirements"
    glossary = "; ".join(
        f"{g.get('name')}: {g.get('summary')}" for g in (p.get("glossary") or [])[:15] if g.get("name")
    )
    return (
        f"Project: {ctx.project_name}\n"
        f"Summary: {p.get('summary') or 'N/A'}\n"
        f"Stakeholders: {stakeholders or 'N/A'}\n"
        f"Source documents: {', '.join(p.get('source_documents') or []) or 'N/A'}\n"
        f"Requirement coverage: {coverage}\n"
        f"Domain glossary: {glossary or 'N/A'}"
    )


# --------------------------- requirement rendering ---------------------------

KIND_TITLES = {
    "functional": "Functional Requirements",
    "interface": "Interface Requirements",
    "data": "Data Requirements",
    "quality": "Quality & Performance Requirements",
    "constraint": "Constraints",
}


def by_kind(requirements: List[Dict[str, Any]], kind: str) -> List[Dict[str, Any]]:
    """Requirement records of one kind, keeping id order."""
    return [r for r in requirements if r.get("kind") == kind]


def _attr_lines(req: Dict[str, Any]) -> List[str]:
    """Attribute bullet lines shared by the standard templates."""
    lines: List[str] = []
    if req.get("rationale"):
        lines.append(f"- **Rationale:** {req['rationale']}")
    lines.append(f"- **Priority / Criticality:** {_CRITICALITY.get(req.get('priority', 'unknown'), 'TBD')}")
    lines.append(f"- **Verification Method:** {_VERIFICATION.get(req.get('verification_method', 'inspection'), 'Inspection')}")
    if req.get("actors"):
        lines.append(f"- **Actors:** {', '.join(req['actors'])}")
    if req.get("states_modes"):
        lines.append(f"- **States / Modes:** {', '.join(req['states_modes'])}")
    if req.get("categories"):
        lines.append(f"- **Categories:** {', '.join(req['categories'])}")
    for c in req.get("constraints") or []:
        lines.append(f"- **Constraint:** {c.get('text', '')}")
    for iface in req.get("interfaces") or []:
        lines.append(f"- **Interface:** {iface.get('name', '')} — {iface.get('purpose', '')}")
    if req.get("data_entities"):
        lines.append(f"- **Data entities:** {', '.join(req['data_entities'])}")
    return lines


def _acceptance_md(req: Dict[str, Any]) -> str:
    """Given/When/Then acceptance criteria as a sub-block, or empty."""
    acs = req.get("acceptance_criteria") or []
    if not acs:
        return ""
    rows = [
        f"  - *Given* {ac.get('given', '')} *When* {ac.get('when', '')} *Then* {ac.get('then', '')}"
        for ac in acs
    ]
    return "- **Acceptance criteria:**\n" + "\n".join(rows)


def _traceability_md(req: Dict[str, Any]) -> str:
    """Traceability line linking the requirement to graph nodes and its meeting thread."""
    nodes = req.get("graph_node_ids") or []
    node_part = f"{len(nodes)} graph node(s)" if nodes else "no graph link"
    return f"- **Traceability:** thread {req.get('thread_id', '?')} · {node_part}"


def render_requirement(req: Dict[str, Any], *, story: bool = False) -> str:
    """One requirement block. The bracketed id in the heading drives the UI badge / graph sync."""
    head = f"#### [{req['req_id']}] {req.get('statement', '')[:70].rstrip()}"
    if story:
        actor = (req.get("actors") or ["a user"])[0]
        body = [
            head,
            f"**As** {actor}, **I want** {req.get('statement', '')}"
            + (f" **so that** {req['rationale']}." if req.get("rationale") else "."),
        ]
    else:
        body = [head, f"The system **SHALL** {req.get('statement', '')}"]
    body.extend(_attr_lines(req))
    ac = _acceptance_md(req)
    if ac:
        body.append(ac)
    body.append(_traceability_md(req))
    return "\n".join(body)


def render_requirement_group(requirements: List[Dict[str, Any]], *, story: bool = False) -> str:
    """Render a list of requirement records, or a placeholder when empty."""
    if not requirements:
        return "_No requirements in this category._"
    return "\n\n".join(render_requirement(r, story=story) for r in requirements)


def rtm_table(ctx: RenderContext) -> str:
    """Requirements Traceability Matrix as a Markdown table (req ↔ graph nodes ↔ thread ↔ evidence)."""
    if not ctx.rtm:
        return "_No requirements to trace._"
    header = "| Requirement | Graph nodes | Thread | Meeting evidence |\n|---|---|---|---|"
    rows = [
        f"| [{r['req_id']}] | {len(r.get('graph_node_ids') or [])} | {r.get('thread_id', '')} | "
        f"{', '.join('#' + str(x) for x in (r.get('source_rowids') or [])) or '—'} |"
        for r in ctx.rtm
    ]
    return header + "\n" + "\n".join(rows)


def verification_matrix(ctx: RenderContext) -> str:
    """Qualification/verification matrix: each requirement to its verification method."""
    if not ctx.requirements:
        return "_No requirements to verify._"
    header = "| Requirement | Verification Method |\n|---|---|"
    rows = [
        f"| [{r['req_id']}] | {_VERIFICATION.get(r.get('verification_method', 'inspection'), 'Inspection')} |"
        for r in ctx.requirements
    ]
    return header + "\n" + "\n".join(rows)


def open_items_md(ctx: RenderContext) -> str:
    """Open Work Items appendix (TBD / TBR), or a note that there are none."""
    if not ctx.open_items:
        return "_No open items._"
    rows = [
        f"- **{oi.get('id', '')}** ({oi.get('kind', 'TBD')}): {oi.get('text', '')}"
        + (f" _(ref {oi['item_id']})_" if oi.get("item_id") else "")
        for oi in ctx.open_items
    ]
    return "\n".join(rows)


class SrsTemplate:
    """Base class for a standard-specific SRS layout."""

    key: str = ""
    title: str = ""

    def sections(self) -> List[Section]:  # pragma: no cover - overridden
        raise NotImplementedError
