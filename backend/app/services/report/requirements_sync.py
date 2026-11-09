"""Re-derive the requirement records from the edited SRS markdown.

The compiled records (``content['requirements']``) carry the full structured attributes, but the report
editor edits markdown. This reconciles the two so verify, review and test-case generation always work on
what the document currently says:

* a requirement whose ``[FR-...]``-style id was deleted from the text is dropped;
* a new ``#### [FR-...]`` block becomes a fresh record. It reads its own rationale, verification method,
  actors and Given/When/Then criteria from the block, and inherits traceability (graph nodes, meeting
  rowids, thread, priority) from the requirement it was split from — the nearest earlier requirement on
  the same meeting thread, else the one just before it in the same chapter (``derived_from``);
* the records that remain keep their provenance and refresh editable attributes from the text.

Ids are never reused. A new block keeps the id it was written with when that id is well-formed and unused
(its prefix also sets the kind: NFR-… is a quality requirement); a block with no usable id, or a duplicate
one, gets the next free number for its prefix (FR by default). Legacy reports (``SRS-<DOMAIN>-NNN`` ids)
keep numbering in that scheme so one document never mixes the two.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from app.services.report.identifiers import (
    DEFAULT_PREFIX,
    KIND_PREFIX,
    PREFIX_KIND,
    REQ_ID_PATTERN,
    id_prefix,
    kind_id,
    srs_id,
)
from app.services.report.templates.base import _VERIFICATION, LABELS, truncate

_REQ_ID = re.compile(rf"\[({REQ_ID_PATTERN})\]")
_ID_NUMBER = re.compile(r"-(\d+)$")
_HIGHER_HEADING = re.compile(r"^#{1,3}\s")
_BOLD = re.compile(r"\*\*")
# The rendered obligation lead-in the templates prepend; stripped to recover the core statement.
_LEAD_IN = re.compile(r"^(the system|hệ thống)\s+(shall|must|phải|cần)\s+", re.IGNORECASE)
_STORY = re.compile(r"^\*\*As\*\* (.+?), \*\*I want\*\* (.+?)(?: \*\*so that\*\* (.+?))?\.$", re.IGNORECASE)
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _labels(key: str) -> str:
    """Regex alternation of one rendered field label in every document language."""
    return "|".join(re.escape(LABELS[lang][key]) for lang in LABELS)


# The attribute lines the templates render (see templates/base.py), parsed back from an edited block.
_FIELD = r"^[ \t]*-[ \t]*\*\*(?:{})(?::\*\*|\*\*:)[ \t]*(.*)$"
_RATIONALE_LINE = re.compile(_FIELD.format(_labels("rationale")), re.IGNORECASE | re.MULTILINE)
_ACTORS_LINE = re.compile(_FIELD.format(_labels("actors")), re.IGNORECASE | re.MULTILINE)
_CONSTRAINT_LINE = re.compile(_FIELD.format(_labels("constraint")), re.IGNORECASE | re.MULTILINE)
_INTERFACE_LINE = re.compile(_FIELD.format(_labels("interface")), re.IGNORECASE | re.MULTILINE)
_KIND = re.compile(rf"\*\*(?:{_labels('kind')}):\*\*\s*([a-z]+)", re.IGNORECASE)
_VERIFICATION_VALUE = re.compile(rf"\*\*(?:{_labels('verification')}):\*\*\s*([^·\n]+)", re.IGNORECASE)
_THREAD = re.compile(rf"\*\*(?:{_labels('traceability')}):\*\*\s*(?:{_labels('thread')})\s+(T-\d+)", re.IGNORECASE)
# The When part is optional: "*Khi* … *Thì* …" reads naturally and is still a testable criterion.
_GWT = re.compile(
    rf"^\s*-\s*\*(?:{_labels('given')})\*\s*(.*?)\s*(?:\*(?:{_labels('when')})\*\s*(.*?)\s*)?\*(?:{_labels('then')})\*\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)
# A rationale the agent marked as not backed by the sources does not count as one.
_UNSUPPORTED = re.compile(r"^\W*(unsupported|không có căn cứ|chưa xác minh)", re.IGNORECASE)
_VERIFICATION_BY_LABEL = {
    label.lower(): method for table in _VERIFICATION.values() for method, label in table.items()
}
_VERIFICATION_HEADERS = {
    (lb["reqCol"].casefold(), lb["verifCol"].casefold()) for lb in LABELS.values()
}
# Fields a split-off requirement takes from the requirement it came from.
_INHERITED = ("thread_id", "graph_node_ids", "source_rowids", "priority", "status", "categories", "rationale",
              "verification_method", "actors", "states_modes", "data_entities")


def _unfenced_lines(markdown: str) -> Iterator[str]:
    """Mask fenced examples without changing the line numbers used to rewrite headings."""
    fence = ""
    for line in markdown.split("\n"):
        match = _FENCE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = ""
            yield ""
        elif match and (match[1][0] == "~" or "`" not in match[2]):
            fence = match[1]
            yield ""
        else:
            yield line


def _iter_requirement_blocks(markdown: str) -> Iterator[Tuple[str, str, int]]:
    """Yield (heading-text, body, chapter-number) for every ``#### `` requirement block, in document order."""
    heading: Optional[str] = None
    body: List[str] = []
    chapter = 0
    for line in _unfenced_lines(markdown or ""):
        if line.startswith("#### "):
            if heading is not None:
                yield heading, "\n".join(body), chapter
            heading, body = line[5:].strip(), []
        elif _HIGHER_HEADING.match(line):
            if heading is not None:
                yield heading, "\n".join(body), chapter
            heading, body = None, []
            chapter += 1
        elif heading is not None:
            body.append(line)
    if heading is not None:
        yield heading, "\n".join(body), chapter


def _criterion_key(ac: Dict[str, Any]) -> tuple:
    return tuple(" ".join(str(ac.get(k) or "").split()).casefold() for k in ("given", "when", "then"))


def _block_fields(body: str) -> Dict[str, Any]:
    """The structured attributes written in a requirement block, as far as they can be read back."""
    fields: Dict[str, Any] = {}
    m = _RATIONALE_LINE.search(body)
    if m:
        text = _BOLD.sub("", m.group(1)).strip()
        if text and not _UNSUPPORTED.match(text.strip("*_ ")):
            fields["rationale"] = text
    m = _ACTORS_LINE.search(body)
    if m:
        fields["actors"] = [a.strip() for a in m.group(1).split(",") if a.strip()]
    constraints = [{"text": text.strip()} for text in _CONSTRAINT_LINE.findall(body) if text.strip()]
    if constraints:
        fields["constraints"] = constraints
    interfaces = []
    for value in _INTERFACE_LINE.findall(body):
        name, _, purpose = value.partition(" — ")
        if name.strip():
            interfaces.append({"name": name.strip(), "purpose": purpose.strip()})
    if interfaces:
        fields["interfaces"] = interfaces
    m = _KIND.search(body)
    if m and m.group(1).lower() in KIND_PREFIX:
        fields["kind"] = m.group(1).lower()
    m = _VERIFICATION_VALUE.search(body)
    if m and m.group(1).strip().lower() in _VERIFICATION_BY_LABEL:
        fields["verification_method"] = _VERIFICATION_BY_LABEL[m.group(1).strip().lower()]
    m = _THREAD.search(body)
    if m:
        fields["thread_id"] = m.group(1)
    criteria = [
        {"given": g.strip(), "when": w.strip(), "then": t.strip()}
        for g, w, t in _GWT.findall(body)
        if t.strip()
    ]
    if criteria:
        fields["acceptance_criteria"] = criteria
    return fields


def _verification_rows(markdown: str) -> Tuple[bool, Dict[str, str]]:
    """Read the bilingual two-column verification matrix rendered by the templates."""
    found = in_matrix = False
    methods: Dict[str, str] = {}
    for line in _unfenced_lines(markdown):
        if not line.lstrip().startswith("|"):
            in_matrix = False
            continue
        cells = [cell.strip().casefold() for cell in line.strip().strip("|").split("|")]
        if tuple(cells) in _VERIFICATION_HEADERS:
            found = in_matrix = True
        elif in_matrix and len(cells) == 2:
            match = _REQ_ID.fullmatch(cells[0].upper())
            if match:
                methods[match.group(1)] = _VERIFICATION_BY_LABEL.get(cells[1], "")
    return found, methods


def _parent_of(out: List[Dict[str, Any]], chapters: List[int], chapter: int,
               thread_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The requirement a new block was most likely split from (see module docstring)."""
    if thread_id:
        for record in reversed(out):
            if record.get("thread_id") == thread_id and record.get("canonical_id"):
                return record
    if out and chapters[-1] == chapter:
        return out[-1]
    return None


def _derived_record(req_id: str, statement: str, kind: Optional[str], fields: Dict[str, Any],
                    parent: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """A new block's record: its own written attributes, then the parent's traceability, then defaults."""
    record = _new_record(req_id, statement, kind or fields.get("kind") or (parent or {}).get("kind") or "functional")
    if parent:
        for key in _INHERITED:
            if parent.get(key):
                record[key] = parent[key]
        record["derived_from"] = parent.get("derived_from") or parent.get("req_id")
        if parent.get("traceability_needs_review"):
            record["traceability_needs_review"] = True
    record.update({k: v for k, v in fields.items() if k != "kind"})
    return record


def _statement_from(body: str, heading_title: str) -> str:
    """The requirement sentence: the first prose line of the block (not an attribute bullet/table)."""
    for raw in body.splitlines():
        s = raw.strip()
        if not s or s.startswith(("- ", "#", "|", ">")):
            continue
        story = _STORY.fullmatch(s)
        if story:
            return _BOLD.sub("", story.group(2))
        s = _BOLD.sub("", s)
        return _LEAD_IN.sub("", s).strip() or s
    return heading_title


def _next_number(used: set, prefix: Optional[str] = None) -> Iterator[int]:
    """Numbers after the highest one in use (only among ids with ``prefix`` when given)."""
    n = 0
    for rid in used:
        if prefix is not None and id_prefix(rid) != prefix:
            continue
        m = _ID_NUMBER.search(rid)
        if m:
            n = max(n, int(m.group(1)))
    while True:
        n += 1
        yield n


def _new_record(req_id: str, statement: str, kind: str = "functional") -> Dict[str, Any]:
    """A minimal record for a requirement the editor added by hand."""
    return {
        "req_id": req_id,
        "canonical_id": None,
        "statement": statement,
        "kind": kind,
        "priority": "unknown",
        "verification_method": "",
        "rationale": "",
        "actors": [],
        "categories": [],
        "states_modes": [],
        "data_entities": [],
        "acceptance_criteria": [],
        "graph_node_ids": [],
        "source_rowids": [],
        "thread_id": None,
        "status": "open",
        "constraints": [],
        "interfaces": [],
    }


def sync_requirements(
    markdown: str, prior: List[Dict[str, Any]], domain: str, issued: Iterable[str] = (),
    *, previous_markdown: str = "", reading_legacy: bool = False,
) -> List[Dict[str, Any]]:
    """Reconcile the requirement records against the edited markdown (see module docstring).

    ``issued`` holds every id the report ever gave out; fresh numbers start above all of them, so an id
    deleted in an earlier version is never handed to a different requirement.
    """
    prior_by_id = {str(r.get("req_id")): r for r in prior if r.get("req_id")}
    used = set(prior_by_id)
    ever = used | set(issued)
    legacy_ids = sorted(rid for rid in (used or ever) if rid.startswith("SRS-"))
    legacy = bool(legacy_ids)
    if legacy and not domain:  # older content has no stored domain; the ids carry it
        domain = id_prefix(legacy_ids[0])[4:]
    previous_fields = {}
    for heading, body, _ in _iter_requirement_blocks(previous_markdown):
        match = _REQ_ID.search(heading)
        if match:
            previous_fields[match.group(1)] = _block_fields(body)
    has_matrix, methods = _verification_rows(markdown)
    had_matrix, _ = _verification_rows(previous_markdown)
    numbers = _next_number(ever)
    out: List[Dict[str, Any]] = []
    chapters: List[int] = []
    seen: set = set()
    for heading, body, chapter in _iter_requirement_blocks(markdown):
        match = _REQ_ID.search(heading)
        title = _REQ_ID.sub("", heading).strip()
        statement = _statement_from(body, title)
        rid = match.group(1) if match else None
        fields = _block_fields(body)
        if rid in methods:
            fields.setdefault("verification_method", methods[rid])
        if rid and rid in prior_by_id and rid not in seen:
            record = dict(prior_by_id[rid])
            old_statement = record.get("statement") or ""
            plain_old = _BOLD.sub("", old_statement).strip()
            if statement and statement not in (plain_old, _LEAD_IN.sub("", plain_old).strip()):
                record["statement"] = statement
                if record.get("graph_node_ids") or record.get("source_rowids"):
                    record["traceability_needs_review"] = True
            # Acceptance criteria written into the block replace the stored ones; a criterion left
            # unchanged keeps its stored record (and its source rows).
            stored = {_criterion_key(ac): ac for ac in record.get("acceptance_criteria") or []}
            record["acceptance_criteria"] = [
                stored.get(_criterion_key(ac), ac) for ac in fields.get("acceptance_criteria", [])
            ]
            prior_fields = previous_fields.get(rid, {})
            if _RATIONALE_LINE.search(body) or "rationale" in prior_fields or reading_legacy:
                rationale = fields.get("rationale", "")
                rendered = _BOLD.sub("", truncate(record.get("rationale") or "", 220))
                if rationale != rendered:
                    record["rationale"] = rationale
            if "actors" in fields or "actors" in prior_fields:
                record["actors"] = fields.get("actors", [])
            story = next((_STORY.fullmatch(line.strip()) for line in body.splitlines() if line.startswith("**As** ")), None)
            if story and "actors" not in fields and story.group(1) != (record.get("actors") or ["a user"])[0]:
                record["actors"] = [story.group(1)]
            if "constraints" in fields or "constraints" in prior_fields:
                original = {truncate(c.get("text", ""), 200): c for c in record.get("constraints") or []}
                record["constraints"] = [original.get(c["text"], c) for c in fields.get("constraints", [])]
            if "interfaces" in fields or "interfaces" in prior_fields:
                original = {(i.get("name", ""), truncate(i.get("purpose", ""), 120)): i
                            for i in record.get("interfaces") or []}
                record["interfaces"] = [
                    original.get((i["name"], i["purpose"]), i) for i in fields.get("interfaces", [])
                ]
            if "verification_method" in fields or has_matrix or had_matrix or "verification_method" in prior_fields:
                record["verification_method"] = fields.get("verification_method", "")
            seen.add(rid)
            out.append(record)
            chapters.append(chapter)
            continue
        parent = _parent_of(out, chapters, chapter, fields.get("thread_id"))
        reserved = used if reading_legacy else ever
        if legacy:
            written = rid if rid and rid.startswith("SRS-") else None
            if written and written not in reserved:
                new_id = written
            else:
                new_id = srs_id(domain, next(numbers))
                while new_id in ever:
                    new_id = srs_id(domain, next(numbers))
            kind = None
        else:
            written = rid if rid and id_prefix(rid) in PREFIX_KIND else None
            kind = PREFIX_KIND[id_prefix(written)] if written else (
                fields.get("kind") or (parent or {}).get("kind") or PREFIX_KIND[DEFAULT_PREFIX])
            if written and written not in reserved:
                new_id = written
            else:
                prefix = KIND_PREFIX.get(kind, DEFAULT_PREFIX)
                new_id = kind_id(prefix, next(_next_number(used | ever, prefix)))
        used.add(new_id)
        ever.add(new_id)
        seen.add(new_id)
        out.append(_derived_record(new_id, statement, kind, fields, parent))
        chapters.append(chapter)
    return out


def current_requirements(content: Dict[str, Any], domain: str) -> List[Dict[str, Any]]:
    """The requirement records for the document as it currently reads.

    When the document was edited after it was compiled, the records are re-derived from the markdown;
    otherwise the stored records are authoritative and returned unchanged.
    """
    requirements = content.get("requirements") or []
    if content.get("source") == "edited" and not content.get("requirements_synced"):
        return sync_requirements(content.get("markdown_content") or "", requirements, domain,
                                 content.get("issued_req_ids") or (), reading_legacy=True)
    return requirements


# Attributes a writer sometimes splits off into a ``####`` block of their own ("Rationale for X", "Constraint: X").
_ATTRIBUTE_KEYS = ("rationale", "actors", "acceptance", "constraint")
_ATTRIBUTE_HEADING = [
    (key, lang, re.compile(rf"^{re.escape(LABELS[lang][key].rstrip('s'))}s?\b\W*(?:(?:for|of|cho|của)\b)?\s*(.*)$",
                           re.IGNORECASE))
    for lang in LABELS for key in _ATTRIBUTE_KEYS
]
# Lines a folded block repeats from its parent and that carry no value of their own.
_BOILERPLATE = re.compile(rf"^\s*-\s*\*\*(?:{_labels('priority')}|{_labels('traceability')}|{_labels('acceptance')})",
                          re.IGNORECASE)
_UNSUPPORTED_TAG = re.compile(r"\s*\*?\((?:unsupported|không có căn cứ|chưa xác minh)\)\*?", re.IGNORECASE)


def _overlap(subject: str, parent: str) -> float:
    """Share of the subject's words that also occur in the parent text."""
    words = set(re.findall(r"\w{3,}", _UNSUPPORTED_TAG.sub("", subject).lower()))
    return len(words & set(re.findall(r"\w{3,}", parent.lower()))) / len(words) if words else 0.0


def _attribute_of(heading: str, parent_text: str) -> Optional[Tuple[str, str]]:
    """(attribute key, language) when a heading names an attribute *of the parent requirement*.

    The rest of the heading must be about the parent ("Rationale for <parent topic>"), so a genuine
    requirement that merely starts with such a word ("Interface to ...", "Constraint on data residency")
    is never folded.
    """
    title = _REQ_ID.sub("", heading).strip()
    for key, lang, pattern in _ATTRIBUTE_HEADING:
        m = pattern.match(title)
        if m and _overlap(m.group(1), parent_text) >= 0.6:
            return key, lang
    return None


def _attribute_lines(key: str, lang: str, body: List[str]) -> List[str]:
    """The folded block's values, written as attribute lines of the parent."""
    lb = LABELS[lang]
    values = [ln.strip() for ln in body if ln.strip() and not _BOILERPLATE.match(ln)]
    if key == "acceptance":
        return [f"  - {v.lstrip('- ').strip()}" for v in values]
    values = [v.lstrip("- ").strip() for v in values]
    return [f"- **{lb[key]}:** {v}" for v in values]


def _value_key(line: str) -> str:
    """A line's value for duplicate checks: without its label, list marker, unsupported tag and end punctuation."""
    value = re.sub(r"^\s*-\s*(?:\*\*[^*]+\*\*\s*)?", "", line)
    value = _UNSUPPORTED_TAG.sub("", _BOLD.sub("", value))
    return _LEAD_IN.sub("", value.strip()).strip(" .").lower()


def fold_attribute_blocks(markdown: str) -> str:
    """Merge ``####`` blocks that are really an attribute of the requirement above them back into it.

    A block like ``#### [FR-075] Acceptance criteria for <parent topic>`` becomes acceptance lines of the
    requirement it describes, so that requirement is testable again and the split-off block no longer
    counts as a requirement (or a duplicate) of its own. Works on the template labels in every document
    language; anything that is not clearly about the requirement above is left untouched.
    """
    lines = (markdown or "").split("\n")
    blocks: List[List[int]] = []  # [heading line, end line (exclusive), chapter]
    chapter = 0
    for i, line in enumerate(_unfenced_lines(markdown or "")):
        if line.startswith("#### ") or _HIGHER_HEADING.match(line):
            if blocks and blocks[-1][1] == -1:
                blocks[-1][1] = i
            if line.startswith("#### "):
                blocks.append([i, -1, chapter])
            else:
                chapter += 1
    if blocks and blocks[-1][1] == -1:
        blocks[-1][1] = len(lines)

    additions: Dict[int, List[str]] = {}  # parent block index -> lines to add
    acceptance_header: Dict[int, str] = {}
    folded: set = set()
    parent: Optional[int] = None
    for idx, (start, end, chap) in enumerate(blocks):
        if parent is not None and blocks[parent][2] == chap:
            p_start, p_end, _ = blocks[parent]
            found = _attribute_of(lines[start][5:], "\n".join(lines[p_start:p_end]))
            if found:
                key, lang = found
                new = _attribute_lines(key, lang, lines[start + 1:end])
                known = {_value_key(ln) for ln in lines[p_start + 1:p_end] + additions.get(parent, [])}
                new = [ln for ln in new if _value_key(ln) not in known]
                if key == "acceptance" and new:
                    acceptance_header.setdefault(parent, f"- **{LABELS[lang]['acceptance']}:**")
                additions.setdefault(parent, []).extend(new)
                folded.add(idx)
                continue
        parent = idx

    if not folded:
        return markdown
    rebuilt: Dict[int, List[str]] = {}
    for idx, extra in additions.items():
        start, end, _ = blocks[idx]
        core = lines[start:end]
        tail: List[str] = []
        while core and not core[-1].strip():
            tail.insert(0, core.pop())
        attrs = [ln for ln in extra if not ln.startswith("  ")]
        criteria = [ln for ln in extra if ln.startswith("  ")]
        if criteria and not any(re.search(rf"\*\*(?:{_labels('acceptance')})", ln, re.IGNORECASE) for ln in core):
            criteria.insert(0, acceptance_header[idx])
        trace = next((k for k, ln in enumerate(core)
                      if re.match(rf"^\s*-\s*\*\*(?:{_labels('traceability')})", ln, re.IGNORECASE)), len(core))
        acc = next((k for k, ln in enumerate(core)
                    if re.match(rf"^\s*-\s*\*\*(?:{_labels('acceptance')})", ln, re.IGNORECASE)), trace)
        core[trace:trace] = criteria  # criteria close the acceptance list, which sits just before traceability
        core[acc:acc] = attrs
        rebuilt[idx] = core + tail

    starts = {block[0]: idx for idx, block in enumerate(blocks)}
    out: List[str] = []
    i = 0
    while i < len(lines):
        idx = starts.get(i)
        if idx in folded:
            i = blocks[idx][1]
        elif idx in rebuilt:
            out.extend(rebuilt[idx])
            i = blocks[idx][1]
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


def stamp_requirement_ids(
    markdown: str, prior: List[Dict[str, Any]], domain: str, issued: Iterable[str] = (),
    *, previous_markdown: str = "",
) -> Tuple[str, List[Dict[str, Any]]]:
    """Write each block's synced id into its ``####`` heading, so an id given to a hand-added
    requirement stays with it in later versions instead of being re-derived from its position."""
    markdown = fold_attribute_blocks(markdown)
    records = sync_requirements(markdown, prior, domain, issued, previous_markdown=previous_markdown)
    ids = iter(r["req_id"] for r in records)  # one record per ``#### `` heading, in document order
    lines = (markdown or "").split("\n")
    for i, line in enumerate(_unfenced_lines(markdown or "")):
        if not line.startswith("#### "):
            continue
        req_id = next(ids)
        heading = line[5:].strip()
        match = _REQ_ID.search(heading)
        if match and match.group(1) == req_id:
            continue
        title = _REQ_ID.sub("", heading).strip()
        lines[i] = f"#### [{req_id}] {title}".rstrip()
    return "\n".join(lines), records
