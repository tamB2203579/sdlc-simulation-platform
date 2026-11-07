"""Automatic SRS verification: a quality checklist over the document's requirements, plus metrics.

The engine runs against the requirements the document currently reads (via ``requirements_sync``), so it
reflects editor changes, not just the last compile. It checks each requirement for traceability, a
rationale, a verification method, testable acceptance criteria, ambiguous wording and compound
statements; checks the document for the mandated sections of its standard; and looks for duplicate or
conflicting requirement pairs (embedding similarity confirmed by the LLM, falling back to lexical
overlap when embeddings are unavailable). Results are stored per version under ``verify/NNNN.json`` so a
GET never calls the LLM; a new run only happens when asked, for the current version.

Findings carry a stable ``code`` (not prose) so the UI can localize them; ``severity`` is ``error`` for
defects that should block sign-off and ``warning`` for ones a reviewer should look at.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

from app.models.report_model import ReportManager
from app.services.report.requirements_sync import current_requirements
from app.services.report.templates import get_template
from app.utils.embeddings import similar_pairs
from app.utils.json_store import read_json, write_json_atomic
from app.utils.language import detect_document_language
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

VERIFY_SUBDIR = "verify"
_SIM_THRESHOLD = 0.86
_LEXICAL_THRESHOLD = 0.72
# Cap the pairs sent to the LLM for confirmation so a large SRS cannot fan out into many calls.
_MAX_LLM_PAIRS = 12

# Vague, unverifiable wording, in both document languages. Deliberately short — only clearly vague terms,
# and only flagged when the requirement has no acceptance criteria, to keep false positives low.
_AMBIGUOUS = [
    r"\bfast\b", r"\bquick(?:ly)?\b", r"\beasy\b", r"\buser[- ]friendly\b", r"\bflexible\b",
    r"\befficient(?:ly)?\b", r"\brobust\b", r"\bintuitive\b", r"\bseamless(?:ly)?\b", r"\bas needed\b",
    r"\bstate[- ]of[- ]the[- ]art\b", r"\bas (?:soon|much) as possible\b",
    r"nhanh\b", r"thân thiện", r"dễ\s+dùng", r"linh hoạt", r"trực quan", r"mượt mà", r"càng.*càng tốt",
]
_AMBIGUOUS_RE = re.compile("|".join(_AMBIGUOUS), re.IGNORECASE)
# Words that state an obligation, in both document languages ("nên" is left out: it also means "so").
_MODAL_RE = re.compile(r"\b(?:shall|must|should)\b|\bphải\b|\bcần\b|\bkhông được\b", re.IGNORECASE)
# What may separate two obligations: a coordinating conjunction or a sentence break.
_CLAUSE_BREAK_RE = re.compile(r"\b(?:and|và)\b|[.!?]\s", re.IGNORECASE)
_WORD_RE = re.compile(r"[a-zA-ZÀ-ỹ0-9]+", re.UNICODE)
# Quoted literals (exact UI text, messages) are one value, not extra clauses.
_QUOTED_RE = re.compile(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’|«[^»\n]*»')
_TBD_RE = re.compile(r"\bTBD\b|\bTBR\b|chưa rõ|chưa xác định", re.IGNORECASE)


def _finding(code: str, severity: str, message: str, req_id: Optional[str] = None, **extra: Any) -> Dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "req_id": req_id, **extra}


def _is_compound(statement: str) -> bool:
    """A statement bundling two obligations: a semicolon, or two obligation words ("must", "phải", ...)
    with an 'and'/'và' or a sentence break between them, so each side states its own duty.

    One obligation with several effects ("confirms the booking and sends an SMS") or a range
    ("at least 1 hour and at most 4 hours") is one requirement, not a compound one.
    """
    text = _QUOTED_RE.sub('"…"', (statement or "").strip())
    if ";" in text:
        return True
    modals = [match.start() for match in _MODAL_RE.finditer(text)]
    if len(modals) < 2:
        return False
    return _CLAUSE_BREAK_RE.search(text, modals[0] + 1, modals[-1]) is not None


def _acceptance_problem(req: Dict[str, Any]) -> Optional[str]:
    """``no_acceptance`` / ``tbd_acceptance`` when a requirement cannot be tested, else None."""
    acs = req.get("acceptance_criteria") or []
    if not acs:
        return "no_acceptance"
    for ac in acs:
        joined = " ".join(str(ac.get(k, "")) for k in ("given", "when", "then"))
        if not str(ac.get("then", "")).strip() or _TBD_RE.search(joined):
            return "tbd_acceptance"
    return None


def _requirement_findings(reqs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per-requirement checklist findings."""
    findings: List[Dict[str, Any]] = []
    for req in reqs:
        rid = req.get("req_id")
        statement = str(req.get("statement") or "")
        if not (req.get("graph_node_ids") or req.get("source_rowids")):
            findings.append(_finding("missing_traceability", "error",
                                     "Requirement has no link to meeting evidence or a graph node.", rid))
        if (req.get("verification_method") or "") not in ("test", "demonstration", "inspection", "analysis"):
            findings.append(_finding("missing_verification", "warning",
                                     "Requirement has no verification method.", rid))
        # Untestability blocks sign-off only for must-have requirements; it is advisory otherwise.
        severity = "error" if req.get("priority") == "must" else "warning"
        problem = _acceptance_problem(req)
        if problem == "no_acceptance":
            findings.append(_finding("untestable", severity,
                                     "Requirement has no acceptance criteria to verify against.", rid))
        elif problem == "tbd_acceptance":
            findings.append(_finding("untestable", severity,
                                     "Acceptance criteria are incomplete or still TBD.", rid))
        # Vague wording is only worth flagging when there are no acceptance criteria to pin it down.
        if not (req.get("acceptance_criteria")) and _AMBIGUOUS_RE.search(statement):
            findings.append(_finding("ambiguous", "warning",
                                     "Statement uses vague wording that cannot be objectively verified.", rid))
        if _is_compound(statement):
            findings.append(_finding("compound", "error",
                                     "Statement bundles multiple requirements; split into atomic ones.", rid))
    return findings


def _structure_findings(markdown: str, standard: str) -> List[Dict[str, Any]]:
    """Findings for mandated top-level chapters of the standard that the document is missing.

    Checked by chapter number ("## 3.") so the check is independent of document language. Subsections are
    not flagged — a standard subsection with no requirement is expected and is collapsed by the template.
    """
    text = markdown or ""
    findings: List[Dict[str, Any]] = []
    for section in get_template(standard).sections():
        number = section.title.split(".", 1)[0].strip()
        if number.isdigit() and f"## {number}." not in text:
            findings.append(_finding("missing_section", "error",
                                     f"Mandated section '{section.title}' is missing.", None, section=section.title))
    return findings


def _tokens(text: str) -> set:
    return {w.lower() for w in _WORD_RE.findall(text or "") if len(w) > 2}


def _lexical_pairs(statements: List[str], threshold: float) -> List[Tuple[int, int, float]]:
    """Requirement pairs with high Jaccard token overlap, when embeddings are unavailable."""
    toks = [_tokens(s) for s in statements]
    pairs: List[Tuple[int, int, float]] = []
    for i in range(len(toks)):
        for j in range(i + 1, len(toks)):
            union = toks[i] | toks[j]
            if not union:
                continue
            sim = len(toks[i] & toks[j]) / len(union)
            if sim >= threshold:
                pairs.append((i, j, sim))
    return pairs


def _classify_pair(llm: Any, a: str, b: str) -> str:
    """Ask the LLM whether two requirements are duplicate/conflict/distinct; distinct on any failure."""
    if llm is None:
        return "duplicate"  # similarity already high; without an LLM, flag as a possible duplicate
    prompt = (
        "Two software requirements are below. Answer with one word: 'duplicate' if they state the same "
        "requirement, 'conflict' if they contradict each other, or 'distinct' otherwise.\n\n"
        f"A: {a}\nB: {b}"
    )
    try:
        answer = llm.chat(
            [{"role": "system", "content": "You classify requirement pairs. Reply with one word only."},
             {"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=8,
        ).strip().lower()
    except Exception as exc:  # noqa: BLE001 - dedup must never break verification
        logger.warning("Requirement pair classification failed: %s", exc)
        return "distinct"
    if "conflict" in answer:
        return "conflict"
    if "duplicate" in answer or "same" in answer:
        return "duplicate"
    return "distinct"


def _duplicate_findings(reqs: List[Dict[str, Any]], llm: Any) -> List[Dict[str, Any]]:
    """Duplicate/conflict findings from embedding (or lexical) similarity confirmed by the LLM."""
    statements = [str(r.get("statement") or "") for r in reqs]
    if len(statements) < 2:
        return []
    pairs = similar_pairs(statements, threshold=_SIM_THRESHOLD)
    confirmable = pairs is not None  # embeddings worked -> we can trust the LLM confirmation
    if pairs is None:
        pairs = _lexical_pairs(statements, _LEXICAL_THRESHOLD)
    pairs = sorted(pairs, key=lambda p: p[2], reverse=True)[:_MAX_LLM_PAIRS]
    findings: List[Dict[str, Any]] = []
    for i, j, sim in pairs:
        verdict = _classify_pair(llm, statements[i], statements[j]) if confirmable else "possible_duplicate"
        a_id, b_id = reqs[i].get("req_id"), reqs[j].get("req_id")
        if verdict == "conflict":
            findings.append(_finding("conflict", "error",
                                     f"Requirements {a_id} and {b_id} appear to contradict each other.",
                                     a_id, related_req_id=b_id, similarity=round(sim, 3)))
        elif verdict in ("duplicate", "possible_duplicate"):
            sev = "warning"
            findings.append(_finding("duplicate" if verdict == "duplicate" else "possible_duplicate", sev,
                                     f"Requirements {a_id} and {b_id} look like duplicates.",
                                     a_id, related_req_id=b_id, similarity=round(sim, 3)))
    return findings


def _metrics(reqs: List[Dict[str, Any]], findings: List[Dict[str, Any]], rtm: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate quality metrics from the findings."""
    total = len(reqs)
    errored_ids = {f["req_id"] for f in findings if f["severity"] == "error" and f.get("req_id")}
    traced = sum(1 for r in reqs if r.get("graph_node_ids") or r.get("source_rowids"))
    grounded = sum(1 for r in reqs if r.get("source_rowids"))
    testable = sum(1 for r in reqs if _acceptance_problem(r) is None)
    by_code: Dict[str, int] = {}
    for f in findings:
        by_code[f["code"]] = by_code.get(f["code"], 0) + 1
    empty_rtm_rows = sum(1 for row in rtm if not (row.get("graph_node_ids") or row.get("source_rowids")))

    def pct(n: int) -> float:
        return round(100.0 * n / total, 1) if total else 0.0

    return {
        "requirements_total": total,
        "requirements_passing": total - len(errored_ids),
        "pass_rate": pct(total - len(errored_ids)),
        "traceability_completeness": pct(traced),
        "source_grounding": pct(grounded),
        "testable_rate": pct(testable),
        "error_count": sum(1 for f in findings if f["severity"] == "error"),
        "warning_count": sum(1 for f in findings if f["severity"] == "warning"),
        "rtm_empty_rows": empty_rtm_rows,
        "by_code": by_code,
    }


def _verify_dir(report_id: str) -> str:
    path = os.path.join(ReportManager.report_dir(report_id), VERIFY_SUBDIR)
    os.makedirs(path, exist_ok=True)
    return path


def _verify_path(report_id: str, version: int) -> str:
    return os.path.join(_verify_dir(report_id), f"{int(version):04d}.json")


def run_verification(report_id: str, *, llm_client: Any = None) -> Dict[str, Any]:
    """Verify the report's current version and persist the result; returns the stored result."""
    state = ReportManager.get_state(report_id)
    if state is None:
        raise ValueError(f"Report not found: {report_id}")
    content = ReportManager.get_content(report_id) or {}
    domain = content.get("domain") or ""
    reqs = current_requirements(content, domain)
    markdown = content.get("markdown_content") or ""
    standard = state.standard

    if llm_client is None:
        try:
            from app.utils.llm_client import LLMClient

            llm_client = LLMClient()
        except Exception:  # noqa: BLE001 - verification still runs its deterministic checks without an LLM
            llm_client = None

    findings = _requirement_findings(reqs)
    findings += _structure_findings(markdown, standard)
    findings += _duplicate_findings(reqs, llm_client)
    # Minimal RTM view for the empty-row metric; tolerant of hand-edited records missing full attributes.
    rtm = [{"req_id": r.get("req_id"), "graph_node_ids": r.get("graph_node_ids") or [],
            "source_rowids": r.get("source_rowids") or []} for r in reqs]

    result = {
        "report_id": report_id,
        "version": state.version,
        "standard": standard,
        "language": detect_document_language(content.get("markdown_content") or "", [r.get("statement", "") for r in reqs]),
        "metrics": _metrics(reqs, findings, rtm),
        "findings": sorted(findings, key=lambda f: 0 if f["severity"] == "error" else 1),
        "generated_at": utc_now_iso(),
    }
    write_json_atomic(_verify_path(report_id, state.version), result)
    return result


def load_verification(report_id: str) -> Optional[Dict[str, Any]]:
    """The stored verification for the report's current version, or None if it was never run or is stale."""
    state = ReportManager.get_state(report_id)
    if state is None:
        return None
    path = os.path.join(ReportManager.report_dir(report_id), VERIFY_SUBDIR, f"{int(state.version):04d}.json")
    data = read_json(path)
    return data if isinstance(data, dict) else None
