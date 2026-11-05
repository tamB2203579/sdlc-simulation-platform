"""Re-derive the requirement records from the edited SRS markdown.

The compiled records (``content['requirements']``) carry the full structured attributes, but the report
editor edits markdown. This reconciles the two so verify, review and test-case generation always work on
what the document currently says:

* a requirement whose ``[SRS-...]`` id was deleted from the text is dropped;
* a new ``#### [SRS-...]`` block becomes a fresh record;
* the records that remain keep their structured attributes, with their statement refreshed from the text.

Ids are never reused: a new block with no usable id (or a duplicate one) gets the next free number for the
domain, so traceability stays stable across edits.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, Optional, Tuple

from app.services.report.identifiers import srs_id

_REQ_ID = re.compile(r"\[(SRS-[A-Z0-9]+-\d{3,})\]")
_ID_NUMBER = re.compile(r"-(\d+)$")
_HIGHER_HEADING = re.compile(r"^#{1,3}\s")
_BOLD = re.compile(r"\*\*")
# The rendered obligation lead-in the templates prepend; stripped to recover the core statement.
_LEAD_IN = re.compile(r"^(the system|hệ thống)\s+(shall|must|phải|cần)\s+", re.IGNORECASE)
_STORY = re.compile(r"^as\b", re.IGNORECASE)


def _iter_requirement_blocks(markdown: str) -> Iterator[Tuple[str, str]]:
    """Yield (heading-text, body) for every ``#### `` requirement block, in document order."""
    heading: Optional[str] = None
    body: List[str] = []
    for line in (markdown or "").splitlines():
        if line.startswith("#### "):
            if heading is not None:
                yield heading, "\n".join(body)
            heading, body = line[5:].strip(), []
        elif _HIGHER_HEADING.match(line):
            if heading is not None:
                yield heading, "\n".join(body)
            heading, body = None, []
        elif heading is not None:
            body.append(line)
    if heading is not None:
        yield heading, "\n".join(body)


def _statement_from(body: str, heading_title: str) -> str:
    """The requirement sentence: the first prose line of the block (not an attribute bullet/table)."""
    for raw in body.splitlines():
        s = raw.strip()
        if not s or s.startswith(("- ", "#", "|", ">")):
            continue
        s = _BOLD.sub("", s)
        if _STORY.match(s):  # Agile "As a ... I want ... so that ..." story line
            return s
        return _LEAD_IN.sub("", s).strip() or s
    return heading_title


def _next_number(used: set) -> Iterator[int]:
    n = 0
    for rid in used:
        m = _ID_NUMBER.search(rid)
        if m:
            n = max(n, int(m.group(1)))
    while True:
        n += 1
        yield n


def _new_record(req_id: str, statement: str) -> Dict[str, Any]:
    """A minimal record for a requirement the editor added by hand."""
    return {
        "req_id": req_id,
        "canonical_id": None,
        "statement": statement,
        "kind": "functional",
        "priority": "unknown",
        "verification_method": "inspection",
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
    markdown: str, prior: List[Dict[str, Any]], domain: str
) -> List[Dict[str, Any]]:
    """Reconcile the requirement records against the edited markdown (see module docstring)."""
    prior_by_id = {str(r.get("req_id")): r for r in prior if r.get("req_id")}
    used = set(prior_by_id)
    numbers = _next_number(used)
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for heading, body in _iter_requirement_blocks(markdown):
        match = _REQ_ID.search(heading)
        title = _REQ_ID.sub("", heading).strip()
        statement = _statement_from(body, title)
        rid = match.group(1) if match else None
        if rid and rid in prior_by_id and rid not in seen:
            record = dict(prior_by_id[rid])
            if statement:
                record["statement"] = statement
            seen.add(rid)
            out.append(record)
        else:
            new_id = srs_id(domain, next(numbers))
            while new_id in used:
                new_id = srs_id(domain, next(numbers))
            used.add(new_id)
            out.append(_new_record(new_id, statement))
    return out


def current_requirements(content: Dict[str, Any], domain: str) -> List[Dict[str, Any]]:
    """The requirement records for the document as it currently reads.

    When the document was edited after it was compiled, the records are re-derived from the markdown;
    otherwise the stored records are authoritative and returned unchanged.
    """
    requirements = content.get("requirements") or []
    if content.get("source") == "edited" and content.get("markdown_content"):
        return sync_requirements(content["markdown_content"], requirements, domain)
    return requirements
