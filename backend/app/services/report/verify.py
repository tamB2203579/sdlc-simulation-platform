"""Automatic SRS verification: per-requirement checklist, mandated sections and duplicate/conflict pairs, stored per version."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

import mistune

from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager
from app.services.meeting.run_state import RunStore
from app.services.meeting.transcript import fetch_utterances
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
# Reasoning models spend completion tokens before writing the visible verdict.
_PAIR_CLASSIFICATION_TOKENS = 1536

# Clearly vague wording in both languages, flagged only without acceptance criteria to limit false positives.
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
    """A statement bundling two obligations; one obligation with several effects or a range is not compound."""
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
        elif req.get("traceability_needs_review"):
            findings.append(_finding("traceability_needs_review", "warning",
                                     "The statement changed. Check whether the existing evidence still supports it.", rid))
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


def _heading_text(token: Dict[str, Any]) -> str:
    if "children" in token:
        return "".join(_heading_text(child) for child in token["children"])
    return token.get("raw", "")


def _structure_findings(markdown: str, standard: str) -> List[Dict[str, Any]]:
    """Check real, nonempty top-level chapters against the template's chapter titles."""
    parse = mistune.create_markdown(renderer="ast")
    populated = set()
    heading = None
    for token in parse(markdown or ""):
        kind = token["type"]
        if kind == "heading":
            level = token["attrs"]["level"]
            if level <= 2:
                heading = " ".join(_heading_text(token).casefold().split()) if level == 2 else None
        elif heading and kind not in ("blank_line", "thematic_break", "block_html"):
            if kind != "block_code" or token.get("raw", "").strip():
                populated.add(heading)
    findings: List[Dict[str, Any]] = []
    for section in get_template(standard).sections():
        # A chapter counts under either its English or its Vietnamese heading.
        names = {" ".join(title.casefold().split()) for title in (section.title, section.vi_title) if title}
        if not names & populated:
            findings.append(_finding("missing_section", "error",
                                     f"Required chapter '{section.title}' is missing or empty.", None, section=section.title))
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
    """Return the classification, or inconclusive if it could not be obtained."""
    if llm is None:
        return "inconclusive"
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
            max_tokens=_PAIR_CLASSIFICATION_TOKENS,
        ).strip().lower().rstrip(".")
    except Exception as exc:  # noqa: BLE001 - dedup must never break verification
        logger.warning("Requirement pair classification failed: %s", exc)
        return "inconclusive"
    return answer if answer in ("conflict", "duplicate", "distinct") else "inconclusive"


def _evidence_supports(llm: Any, statement: str, evidence: List[str]) -> bool:
    """True only when the LLM answers that the meeting evidence supports every part of the statement."""
    prompt = (
        "Meeting statements:\n" + "\n".join(f"- {line}" for line in evidence)
        + f"\n\nRequirement: {statement}\n\n"
        "Is every part of the requirement stated or directly implied by the meeting statements? "
        "Answer with one word: 'yes' or 'no'."
    )
    try:
        answer = llm.chat(
            [{"role": "system", "content": "You check requirements against their source. Reply with one word only."},
             {"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=_PAIR_CLASSIFICATION_TOKENS,
        ).strip().lower().rstrip(".")
    except Exception as exc:  # noqa: BLE001 - the recheck must never break verification
        logger.warning("Traceability recheck failed: %s", exc)
        return False
    return answer == "yes"


def _recheck_traceability(reqs: List[Dict[str, Any]], llm: Any, db_path: str) -> List[str]:
    """Ids of changed requirements whose meeting evidence still supports the new statement."""
    flagged = [r for r in reqs if r.get("traceability_needs_review") and r.get("source_rowids")]
    if llm is None or not flagged:
        return []
    confirmed = []
    for req in flagged:
        evidence = [
            u.content for rowid in req["source_rowids"]
            for u in fetch_utterances(db_path, after_rowid=int(rowid) - 1, until_rowid=int(rowid))
            if u.content
        ]
        if evidence and _evidence_supports(llm, str(req.get("statement") or ""), evidence):
            confirmed.append(req["req_id"])
    return confirmed


def _duplicate_findings(reqs: List[Dict[str, Any]], llm: Any,
                        coverage: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Duplicate/conflict findings from embedding (or lexical) similarity confirmed by the LLM."""
    statements = [str(r.get("statement") or "") for r in reqs]
    if coverage is None:
        coverage = {}
    coverage.update(status="complete", candidates=0, classified=0, inconclusive=0, skipped=0)
    if len(statements) < 2:
        return []
    pairs = similar_pairs(statements, threshold=_SIM_THRESHOLD)
    confirmable = pairs is not None and llm is not None
    if pairs is None:
        pairs = _lexical_pairs(statements, _LEXICAL_THRESHOLD)
    coverage.update(candidates=len(pairs), skipped=max(0, len(pairs) - _MAX_LLM_PAIRS))
    pairs = sorted(pairs, key=lambda p: p[2], reverse=True)[:_MAX_LLM_PAIRS]
    findings: List[Dict[str, Any]] = []
    for i, j, sim in pairs:
        verdict = _classify_pair(llm, statements[i], statements[j]) if confirmable else "inconclusive"
        if verdict == "inconclusive":
            coverage["inconclusive"] += 1
            verdict = "possible_duplicate"
        else:
            coverage["classified"] += 1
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
    if not confirmable or coverage["inconclusive"] or coverage["skipped"]:
        coverage["status"] = "partial"
        findings.append(_finding("pair_check_incomplete", "warning",
                                 "Duplicate and conflict checks were incomplete. Review similar requirements manually."))
    return findings


def _metrics(reqs: List[Dict[str, Any]], findings: List[Dict[str, Any]], rtm: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate quality metrics from the findings."""
    total = len(reqs)
    errored_ids = {f["req_id"] for f in findings if f["severity"] == "error" and f.get("req_id")}
    traced = sum(1 for r in reqs if not r.get("traceability_needs_review")
                 and (r.get("graph_node_ids") or r.get("source_rowids")))
    grounded = sum(1 for r in reqs if not r.get("traceability_needs_review") and r.get("source_rowids"))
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
    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None:
            raise ValueError(f"Report not found: {report_id}")
        if state.status == ReportStatus.GENERATING:
            raise ValueError("The SRS is still being compiled")
        content = ReportManager.get_content(report_id) or {}
    domain = content.get("domain") or ""
    reqs = current_requirements(content, domain)
    # Approving the changed statement is the reviewer's confirmation that its evidence still holds.
    from app.services.report.review import approved_unchanged  # review imports this module

    confirmed = approved_unchanged(report_id, reqs)
    reqs = [{**r, "traceability_needs_review": False} if r.get("req_id") in confirmed else r for r in reqs]
    markdown = content.get("markdown_content") or ""
    standard = state.standard

    if llm_client is None:
        try:
            from app.utils.llm_client import LLMClient

            llm_client = LLMClient()
        except Exception:  # noqa: BLE001 - verification still runs its deterministic checks without an LLM
            llm_client = None

    rechecked = _recheck_traceability(reqs, llm_client, RunStore(SimulationManager.sim_dir(state.simulation_id)).db_path)
    reqs = [{**r, "traceability_needs_review": False} if r.get("req_id") in rechecked else r for r in reqs]

    findings = _requirement_findings(reqs)
    findings += _structure_findings(markdown, standard)
    pair_check: Dict[str, Any] = {}
    findings += _duplicate_findings(reqs, llm_client, pair_check)
    # Minimal RTM view for the empty-row metric; tolerant of hand-edited records missing full attributes.
    rtm = [{"req_id": r.get("req_id"), "graph_node_ids": r.get("graph_node_ids") or [],
            "source_rowids": r.get("source_rowids") or []} for r in reqs]

    result = {
        "report_id": report_id,
        "version": state.version,
        "standard": standard,
        "language": detect_document_language(content.get("markdown_content") or "", [r.get("statement", "") for r in reqs]),
        "metrics": _metrics(reqs, findings, rtm),
        "pair_check": pair_check,
        "traceability_rechecked": rechecked,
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
    # Earlier results cannot tell whether the pair check ran or whether chapter headings were real.
    return data if isinstance(data, dict) and isinstance(data.get("pair_check"), dict) else None
