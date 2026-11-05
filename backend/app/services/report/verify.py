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
from app.services.report.section_map import IEEE_SPECIFIC, NASA_CSCI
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

# Vague, unverifiable wording, in both document languages. Kept conservative to limit false positives.
_AMBIGUOUS = [
    r"\bfast\b", r"\bquick(?:ly)?\b", r"\beasy\b", r"\buser[- ]friendly\b", r"\bfriendly\b",
    r"\bflexible\b", r"\befficient(?:ly)?\b", r"\brobust\b", r"\bscalable\b", r"\bseamless(?:ly)?\b",
    r"\bintuitive\b", r"\boptimal\b", r"\bappropriate(?:ly)?\b", r"\bas needed\b", r"\bif necessary\b",
    r"\bminimal\b", r"\bseveral\b", r"\bapproximately\b", r"\bbetter\b", r"\bstate[- ]of[- ]the[- ]art\b",
    r"\band/or\b", r"\bsufficient(?:ly)?\b", r"\bas (?:soon|much) as possible\b",
    r"nhanh\b", r"thân thiện", r"dễ\s+dùng", r"dễ\s+dàng", r"linh hoạt", r"hiệu quả",
    r"mạnh mẽ", r"trực quan", r"mượt mà", r"tối ưu", r"phù hợp", r"khi cần", r"nếu cần",
    r"tối thiểu", r"một số", r"khoảng", r"tốt hơn", r"và/hoặc", r"càng.*càng tốt",
]
_AMBIGUOUS_RE = re.compile("|".join(_AMBIGUOUS), re.IGNORECASE)
_MODAL_RE = re.compile(r"\b(shall|must|will)\b|phải|cần", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"[.;]\s+|\n")
_WORD_RE = re.compile(r"[a-zA-ZÀ-ỹ0-9]+", re.UNICODE)
_TBD_RE = re.compile(r"\bTBD\b|\bTBR\b|chưa rõ|chưa xác định", re.IGNORECASE)


def _finding(code: str, severity: str, message: str, req_id: Optional[str] = None, **extra: Any) -> Dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "req_id": req_id, **extra}


def _is_compound(statement: str) -> bool:
    """A statement bundling more than one obligation (clauses split by '.'/';', or two modal verbs)."""
    text = (statement or "").strip()
    clauses = [c for c in _SENTENCE_SPLIT.split(text) if len(c.split()) >= 2]
    if len(clauses) > 1:
        return True
    return len(_MODAL_RE.findall(text)) >= 2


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
        if not str(req.get("rationale") or "").strip():
            findings.append(_finding("missing_rationale", "warning", "Requirement has no rationale.", rid))
        if (req.get("verification_method") or "") not in ("test", "demonstration", "inspection", "analysis"):
            findings.append(_finding("missing_verification", "warning",
                                     "Requirement has no verification method.", rid))
        severity = "error" if req.get("priority") in ("must", "should") else "warning"
        problem = _acceptance_problem(req)
        if problem == "no_acceptance":
            findings.append(_finding("untestable", severity,
                                     "Requirement has no acceptance criteria to verify against.", rid))
        elif problem == "tbd_acceptance":
            findings.append(_finding("untestable", severity,
                                     "Acceptance criteria are incomplete or still TBD.", rid))
        if _AMBIGUOUS_RE.search(statement):
            findings.append(_finding("ambiguous", "warning",
                                     "Statement uses vague wording that cannot be objectively verified.", rid))
        if _is_compound(statement):
            findings.append(_finding("compound", "error",
                                     "Statement bundles multiple requirements; split into atomic ones.", rid))
    return findings


def _structure_findings(markdown: str, standard: str) -> List[Dict[str, Any]]:
    """Findings for mandated sections/subsections of the standard that the document is missing.

    Checked by section number ("## 3.", "### 3.1 ") so the check is independent of document language.
    """
    text = markdown or ""
    findings: List[Dict[str, Any]] = []
    for section in get_template(standard).sections():
        number = section.title.split(".", 1)[0].strip()
        if number.isdigit() and f"## {number}." not in text:
            findings.append(_finding("missing_section", "error",
                                     f"Mandated section '{section.title}' is missing.", None, section=section.title))
    subsections = NASA_CSCI if standard == "nasa" else IEEE_SPECIFIC if standard == "ieee" else []
    for idx, (_key, en_title, _vi) in enumerate(subsections, start=1):
        if f"### 3.{idx} " not in text:
            findings.append(_finding("missing_subsection", "warning",
                                     f"Mandated subsection '3.{idx} {en_title}' is missing.", None,
                                     section=f"3.{idx} {en_title}"))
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
