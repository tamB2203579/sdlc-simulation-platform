"""Shared building blocks for SRS standard templates (NASA / IEEE / Agile).

A template is an ordered list of ``Section``s; each renders Markdown from a ``RenderContext``.
Requirement content is rendered deterministically from the numbered requirement records (so the SHALL
text, attributes and traceability come straight from the grounded ``RequirementSet``); only the
narrative prose sections call the LLM, and those fall back to a plain summary if the call fails, so a
report is always produced. Requirement headings carry the bracketed ``[SRS-<DOMAIN>-NNN]`` id that the
report editor turns into clickable badges for the two-way graph sync.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Callable, Dict, List

from app.services.report.section_map import Subsection, distinct_states, group_by
from app.utils.llm_client import LLMResponseError

_SLUG_NON_WORD = re.compile(r"[^a-z0-9]+")

# Meeting priority -> precedence/criticality wording, per document language.
_CRITICALITY = {
    "en": {"must": "Critical (Must)", "should": "Major (Should)", "could": "Minor (Could)", "unknown": "TBD"},
    "vi": {"must": "Bắt buộc", "should": "Nên có", "could": "Có thể", "unknown": "Chưa rõ"},
}
_VERIFICATION = {
    "en": {"test": "Test", "demonstration": "Demonstration", "inspection": "Inspection", "analysis": "Analysis"},
    "vi": {"test": "Kiểm thử", "demonstration": "Trình diễn", "inspection": "Rà soát", "analysis": "Phân tích"},
}

# UI labels per document language so the prose and the structural labels never mix languages.
LABELS = {
    "en": {
        "rationale": "Rationale", "priority": "Priority", "verification": "Verification", "kind": "Kind",
        "actors": "Actors", "states": "states", "tags": "tags", "data": "data", "constraint": "Constraint",
        "interface": "Interface", "acceptance": "Acceptance criteria", "given": "Given", "when": "When",
        "then": "Then", "traceability": "Traceability", "thread": "thread", "nodes": "graph node(s)",
        "noGraph": "no graph link", "refDocs": "Reference documents", "definitions": "Definitions & Key Terms",
        "reqCol": "Requirement", "graphCol": "Graph nodes", "threadCol": "Thread", "evidenceCol": "Meeting evidence",
        "verifCol": "Verification Method", "noneCat": "_No requirements in this category._",
        "noTrace": "_No requirements to trace._", "noVerify": "_No requirements to verify._",
        "noOpen": "_No open items._", "subject": "the system", "modal": "SHALL",
        "notApplicable": "_Not applicable — no such requirement was raised (TBD)._",
        "statesIntro": "The CSCI operates in the following states and modes:",
        "noStates": "_No distinct states or modes were specified._",
        "critIntro": "Requirement precedence and criticality, by level:",
        "groups": {
            "functional": "Functional Requirements", "interface": "Interface Requirements",
            "data": "Data Requirements", "quality": "Quality & Performance Requirements",
            "constraint": "Constraints",
        },
    },
    "vi": {
        "rationale": "Lý do", "priority": "Ưu tiên", "verification": "Kiểm chứng", "kind": "Loại",
        "actors": "Tác nhân", "states": "trạng thái", "tags": "nhãn", "data": "dữ liệu", "constraint": "Ràng buộc",
        "interface": "Giao diện", "acceptance": "Tiêu chí chấp nhận", "given": "Khi", "when": "Lúc",
        "then": "Thì", "traceability": "Truy vết", "thread": "luồng", "nodes": "nút đồ thị",
        "noGraph": "không liên kết đồ thị", "refDocs": "Tài liệu tham chiếu", "definitions": "Định nghĩa & thuật ngữ",
        "reqCol": "Yêu cầu", "graphCol": "Nút đồ thị", "threadCol": "Luồng", "evidenceCol": "Bằng chứng họp",
        "verifCol": "Phương pháp kiểm chứng", "noneCat": "_Không có yêu cầu trong mục này._",
        "noTrace": "_Không có yêu cầu để truy vết._", "noVerify": "_Không có yêu cầu để kiểm chứng._",
        "noOpen": "_Không có hạng mục tồn đọng._", "subject": "hệ thống", "modal": "phải",
        "notApplicable": "_Không áp dụng — không có yêu cầu thuộc mục này (TBD)._",
        "statesIntro": "CSCI hoạt động trong các trạng thái và chế độ sau:",
        "noStates": "_Không có trạng thái hay chế độ riêng biệt nào được xác định._",
        "critIntro": "Thứ tự ưu tiên và mức quan trọng của yêu cầu, theo cấp:",
        "groups": {
            "functional": "Yêu cầu chức năng", "interface": "Yêu cầu giao diện",
            "data": "Yêu cầu dữ liệu", "quality": "Yêu cầu chất lượng & hiệu năng",
            "constraint": "Ràng buộc",
        },
    },
}


def labels(lang: str) -> Dict[str, Any]:
    """Label set for a document language, defaulting to English."""
    return LABELS.get(lang, LABELS["en"])


def slug(title: str) -> str:
    """A URL/anchor-safe slug for a heading."""
    return _SLUG_NON_WORD.sub("-", (title or "").lower()).strip("-") or "section"


def truncate(text: str, limit: int) -> str:
    """Collapse whitespace and cut to `limit` characters on a word boundary with an ellipsis."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


_NON_TERM = re.compile(r"^(requirement|req)\b", re.IGNORECASE)
_HONORIFIC = re.compile(r"^(dr|mr|mrs|ms|prof|mx|sir|madam)\.?\s", re.IGNORECASE)
# A credential/degree after a comma, e.g. "Sofia García, RN, CPHIMS" or "..., PhD".
_CREDENTIAL = re.compile(r",\s*([A-Z]{2,}|[A-Z][a-z]*\.)")


def _is_person(name: str, stakeholder_names: set) -> bool:
    """True when a glossary entry is actually a participant's name, not a domain term."""
    low = name.lower()
    if low in stakeholder_names:
        return True
    if _HONORIFIC.match(name) or _CREDENTIAL.search(name):
        return True
    return any(low in sn or sn in low for sn in stakeholder_names if sn)


def curated_glossary(project: Dict[str, Any], limit: int = 12, maxlen: int = 140) -> List[str]:
    """Short, de-duplicated domain terms for a Definitions section.

    The raw graph glossary holds whole node summaries, entries like "requirement #1", and participant
    names. Dumping them verbatim bloats the document and leaks person names; this keeps only concise
    domain terms, one short line each.
    """
    stakeholder_names = {
        str(s.get("name") or "").strip().lower()
        for s in (project.get("stakeholders") or [])
        if s.get("name")
    }
    seen: set = set()
    out: List[str] = []
    for g in project.get("glossary") or []:
        name = str(g.get("name") or "").strip()
        summary = truncate(str(g.get("summary") or ""), maxlen)
        key = name.lower()
        if not name or not summary or key in seen:
            continue
        # Skip non-term dumps, over-long names, and participant names.
        if _NON_TERM.match(name) or len(name) > 40 or len(name.split()) > 5 or _is_person(name, stakeholder_names):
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
    lang: str = "en"  # document language ("en" | "vi"); labels follow it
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


# Sentences about how the document was produced, not about the product — stripped from the grounding.
_META_SENTENCE = re.compile(
    r"(simulat|workshop|ontolog|knowledge graph|\bSRS\b|requirements?[ -]analysis|produce a complete|"
    r"fallback type|entity[- ]relation|edge definition|the agent|this document)",
    re.IGNORECASE,
)


def clean_product_summary(summary: str) -> str:
    """Drop meta sentences (about the workshop/ontology/document) so only product description remains."""
    sentences = re.split(r"(?<=[.!?])\s+", summary or "")
    kept = [s.strip() for s in sentences if s.strip() and not _META_SENTENCE.search(s)]
    return " ".join(kept).strip()


def llm_narrative(ctx: RenderContext, instruction: str, grounding: str, fallback: str) -> str:
    """One or two grounded paragraphs of prose; falls back to `fallback` if the LLM is unavailable."""
    if ctx.llm is None:
        return fallback
    lang_name = "Vietnamese" if ctx.lang == "vi" else "English"
    system = (
        "You write one section of a Software Requirements Specification about a software product. "
        "Use only the grounding provided; do not invent facts, figures, laws or product names. "
        "Describe the product and its purpose. Do NOT mention the requirements workshop, the simulation, the "
        "meeting, the ontology, the knowledge graph, any prompt, or how this document was produced. "
        f"Write plain prose with no Markdown headings, in {lang_name}. Be concise and factual."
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


def project_grounding(ctx: RenderContext) -> str:
    """Product-focused grounding: a cleaned description, stakeholders and the real capabilities.

    It deliberately omits the raw brief's meta text, the ontology and the glossary so the narrative does
    not parrot "simulate a workshop", ontology descriptions or participant names.
    """
    p = ctx.project
    stakeholders = "; ".join(
        f"{s.get('name') or s.get('role')} ({s.get('role')})" for s in (p.get("stakeholders") or [])
    )
    capabilities = [truncate(r.get("statement", ""), 120) for r in ctx.requirements[:8] if r.get("statement")]
    caps_text = "\n".join(f"- {c}" for c in capabilities) or "N/A"
    return (
        f"Product name: {ctx.project_name}\n"
        f"Product description: {clean_product_summary(p.get('summary') or '') or 'N/A'}\n"
        f"Stakeholders: {stakeholders or 'N/A'}\n"
        f"Key capabilities (from the requirements):\n{caps_text}"
    )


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


_TITLE_CLAUSE = re.compile(r"[.;:]\s")
# Vietnamese / English modal verbs that already make a statement a requirement sentence.
_MODALS = ("shall", "must", "will", "phải", "cần", "có thể")


def _short_title(statement: str) -> str:
    """A meaningful short heading from a statement: its first clause, cut on a word boundary with no
    mid-word ellipsis."""
    text = " ".join((statement or "").split())
    clause = _TITLE_CLAUSE.split(text, 1)[0]
    if len(clause) > 80:
        clause = clause[:80].rsplit(" ", 1)[0]
    return clause


def requirement_line(statement: str, lang: str) -> str:
    """The requirement sentence. Normalized statements are already full sentences, so render them
    verbatim; only add a '<subject> <modal>' lead-in when the statement lacks its own, in the document's
    language (avoids 'The system SHALL Hệ thống phải ...')."""
    text = (statement or "").strip()
    low = text.lower()
    lb = labels(lang)
    if any(m in low[:90] for m in _MODALS) or low.startswith(lb["subject"]):
        return text
    subject = lb["subject"][:1].upper() + lb["subject"][1:]
    return f"{subject} **{lb['modal']}** {text}"


def _attr_lines(req: Dict[str, Any], lang: str) -> List[str]:
    """Compact attribute lines (one meta line, extras only if present), in the document language."""
    lb = labels(lang)
    crit = _CRITICALITY.get(lang, _CRITICALITY["en"])
    verif = _VERIFICATION.get(lang, _VERIFICATION["en"])
    lines: List[str] = []
    if req.get("rationale"):
        lines.append(f"- **{lb['rationale']}:** {truncate(req['rationale'], 220)}")
    lines.append(
        f"- **{lb['priority']}:** {crit.get(req.get('priority', 'unknown'), crit['unknown'])}"
        f" · **{lb['verification']}:** {verif.get(req.get('verification_method', 'inspection'), verif['inspection'])}"
        f" · **{lb['kind']}:** {req.get('kind', 'functional')}"
    )
    if req.get("actors"):
        lines.append(f"- **{lb['actors']}:** {', '.join(req['actors'])}")
    extras: List[str] = []
    if req.get("states_modes"):
        extras.append(f"{lb['states']}: " + ", ".join(req["states_modes"]))
    if req.get("categories"):
        extras.append(f"{lb['tags']}: " + ", ".join(req["categories"]))
    if req.get("data_entities"):
        extras.append(f"{lb['data']}: " + ", ".join(req["data_entities"]))
    if extras:
        lines.append("- " + " · ".join(extras))
    for c in req.get("constraints") or []:
        lines.append(f"- **{lb['constraint']}:** {truncate(c.get('text', ''), 200)}")
    for iface in req.get("interfaces") or []:
        lines.append(f"- **{lb['interface']}:** {iface.get('name', '')} — {truncate(iface.get('purpose', ''), 120)}")
    return lines


def _acceptance_md(req: Dict[str, Any], lang: str) -> str:
    """Given/When/Then acceptance criteria as a sub-block, or empty."""
    acs = req.get("acceptance_criteria") or []
    if not acs:
        return ""
    lb = labels(lang)
    rows = [
        f"  - *{lb['given']}* {ac.get('given', '')} *{lb['when']}* {ac.get('when', '')} *{lb['then']}* {ac.get('then', '')}"
        for ac in acs
    ]
    return f"- **{lb['acceptance']}:**\n" + "\n".join(rows)


def _traceability_md(req: Dict[str, Any], lang: str) -> str:
    """Traceability line linking the requirement to graph nodes and its meeting thread."""
    lb = labels(lang)
    nodes = req.get("graph_node_ids") or []
    node_part = f"{len(nodes)} {lb['nodes']}" if nodes else lb["noGraph"]
    return f"- **{lb['traceability']}:** {lb['thread']} {req.get('thread_id', '?')} · {node_part}"


def render_requirement(req: Dict[str, Any], *, story: bool = False, lang: str = "en") -> str:
    """One requirement block. The bracketed id in the heading drives the UI badge / graph sync."""
    head = f"#### [{req['req_id']}] {_short_title(req.get('statement', ''))}"
    if story:
        actor = (req.get("actors") or ["a user"])[0]
        body = [
            head,
            f"**As** {actor}, **I want** {req.get('statement', '')}"
            + (f" **so that** {req['rationale']}." if req.get("rationale") else "."),
        ]
    else:
        body = [head, requirement_line(req.get("statement", ""), lang)]
    body.extend(_attr_lines(req, lang))
    ac = _acceptance_md(req, lang)
    if ac:
        body.append(ac)
    body.append(_traceability_md(req, lang))
    return "\n".join(body)


def render_requirement_group(
    requirements: List[Dict[str, Any]], *, story: bool = False, lang: str = "en"
) -> str:
    """Render a list of requirement records, or a placeholder when empty."""
    if not requirements:
        return labels(lang)["noneCat"]
    return "\n\n".join(render_requirement(r, story=story, lang=lang) for r in requirements)


def render_subsections(
    ctx: RenderContext,
    schema: List[Subsection],
    classifier: Callable[[Dict[str, Any]], str],
    *,
    prefix: str = "",
    story: bool = False,
    special: Dict[str, Callable[["RenderContext"], str]] | None = None,
) -> str:
    """Render every subsection of a standard's schema in order, so mandated subsections always appear.

    Each requirement bucket renders its requirements; a bucket with no requirements renders the
    "not applicable" placeholder instead of being dropped. ``special`` supplies bodies for derived
    subsections (states/modes, criticality) whose content is computed from the whole set rather than
    bucketed. ``prefix`` numbers the subsections, e.g. prefix="3" gives "3.1 …", "3.2 …".
    """
    special = special or {}
    buckets = group_by(ctx.requirements, classifier, schema)
    lb = labels(ctx.lang)
    out: List[str] = []
    for idx, (key, en_title, vi_title) in enumerate(schema, start=1):
        number = f"{prefix}.{idx} " if prefix else ""
        title = vi_title if ctx.lang == "vi" else en_title
        out.append(f"### {number}{title}")
        if key in special:
            out.append(special[key](ctx) or lb["notApplicable"])
        else:
            reqs = buckets.get(key) or []
            out.append(render_requirement_group(reqs, story=story, lang=ctx.lang) if reqs else lb["notApplicable"])
    return "\n\n".join(out)


def states_modes_md(ctx: RenderContext) -> str:
    """The distinct operational states and modes referenced by the requirements (NASA §3.1)."""
    lb = labels(ctx.lang)
    states = distinct_states(ctx.requirements)
    if not states:
        return lb["noStates"]
    return lb["statesIntro"] + "\n" + "\n".join(f"- {s}" for s in states)


def criticality_md(ctx: RenderContext) -> str:
    """Requirement precedence and criticality grouped by level (NASA §3.18)."""
    lb = labels(ctx.lang)
    crit = _CRITICALITY.get(ctx.lang, _CRITICALITY["en"])
    groups: Dict[str, List[str]] = {}
    for r in ctx.requirements:
        groups.setdefault(r.get("priority", "unknown"), []).append(r.get("req_id", "?"))
    rows = [
        f"- **{crit[level]}:** " + ", ".join(f"[{i}]" for i in groups[level])
        for level in ("must", "should", "could", "unknown")
        if groups.get(level)
    ]
    if not rows:
        return lb["notApplicable"]
    return lb["critIntro"] + "\n" + "\n".join(rows)


def rtm_table(ctx: RenderContext) -> str:
    """Requirements Traceability Matrix as a Markdown table (req ↔ graph nodes ↔ thread ↔ evidence)."""
    lb = labels(ctx.lang)
    if not ctx.rtm:
        return lb["noTrace"]
    header = f"| {lb['reqCol']} | {lb['graphCol']} | {lb['threadCol']} | {lb['evidenceCol']} |\n|---|---|---|---|"
    rows = [
        f"| [{r['req_id']}] | {len(r.get('graph_node_ids') or [])} | {r.get('thread_id', '')} | "
        f"{', '.join('#' + str(x) for x in (r.get('source_rowids') or [])) or '—'} |"
        for r in ctx.rtm
    ]
    return header + "\n" + "\n".join(rows)


def verification_matrix(ctx: RenderContext) -> str:
    """Qualification/verification matrix: each requirement to its verification method."""
    lb = labels(ctx.lang)
    verif = _VERIFICATION.get(ctx.lang, _VERIFICATION["en"])
    if not ctx.requirements:
        return lb["noVerify"]
    header = f"| {lb['reqCol']} | {lb['verifCol']} |\n|---|---|"
    rows = [
        f"| [{r['req_id']}] | {verif.get(r.get('verification_method', 'inspection'), verif['inspection'])} |"
        for r in ctx.requirements
    ]
    return header + "\n" + "\n".join(rows)


def open_items_md(ctx: RenderContext) -> str:
    """Open Work Items appendix (TBD / TBR), or a note that there are none."""
    if not ctx.open_items:
        return labels(ctx.lang)["noOpen"]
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
