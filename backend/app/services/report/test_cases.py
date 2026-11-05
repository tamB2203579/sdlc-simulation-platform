"""Generate acceptance test cases from the requirements' verification method and acceptance criteria.

Each Given/When/Then acceptance criterion becomes one test case: its preconditions, steps and expected
result come straight from the criterion, and the method (Test / Demonstration / Inspection / Analysis)
from the requirement's verification method. Nothing is invented — a missing field becomes ``TBD`` (which
the verification checklist already flags), so the generated suite never fabricates data or results.

Cases are stored per version under ``test_cases/NNNN.json`` and keyed by requirement statement, so
regenerating only rebuilds cases for requirements whose statement changed; hand-edited cases survive a
regenerate as long as their requirement's statement is unchanged.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any, Dict, List, Optional

from app.models.report_model import ReportManager, ReportStatus
from app.services.report.requirements_sync import current_requirements
from app.utils.json_store import read_json, write_json_atomic
from app.utils.timestamps import utc_now_iso

TEST_CASES_SUBDIR = "test_cases"
VALID_METHODS = ("test", "demonstration", "inspection", "analysis")
TBD = "TBD"


class TestCaseError(Exception):
    """A test-case action that cannot proceed."""


class TestCaseConflict(Exception):
    """The document changed version since the caller loaded it."""

    def __init__(self, current_version: int):
        super().__init__(f"The SRS was saved as version {current_version} in the meantime")
        self.current_version = current_version


def _dir(report_id: str) -> str:
    path = os.path.join(ReportManager.report_dir(report_id), TEST_CASES_SUBDIR)
    os.makedirs(path, exist_ok=True)
    return path


def _path(report_id: str, version: int) -> str:
    return os.path.join(_dir(report_id), f"{int(version):04d}.json")


def _statement_hash(statement: str) -> str:
    return hashlib.sha1(" ".join((statement or "").split()).lower().encode("utf-8")).hexdigest()


def _cases_for(req: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Deterministic test cases for one requirement, one per acceptance criterion (TBD when absent)."""
    rid = str(req.get("req_id") or "")
    method = req.get("verification_method") if req.get("verification_method") in VALID_METHODS else "inspection"
    criteria = req.get("acceptance_criteria") or []
    cases: List[Dict[str, Any]] = []
    if not criteria:
        cases.append(_case(rid, 1, method, TBD, TBD, f"Verify: {req.get('statement') or rid}", TBD))
        return cases
    for index, ac in enumerate(criteria, start=1):
        cases.append(_case(
            rid, index, method,
            preconditions=str(ac.get("given") or "").strip() or TBD,
            test_data=TBD,
            steps=str(ac.get("when") or "").strip() or TBD,
            expected_result=str(ac.get("then") or "").strip() or TBD,
        ))
    return cases


def _case(req_id: str, index: int, method: str, preconditions: str, test_data: str,
          steps: str, expected_result: str) -> Dict[str, Any]:
    return {
        "case_id": f"TC-{req_id}-{index}",
        "req_id": req_id,
        "method": method,
        "preconditions": preconditions,
        "test_data": test_data,
        "steps": steps,
        "expected_result": expected_result,
        "source": "generated",
        "updated_at": utc_now_iso(),
    }


def _empty() -> Dict[str, Any]:
    return {"version": None, "items": {}}


def _read_store(report_id: str, version: int) -> Dict[str, Any]:
    data = read_json(_path(report_id, version))
    if not isinstance(data, dict):
        return _empty()
    return {"version": version, "items": data.get("items") or {}}


def _public(store: Dict[str, Any], requirements: List[Dict[str, Any]], version: int) -> Dict[str, Any]:
    items = store["items"]
    cases: List[Dict[str, Any]] = []
    by_requirement: Dict[str, List[str]] = {}
    for req in requirements:
        rid = str(req.get("req_id") or "")
        entry = items.get(rid) or {}
        rid_cases = entry.get("cases") or []
        cases.extend(rid_cases)
        by_requirement[rid] = [c["case_id"] for c in rid_cases]
    return {"version": version, "total": len(cases), "cases": cases, "by_requirement": by_requirement}


def generate_test_cases(report_id: str) -> Dict[str, Any]:
    """Build (or rebuild) the acceptance test suite for the current version; keeps unchanged cases."""
    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None:
            raise TestCaseError("Report not found")
        if state.status == ReportStatus.GENERATING:
            raise TestCaseError("The SRS is still being compiled")
        content = ReportManager.get_content(report_id) or {}
        requirements = current_requirements(content, content.get("domain") or "")
        store = _read_store(report_id, state.version)
        items = store["items"]
        present = set()
        for req in requirements:
            rid = str(req.get("req_id") or "")
            if not rid:
                continue
            present.add(rid)
            digest = _statement_hash(req.get("statement") or "")
            entry = items.get(rid)
            if entry is None or entry.get("statement_hash") != digest:
                items[rid] = {"statement_hash": digest, "cases": _cases_for(req)}
        for rid in list(items):
            if rid not in present:
                del items[rid]
        write_json_atomic(_path(report_id, state.version), {"version": state.version, "items": items})
        return _public(store, requirements, state.version)


def load_test_cases(report_id: str) -> Optional[Dict[str, Any]]:
    """The stored test suite for the current version, or None if it has not been generated."""
    state = ReportManager.get_state(report_id)
    if state is None:
        return None
    if not os.path.isfile(_path(report_id, state.version)):
        return None
    content = ReportManager.get_content(report_id) or {}
    requirements = current_requirements(content, content.get("domain") or "")
    return _public(_read_store(report_id, state.version), requirements, state.version)


def update_test_case(report_id: str, case_id: str, patch: Dict[str, Any], base_version: int) -> Dict[str, Any]:
    """Edit one generated test case (optimistic concurrency on the report version)."""
    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None:
            raise TestCaseError("Report not found")
        if base_version != state.version:
            raise TestCaseConflict(state.version)
        store = _read_store(report_id, state.version)
        target = None
        for entry in store["items"].values():
            for case in entry.get("cases") or []:
                if case.get("case_id") == case_id:
                    target = case
                    break
            if target:
                break
        if target is None:
            raise TestCaseError(f"Test case {case_id} not found")
        for key in ("method", "preconditions", "test_data", "steps", "expected_result"):
            if key in patch and patch[key] is not None:
                target[key] = str(patch[key])
        target["source"] = "edited"
        target["updated_at"] = utc_now_iso()
        write_json_atomic(_path(report_id, state.version), {"version": state.version, "items": store["items"]})
        content = ReportManager.get_content(report_id) or {}
        requirements = current_requirements(content, content.get("domain") or "")
        return _public(store, requirements, state.version)


def test_cases_markdown(report_id: str) -> str:
    """An 'Acceptance Test Cases' Markdown table for exports, or empty when none were generated."""
    suite = load_test_cases(report_id)
    if not suite or not suite["cases"]:
        return ""
    rows = [
        "## Acceptance Test Cases",
        "",
        "| Test case | Requirement | Method | Preconditions | Steps | Expected result |",
        "|---|---|---|---|---|---|",
    ]
    for c in suite["cases"]:
        cells = [c["case_id"], f"[{c['req_id']}]", c["method"], c["preconditions"], c["steps"], c["expected_result"]]
        rows.append("| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in cells) + " |")
    return "\n".join(rows)
