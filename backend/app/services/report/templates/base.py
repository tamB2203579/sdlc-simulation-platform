"""Shared building blocks for SRS templates; the ReACT agent writes every chapter, the deterministic renderers are its fallback."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Callable, Dict, List, Optional

from app.services.report.react_writer import write_section
from app.services.report.section_map import Subsection, distinct_states, group_by
from app.utils.language import detect_language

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


def curated_glossary(project: Dict[str, Any], limit: int = 12, maxlen: int = 140, lang: str = "") -> List[str]:
    """Short, de-duplicated domain terms for Definitions, without participant names or how the term came up."""
    names = participants(project)
    stakeholder_names = {n.lower() for n in names}
    seen: set = set()
    out: List[str] = []
    for g in project.get("glossary") or []:
        name = str(g.get("name") or "").strip()
        # Graph summaries also record the meeting that mentioned the term; only the definition stays.
        summary = truncate(without_elicitation(str(g.get("summary") or ""), names), maxlen)
        key = name.lower()
        if not name or not summary or key in seen:
            continue
        # Skip non-term dumps, over-long names, and participant names.
        if (_NON_TERM.match(name) or _ELICITATION.search(name) or len(name) > 40 or len(name.split()) > 5
                or _is_person(name, stakeholder_names)):
            continue
        # A term named or defined in another language mixes languages; English names inside a
        # Vietnamese SRS are normal technical terms, so only a Vietnamese name in an English SRS is dropped.
        if lang and (detect_language(summary) != lang or (lang == "en" and detect_language(name) == "vi")):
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
    tools: Dict[str, Any] = field(default_factory=dict)  # ReACT tools; empty means the deterministic fallback
    previous: List[str] = field(default_factory=list)  # chapters written so far, for the next chapter's context
    on_step: Optional[Callable[[str, Dict[str, Any]], None]] = None


@dataclass
class Section:
    """One top-level SRS chapter: a title plus a renderer returning its Markdown body."""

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


# Sentences about how the document was produced, not about the product — stripped from the grounding.
_META_SENTENCE = re.compile(
    r"(simulat|workshop|ontolog|knowledge graph|\bSRS\b|requirements?[ -]analysis|produce a complete|"
    r"fallback type|entity[- ]relation|edge definition|the agent|this document)",
    re.IGNORECASE,
)


# Traces of how a requirement was elicited (who said it, in which meeting, thread or graph), not of the product.
_ELICITATION = re.compile(
    r"\b(meetings?|workshops?|transcripts?|knowledge graph|simulation|business analysts?|domain experts?)\b"
    r"|(?-i:\bBA\b)|cuộc họp|buổi họp|biên bản|đồ thị tri thức|mô phỏng|nhà phân tích nghiệp vụ"
    r"|chuyên gia (?:miền|lĩnh vực|nghiệp vụ)|(?<![\w&/])#\s*\d+\b|\b20\d\d-\d\d-\d\d\b"
    r"|\((?:BA|Customer|Domain Expert|Khách hàng)\)|\b(?:he|she|they) (?:also )?(?:asked|proposed|said|noted)\b"
    r"|\bround \d+\b|\bvòng \d+\b",
    re.IGNORECASE,
)
_LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def participants(project: Dict[str, Any]) -> List[str]:
    """Names of the people the requirements were elicited from."""
    return [str(s.get("name") or "").strip() for s in project.get("stakeholders") or [] if s.get("name")]


def without_elicitation(text: str, names: List[str]) -> str:
    """The text without sentences that name a participant or refer to the meeting, a thread, the graph or a date."""
    lowered = [n.casefold() for n in names if n]
    out: List[str] = []
    for line in (text or "").split("\n"):
        # Headings are chapter structure; "### 2.1" would otherwise read as a "#2" thread reference.
        if not line.strip() or line.lstrip().startswith("#"):
            out.append(line)
            continue
        marker = _LIST_MARKER.match(line)
        prefix = marker.group(0) if marker else ""
        sentences = re.split(r"(?<=[.!?…])\s+", line[len(prefix):])
        kept = [
            s for s in sentences
            if s.strip() and not _ELICITATION.search(s) and not any(n in s.casefold() for n in lowered)
        ]
        if kept:
            out.append(prefix + " ".join(kept))
    return "\n".join(out).strip()


def srs_requirements(requirements: List[Dict[str, Any]], names: List[str]) -> List[Dict[str, Any]]:
    """Requirement records as the SRS shows them: no participants as actors, no elicitation story in the rationale."""
    lowered = {n.casefold() for n in names if n}
    out = []
    for r in requirements:
        rec = dict(r)
        rec["actors"] = [a for a in r.get("actors") or [] if str(a).strip().casefold() not in lowered]
        if r.get("rationale"):
            rec["rationale"] = without_elicitation(str(r["rationale"]), names)
        if r.get("constraints"):
            rec["constraints"] = [
                {**c, "text": text}
                for c in r["constraints"]
                if (text := without_elicitation(str(c.get("text") or ""), names))
            ]
        out.append(rec)
    return out


def clean_product_summary(summary: str) -> str:
    """Drop meta sentences (about the workshop/ontology/document) so only product description remains."""
    sentences = re.split(r"(?<=[.!?])\s+", summary or "")
    kept = [s.strip() for s in sentences if s.strip() and not _META_SENTENCE.search(s)]
    return " ".join(kept).strip()


Renderer = Callable[[RenderContext], str]
Check = Callable[[str], bool]


def llm_chapter(ctx: RenderContext, instruction: str, data: str, fallback: Renderer,
                check: Optional[Check] = None) -> str:
    """A whole chapter written by the ReACT agent; the fallback renders it when the agent fails or breaks the format."""
    if ctx.llm is None or not ctx.tools:
        return fallback(ctx)
    try:
        text = write_section(
            ctx.llm,
            instruction=instruction,
            grounding=data,
            previous="\n\n".join(ctx.previous),
            tools=ctx.tools,
            lang=ctx.lang,
            on_step=ctx.on_step,
            # Room for every requirement block or table row the chapter carries.
            max_tokens=min(16000, 2000 + 300 * len(ctx.requirements)),
        )
    except Exception:  # noqa: BLE001 - a chapter must never break generation
        return fallback(ctx)
    if check is None:
        # The prompt forbids it, and this guard keeps any participant or meeting mention out of the prose anyway.
        # Checked chapters skip it: it could cut a requirement whose product domain is meetings.
        text = without_elicitation(text, participants(ctx.project))
    if text and (check is None or check(text)):
        return text
    if ctx.on_step:
        ctx.on_step("rejected", {"reason": "format_check"})
    return fallback(ctx)


def agent_chapter(instruction: str, fallback: Renderer, data: Optional[Renderer] = None,
                  check: Optional[Callable[[RenderContext], Check]] = None) -> Renderer:
    """A section renderer: the agent writes the chapter from data(ctx), the product grounding by default."""
    def render(ctx: RenderContext) -> str:
        return llm_chapter(ctx, instruction, (data or project_grounding)(ctx), fallback,
                           check(ctx) if check else None)
    return render


_EMPHASIS = re.compile(r"[*_`]")


def _plain(text: str) -> str:
    return " ".join(_EMPHASIS.sub("", text or "").split()).casefold()


def blocks_check(reqs: List[Dict[str, Any]]) -> Check:
    """Every requirement exactly once as its own #### block keeping its statement, and no block without an id."""
    expected = {r["req_id"]: _plain(r.get("statement", "")) for r in reqs}

    def check(text: str) -> bool:
        # requirements_sync imports this module, so its parser is imported on use.
        from app.services.report.requirements_sync import _REQ_ID, _iter_requirement_blocks

        bodies: Dict[str, str] = {}
        for heading, body, _ in _iter_requirement_blocks(text):
            m = _REQ_ID.search(heading)
            if not m or m.group(1) in bodies:
                return False
            bodies[m.group(1)] = _plain(body)
        return bodies.keys() == expected.keys() and all(expected[i] in bodies[i] for i in expected)
    return check


def matrix_check(reqs: List[Dict[str, Any]]) -> Check:
    """The verification matrix gives every requirement its own recorded method, as the editor reads it back."""
    expected = {r["req_id"]: r.get("verification_method") or "inspection" for r in reqs}

    def check(text: str) -> bool:
        from app.services.report.requirements_sync import _verification_rows

        found, methods = _verification_rows(text)
        return (found or not expected) and all(methods.get(i) == m for i, m in expected.items())
    return check


def mentions_check(ids: List[str]) -> Check:
    """Every listed requirement id appears in the chapter."""
    return lambda text: all(f"[{i}]" in text for i in ids)


_RECORD_FIELDS = ("req_id", "kind", "categories", "priority", "statement", "rationale", "actors", "states_modes",
                  "constraints", "interfaces", "acceptance_criteria", "verification_method")

REQUIREMENT_RULES = (
    "Copy each requirement's id, statement and attribute values exactly; do not add, merge, split, reword or drop "
    "requirements, and write no #### heading other than the requirement blocks."
)


def requirement_records(reqs: List[Dict[str, Any]], section_of: Optional[Callable[[Dict[str, Any]], str]] = None) -> str:
    """The requirement records as one JSON object per line, for the agent to write from."""
    lines = []
    for r in reqs:
        rec = {k: r[k] for k in _RECORD_FIELDS if r.get(k)}
        if section_of:
            rec["section"] = section_of(r)
        lines.append(json.dumps(rec, ensure_ascii=False))
    return "\n".join(lines) or "(no requirements)"


def requirements_data(ctx: RenderContext, reqs: List[Dict[str, Any]], *, story: bool = False,
                      schema: Optional[List[Subsection]] = None,
                      classifier: Optional[Callable[[Dict[str, Any]], str]] = None, prefix: str = "") -> str:
    """Subsection order, the block format by example, and the records each tagged with its subsection."""
    out = []
    section_of = None
    if schema and classifier:
        titles = {
            key: f"{prefix}.{i} {vi if ctx.lang == 'vi' else en}" if prefix else (vi if ctx.lang == "vi" else en)
            for i, (key, en, vi) in enumerate(schema, start=1)
        }
        section_of = lambda r: titles.get(classifier(r), "")  # noqa: E731
        out.append("Subsections, in this order: " + "; ".join(titles.values()))
    if reqs:
        out.append("Format of one requirement block (an example from the first record; keep the heading line, the "
                   "statement line and only the attribute lines a record has):\n"
                   + render_requirement(reqs[0], story=story, lang=ctx.lang))
    out.append("Requirement records, one JSON object per line:\n" + requirement_records(reqs, section_of))
    return "\n\n".join(out)


def introduction_data(ctx: RenderContext) -> str:
    """Product grounding plus the reference documents and the glossary terms the Introduction lists."""
    docs = ", ".join(ctx.project.get("source_documents") or []) or "N/A"
    gloss = "\n".join(curated_glossary(ctx.project, lang=ctx.lang)) or "N/A"
    return f"{project_grounding(ctx)}\nReference documents: {docs}\nGlossary terms:\n{gloss}"


def introduction_md(ctx: RenderContext) -> str:
    """Deterministic Introduction: the product summary, the reference documents and the glossary."""
    lb = labels(ctx.lang)
    docs = ", ".join(ctx.project.get("source_documents") or []) or "N/A"
    desc = clean_product_summary(ctx.project.get("summary") or "")
    lead = ("Tài liệu này đặc tả các yêu cầu phần mềm cho" if ctx.lang == "vi"
            else "This document specifies the software requirements for")
    out = [f"{lead} {ctx.project_name}. {desc}".strip(), "", f"**{lb['refDocs']}:** {docs}"]
    gloss = curated_glossary(ctx.project, lang=ctx.lang)
    if gloss:
        out += ["", f"### {lb['definitions']}", *gloss]
    return "\n".join(out)


def project_grounding(ctx: RenderContext) -> str:
    """Product-focused grounding without the brief's meta text, glossary or the elicitation participants."""
    p = ctx.project
    actors = list(dict.fromkeys(str(a) for r in ctx.requirements for a in r.get("actors") or [] if a))
    capabilities = [truncate(r.get("statement", ""), 120) for r in ctx.requirements[:8] if r.get("statement")]
    caps_text = "\n".join(f"- {c}" for c in capabilities) or "N/A"
    return (
        f"Product name: {ctx.project_name}\n"
        f"Product description: {clean_product_summary(p.get('summary') or '') or 'N/A'}\n"
        f"Users and external systems: {', '.join(actors[:10]) or 'N/A'}\n"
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
    """Render a standard's subsections in order; empty mandated ones collapse into one 'not applicable' line."""
    special = special or {}
    buckets = group_by(ctx.requirements, classifier, schema)
    lb = labels(ctx.lang)
    out: List[str] = []
    not_applicable: List[str] = []
    for idx, (key, en_title, vi_title) in enumerate(schema, start=1):
        number = f"{prefix}.{idx} " if prefix else ""
        title = vi_title if ctx.lang == "vi" else en_title
        if key in special:
            out.append(f"### {number}{title}")
            out.append(special[key](ctx) or lb["notApplicable"])
            continue
        reqs = buckets.get(key) or []
        if reqs:
            out.append(f"### {number}{title}")
            out.append(render_requirement_group(reqs, story=story, lang=ctx.lang))
        else:
            not_applicable.append(f"{number}{title}".strip())
    if not_applicable:
        out.append(f"_{lb['notApplicableList']} {', '.join(not_applicable)}._")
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
    """Requirements Traceability Matrix: each requirement to its category, priority and verification method."""
    lb = labels(ctx.lang)
    if not ctx.requirements:
        return lb["noTrace"]
    crit = _CRITICALITY.get(ctx.lang, _CRITICALITY["en"])
    verif = _VERIFICATION.get(ctx.lang, _VERIFICATION["en"])
    header = (
        f"| {lb['reqCol']} | {lb['categoryCol']} | {lb['priority']} | {lb['verifCol']} |\n|---|---|---|---|"
    )
    rows = [
        f"| [{r['req_id']}] | {lb['groups'].get(r.get('kind'), r.get('kind') or '—')} | "
        f"{crit.get(r.get('priority', 'unknown'), crit['unknown'])} | "
        f"{verif.get(r.get('verification_method', 'inspection'), verif['inspection'])} |"
        for r in ctx.requirements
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
        + (f" _(ref {oi.get('req_id') or oi['item_id']})_" if oi.get("item_id") else "")
        for oi in ctx.open_items
    ]
    return "\n".join(rows)


def _verification_label(r: Dict[str, Any], lang: str) -> str:
    verif = _VERIFICATION.get(lang, _VERIFICATION["en"])
    return verif.get(r.get("verification_method") or "inspection", verif["inspection"])


def verification_data(ctx: RenderContext) -> str:
    """The matrix the editor reads back: its exact header and each requirement with its method label."""
    lb = labels(ctx.lang)
    rows = "\n".join(f"- [{r['req_id']}] {_verification_label(r, ctx.lang)}: {truncate(r.get('statement', ''), 120)}"
                     for r in ctx.requirements) or "(no requirements)"
    return (
        f"Write one Markdown table with exactly the header | {lb['reqCol']} | {lb['verifCol']} | and one row "
        f"per requirement, | [<id>] | <method label> |, using the method label given below. Prose around the "
        f"table is allowed.\n\nRequirements:\n{rows}"
    )


def rtm_data(ctx: RenderContext) -> str:
    """Each requirement with the category, priority and verification labels its traceability row shows."""
    lb = labels(ctx.lang)
    crit = _CRITICALITY.get(ctx.lang, _CRITICALITY["en"])
    rows = "\n".join(
        f"- [{r['req_id']}] {lb['groups'].get(r.get('kind'), r.get('kind') or '—')} | "
        f"{crit.get(r.get('priority', 'unknown'), crit['unknown'])} | {_verification_label(r, ctx.lang)}"
        for r in ctx.requirements
    ) or "(no requirements)"
    return (
        f"Write the matrix as one Markdown table with the columns | {lb['reqCol']} | {lb['categoryCol']} | "
        f"{lb['priority']} | {lb['verifCol']} |, one row per requirement, the id as [<id>].\n\nRequirements:\n{rows}"
    )


def open_items_data(ctx: RenderContext) -> str:
    """The unresolved TBD / TBR items and the requirement each one affects."""
    rows = [json.dumps({k: v for k, v in {"id": oi.get("id"), "kind": oi.get("kind"), "text": oi.get("text"),
                                           "requirement": oi.get("req_id")}.items() if v}, ensure_ascii=False)
            for oi in ctx.open_items]
    return "Open items, one JSON object per line:\n" + ("\n".join(rows) or "(none: say there are no open items)")


def verification_chapter(instruction: str) -> Renderer:
    """A verification matrix chapter the agent writes, checked so the editor can still read every method."""
    return agent_chapter(instruction, verification_matrix, verification_data, lambda ctx: matrix_check(ctx.requirements))


def rtm_chapter(instruction: str, fallback: Optional[Renderer] = None) -> Renderer:
    """A traceability matrix chapter the agent writes, checked to cover every requirement."""
    return agent_chapter(instruction, fallback or rtm_table, rtm_data,
                         lambda ctx: mentions_check([r["req_id"] for r in ctx.requirements]))


def open_items_chapter(instruction: str) -> Renderer:
    """An open items chapter the agent writes from the TBD / TBR records."""
    return agent_chapter(instruction, open_items_md, open_items_data)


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
