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


def truncate(text: str, limit: int) -> str:
    """Collapse whitespace and cut to `limit` characters on a word boundary with an ellipsis."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


_NON_TERM = re.compile(r"^(requirement|req)\b", re.IGNORECASE)


def curated_glossary(project: Dict[str, Any], limit: int = 12, maxlen: int = 140) -> List[str]:
    """Short, de-duplicated domain terms for a Definitions section.

    The raw graph glossary holds whole node summaries (and entries like "requirement #1"); dumping them
    verbatim bloats the document. This keeps only concise named terms, one short line each.
    """
    seen: set = set()
    out: List[str] = []
    for g in project.get("glossary") or []:
        name = str(g.get("name") or "").strip()
        summary = truncate(str(g.get("summary") or ""), maxlen)
        key = name.lower()
        if not name or not summary or key in seen:
            continue
        # Skip non-term dumps: "requirement #1", sentence-like or over-long names.
        if _NON_TERM.match(name) or len(name) > 40 or len(name.split()) > 5:
            continue
        seen.add(key)
        out.append(f"- **{name}:** {summary}")
        if len(out) >= limit:
            break
    return out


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
        f"{g.get('name')}: {truncate(str(g.get('summary') or ''), 80)}"
        for g in (p.get("glossary") or [])[:10] if g.get("name")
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
    """Compact attribute lines shared by the standard templates (one meta line, extras only if present)."""
    lines: List[str] = []
    if req.get("rationale"):
        lines.append(f"- **Why:** {truncate(req['rationale'], 220)}")
    lines.append(
        f"- **Priority:** {_CRITICALITY.get(req.get('priority', 'unknown'), 'TBD')}"
        f" · **Verification:** {_VERIFICATION.get(req.get('verification_method', 'inspection'), 'Inspection')}"
        f" · **Kind:** {req.get('kind', 'functional')}"
    )
    if req.get("actors"):
        lines.append(f"- **Actors:** {', '.join(req['actors'])}")
    extras: List[str] = []
    if req.get("states_modes"):
        extras.append("states: " + ", ".join(req["states_modes"]))
    if req.get("categories"):
        extras.append("tags: " + ", ".join(req["categories"]))
    if req.get("data_entities"):
        extras.append("data: " + ", ".join(req["data_entities"]))
    if extras:
        lines.append("- " + " · ".join(extras))
    for c in req.get("constraints") or []:
        lines.append(f"- **Constraint:** {truncate(c.get('text', ''), 200)}")
    for iface in req.get("interfaces") or []:
        lines.append(f"- **Interface:** {iface.get('name', '')} — {truncate(iface.get('purpose', ''), 120)}")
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


def _shall_statement(statement: str) -> str:
    """Render the statement as a SHALL requirement, avoiding a double 'The system shall' when the
    normalized statement already contains its own SHALL wording."""
    text = (statement or "").strip()
    if "shall" in text.lower()[:60]:
        return text
    return f"The system **SHALL** {text}"


def render_requirement(req: Dict[str, Any], *, story: bool = False) -> str:
    """One requirement block. The bracketed id in the heading drives the UI badge / graph sync."""
    head = f"#### [{req['req_id']}] {truncate(req.get('statement', ''), 70)}"
    if story:
        actor = (req.get("actors") or ["a user"])[0]
        body = [
            head,
            f"**As** {actor}, **I want** {req.get('statement', '')}"
            + (f" **so that** {req['rationale']}." if req.get("rationale") else "."),
        ]
    else:
        body = [head, _shall_statement(req.get("statement", ""))]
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
