"""Shared pieces of the SRS templates: the ReACT agent writes every chapter, requirement blocks and the verification matrix are serialized from the records."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Callable, Dict, List, Optional

from app.services.report.react_writer import write_section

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
        # Not rendered any more; requirements_sync still reads them in documents written before.
        "traceability": "Traceability", "thread": "thread",
        "then": "Then", "refDocs": "Reference documents", "definitions": "Definitions & Key Terms",
        "reqCol": "Requirement", "categoryCol": "Category",
        "verifCol": "Verification Method", "noneCat": "_No requirements in this category._",
        "noTrace": "_No requirements to trace._", "noVerify": "_No requirements to verify._",
        "noOpen": "_No open items._", "subject": "the system", "modal": "SHALL",
        # User-story line: **As** <actor>, **I want** the system to <statement> **so that** <rationale>.
        "storyAs": "As", "storyWant": "I want", "storyLead": "the system to", "storySo": "so that",
        "storyActor": "a user",
        "notApplicable": "_Not applicable — no such requirement was raised (TBD)._",
        "notApplicableList": "Not applicable in this release:",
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
        "traceability": "Truy vết", "thread": "luồng",
        "then": "Thì", "refDocs": "Tài liệu tham chiếu", "definitions": "Định nghĩa & thuật ngữ",
        "reqCol": "Yêu cầu", "categoryCol": "Danh mục",
        "verifCol": "Phương pháp kiểm chứng", "noneCat": "_Không có yêu cầu trong mục này._",
        "noTrace": "_Không có yêu cầu để truy vết._", "noVerify": "_Không có yêu cầu để kiểm chứng._",
        "noOpen": "_Không có hạng mục tồn đọng._", "subject": "hệ thống", "modal": "phải",
        "storyAs": "Là", "storyWant": "tôi muốn", "storyLead": "hệ thống", "storySo": "để",
        "storyActor": "người dùng",
        "notApplicable": "_Không áp dụng — không có yêu cầu thuộc mục này (TBD)._",
        "notApplicableList": "Không áp dụng trong bản này:",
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
    llm: Any = None  # LLMClient the agent writes with
    tools: Dict[str, Any] = field(default_factory=dict)  # ReACT tools the agent gathers facts with
    previous: List[str] = field(default_factory=list)  # chapters written so far, for the next chapter's context
    outline: List[str] = field(default_factory=list)  # the document's chapter titles, so no chapter invents another layout
    on_step: Optional[Callable[[str, Dict[str, Any]], None]] = None


@dataclass
class Section:
    """One top-level SRS chapter: its title from the standard and the renderer that writes its body."""

    title: str
    render: Callable[[RenderContext], str]
    anchor: str = ""
    vi_title: str = ""

    def __post_init__(self) -> None:
        # The anchor always comes from the English title so links survive a change of document language.
        if not self.anchor:
            self.anchor = slug(self.title)

    def title_for(self, lang: str) -> str:
        """Chapter heading in the document language, English when no translation exists."""
        return self.vi_title if lang == "vi" and self.vi_title else self.title


_TITLE_CLAUSE = re.compile(r"[.;:]\s")
# Vietnamese / English modal verbs that already make a statement a requirement sentence.
_MODALS = ("shall", "must", "will", "phải", "cần", "có thể")


def _short_title(statement: str) -> str:
    """A short heading from a statement: its first clause, cut on a word boundary."""
    text = " ".join((statement or "").split())
    clause = _TITLE_CLAUSE.split(text, 1)[0]
    if len(clause) > 80:
        clause = clause[:80].rsplit(" ", 1)[0]
    return clause


def requirement_line(statement: str, lang: str) -> str:
    """The requirement sentence, adding a '<subject> <modal>' lead-in only when the statement lacks one."""
    text = (statement or "").strip()
    low = text.lower()
    lb = labels(lang)
    if any(m in low[:90] for m in _MODALS) or low.startswith(lb["subject"]):
        return text
    subject = lb["subject"][:1].upper() + lb["subject"][1:]
    return f"{subject} **{lb['modal']}** {text}"


def _attr_lines(req: Dict[str, Any], lang: str) -> List[str]:
    """Substantive attributes only; priority, verification and traceability live in their own chapters."""
    lb = labels(lang)
    crit = _CRITICALITY.get(lang, _CRITICALITY["en"])
    lines: List[str] = []
    if req.get("priority") == "must":
        lines.append(f"- *{crit['must']}*")
    if req.get("rationale"):
        lines.append(f"- **{lb['rationale']}:** {truncate(req['rationale'], 220)}")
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
        f"  - *{lb['given']}* {ac.get('given', '')}"
        + (f" *{lb['when']}* {ac['when']}" if ac.get("when") else "")
        + f" *{lb['then']}* {ac.get('then', '')}"
        for ac in acs
    ]
    return f"- **{lb['acceptance']}:**\n" + "\n".join(rows)


def render_requirement(req: Dict[str, Any], *, story: bool = False, lang: str = "en") -> str:
    """One requirement block; the bracketed heading id drives the UI badge and graph sync."""
    # A record added in the editor has no title, so its statement names it.
    head = f"#### [{req['req_id']}] {req.get('title') or _short_title(req.get('statement', ''))}"
    if story:
        lb = labels(lang)
        actor = (req.get("actors") or [lb["storyActor"]])[0]
        # The statement is a bare predicate, so the story wants the system to do it.
        body = [
            head,
            f"**{lb['storyAs']}** {actor}, **{lb['storyWant']}** {lb['storyLead']} {req.get('statement', '')}"
            + (f" **{lb['storySo']}** {req['rationale']}." if req.get("rationale") else "."),
        ]
    else:
        body = [head, requirement_line(req.get("statement", ""), lang)]
    body.extend(_attr_lines(req, lang))
    if req.get("scope") in {"required", "optional"}:
        scope_label, values = ("Phạm vi", {"required": "bắt buộc", "optional": "tùy chọn"}) if lang == "vi" else (
            "Product scope", {"required": "required", "optional": "optional"})
        body.append(f"- **{scope_label}:** {values[req['scope']]}")
    ac = _acceptance_md(req, lang)
    if ac:
        body.append(ac)
    return "\n".join(body)


def render_open_items(ctx: RenderContext) -> str:
    """Render the same decisions exposed in the report's structured payload."""
    return open_items_markdown(ctx.open_items, ctx.lang)


def open_items_markdown(issues: List[Dict[str, Any]], lang: str) -> str:
    if not issues:
        return "Không có mục còn mở được ghi nhận." if lang == "vi" else "No open items are recorded."
    lines = []
    for issue in issues:
        target = ", ".join(filter(None, [issue.get("req_id"), *issue.get("related_req_ids", [])])) or issue.get("thread_id")
        source = ", ".join(f"T{rowid}" for rowid in issue.get("source_rowids", []))
        context = " · ".join(value for value in (target, source) if value)
        text = " ".join(issue["text"].split())
        lines.append(f"- **{issue['id']} ({issue['kind']})** {text}" + (f" ({context})" if context else ""))
    return "\n".join(lines)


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


Renderer = Callable[[RenderContext], str]

# Record fields the agent writes from; thread, graph and transcript links are bookkeeping, not product content.
_RECORD_FIELDS = ("req_id", "kind", "categories", "priority", "scope", "status", "statement", "rationale", "actors", "states_modes",
                  "data_entities", "constraints", "interfaces", "acceptance_criteria", "verification_method")


def _json_lines(rows: List[Dict[str, Any]]) -> str:
    return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) or "(none)"


MATRIX_MARKER = "[[MATRIX]]"
# A placement line the agent writes: the requirement marker alone, possibly as a list item.
_PLACEMENT = re.compile(r"^[-*+\s]*\[\[REQ:\s*([^\]\s]+)\s*\]\][\s.]*$")


def _placement_note(placed: Optional[List[Dict[str, Any]]], matrix: bool) -> str:
    """What this chapter places: its requirement blocks, the verification matrix, or neither."""
    notes = []
    if placed is not None:
        ids = ", ".join(r["req_id"] for r in placed) or "none"
        notes.append(f"This chapter carries the blocks of these {len(placed)} requirements: {ids}. They are inserted "
                     "from the records: put a line holding only [[REQ:<req_id>]] where each one belongs, and do not "
                     "write a requirement's statement or attributes yourself.")
    if matrix:
        notes.append(f"The verification matrix is inserted from the records: put a line holding only {MATRIX_MARKER} "
                     "where it belongs.")
    return " ".join(notes) or ("Requirement blocks and the verification matrix belong to other chapters; refer to a "
                               "requirement as [<req_id>].")


def chapter_context(ctx: RenderContext, note: str = "") -> str:
    """The input a chapter is written from: the outline, the product, its requirements, the open items and what it places."""
    p = ctx.project
    records = [{k: r[k] for k in _RECORD_FIELDS if r.get(k)} for r in ctx.requirements]
    glossary = [{"term": g.get("name"), "definition": g.get("summary")} for g in p.get("glossary") or []]
    open_items = [{k: v for k, v in {"id": oi.get("id"), "kind": oi.get("kind"), "text": oi.get("text"),
                                     "requirement": oi.get("req_id")}.items() if v} for oi in ctx.open_items]
    open_text = (
        f"Open items (TBD / TBR), one JSON object per line:\n{_json_lines(open_items)}" if open_items else
        "Open items (TBD / TBR): none."
    )
    return (
        f"This document's chapters, in order: {'; '.join(ctx.outline) or 'N/A'}\n\n"
        f"Product name: {ctx.project_name}\n"
        f"Product brief: {p.get('summary') or 'N/A'}\n"
        f"Reference documents: {', '.join(p.get('source_documents') or []) or 'N/A'}\n\n"
        f"Glossary, one JSON object per line:\n{_json_lines(glossary)}\n\n"
        f"Requirements, one JSON object per line:\n{_json_lines(records)}\n\n"
        f"{open_text}\n\n"
        f"{note}"
    ).strip()


def fill_records(text: str, ctx: RenderContext, reqs: List[Dict[str, Any]], *, story: bool = False,
                 matrix: bool = False) -> str:
    """The agent's chapter with each placement line replaced by its requirement block and the matrix marker by the matrix."""
    by_id = {r["req_id"]: r for r in reqs}
    placed: set = set()
    has_matrix = False
    out: List[str] = []
    for line in text.split("\n"):
        m = _PLACEMENT.match(line)
        if m:
            # An id outside this chapter's records, or a second placement, has no block to show.
            if m.group(1) in by_id and m.group(1) not in placed:
                placed.add(m.group(1))
                out += ["", render_requirement(by_id[m.group(1)], story=story, lang=ctx.lang), ""]
            continue
        if matrix and not has_matrix and line.strip() == MATRIX_MARKER:
            has_matrix = True
            out += ["", verification_matrix(ctx), ""]
            continue
        out.append(line)
    # The editor reads requirements back from the document, so a record the agent did not place still gets its block.
    for r in reqs:
        if r["req_id"] not in placed:
            out += ["", render_requirement(r, story=story, lang=ctx.lang)]
    if matrix and not has_matrix:
        out += ["", verification_matrix(ctx)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def agent_chapter(instruction: str, *, blocks: Optional[Callable[[RenderContext], List[Dict[str, Any]]]] = None,
                  story: bool = False, matrix: bool = False) -> Renderer:
    """A chapter the ReACT agent writes; requirement blocks and the matrix it places are filled from the records."""
    def render(ctx: RenderContext) -> str:
        placed = blocks(ctx) if blocks else None
        text = write_section(
            ctx.llm,
            instruction=instruction,
            grounding=chapter_context(ctx, _placement_note(placed, matrix)),
            previous="\n\n".join(ctx.previous),
            tools=ctx.tools,
            lang=ctx.lang,
            on_step=ctx.on_step,
            max_tokens=6000,
        )
        if placed is None and not matrix:
            return text
        return fill_records(text, ctx, placed or [], story=story, matrix=matrix)
    return render


class SrsTemplate:
    """Base class for a standard-specific SRS layout."""

    key: str = ""
    title: str = ""
    vi_title: str = ""

    def title_for(self, lang: str) -> str:
        """Document title in the document language, English when no translation exists."""
        return self.vi_title if lang == "vi" and self.vi_title else self.title

    def sections(self) -> List[Section]:  # pragma: no cover - overridden
        raise NotImplementedError
