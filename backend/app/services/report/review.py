"""Per-requirement review and SRS sign-off.

Each requirement carries a review status (pending / approved / rejected / needs_change) and reviewer
comments, stored in ``reviews.json`` next to the report. Review state lives in its own file so the
compiled document and its versioning (owned elsewhere) are untouched.

Review survives edits by content: a requirement whose statement is unchanged keeps its status across
versions, while one whose statement changed falls back to pending so it is looked at again. A report is
signed off (``approved``) only when every current requirement is approved and the latest verification of
the current version has no error-severity findings; approval records the version and time so a later edit
starts a fresh draft.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any, Dict, List, Optional

from app.models.report_model import ReportManager, ReportStatus
from app.services.report.requirements_sync import current_requirements
from app.services.report.verify import load_verification
from app.utils.json_store import read_json, write_json_atomic
from app.utils.timestamps import utc_now_iso

REVIEW_STATUSES = ("pending", "approved", "rejected", "needs_change")
REPORT_REVIEW_STATES = ("draft", "in_review", "approved")
_REVIEWS_FILE = "reviews.json"


class ReviewError(Exception):
    """A review action that cannot proceed (e.g. approving before every requirement is approved)."""


class ReviewConflict(Exception):
    """The document changed version since the reviewer loaded it."""

    def __init__(self, current_version: int):
        super().__init__(f"The SRS was saved as version {current_version} in the meantime")
        self.current_version = current_version


def _reviews_path(report_id: str) -> str:
    return os.path.join(ReportManager.report_dir(report_id), _REVIEWS_FILE)


def _statement_hash(statement: str) -> str:
    return hashlib.sha1(" ".join((statement or "").split()).lower().encode("utf-8")).hexdigest()


def _empty_reviews() -> Dict[str, Any]:
    return {
        "review_status": "draft",
        "submitted_at": None,
        "approved_at": None,
        "approved_version": None,
        "approved_by": None,
        "baseline_versions": [],
        "items": {},
    }


def _read(report_id: str) -> Dict[str, Any]:
    data = read_json(_reviews_path(report_id))
    if not isinstance(data, dict):
        return _empty_reviews()
    reviews = {**_empty_reviews(), **data, "items": data.get("items") or {}}
    baselines = set(reviews["baseline_versions"] or [])
    if reviews["review_status"] == "approved" and reviews["approved_version"] is not None:
        baselines.add(reviews["approved_version"])
    reviews["baseline_versions"] = sorted(baselines)
    return reviews


def get_baseline_versions(report_id: str) -> set[int]:
    """Read the signed-off versions without reconciling the current review."""
    return set(_read(report_id)["baseline_versions"])


def _requirements(report_id: str) -> List[Dict[str, Any]]:
    content = ReportManager.get_content(report_id) or {}
    return current_requirements(content, content.get("domain") or "")


def _reconcile(reviews: Dict[str, Any], requirements: List[Dict[str, Any]]) -> bool:
    """Drop reviews of removed requirements and reset a requirement whose statement changed. Returns dirty."""
    items = reviews["items"]
    dirty = False
    present = set()
    for req in requirements:
        rid = str(req.get("req_id") or "")
        if not rid:
            continue
        present.add(rid)
        digest = _statement_hash(req.get("statement") or "")
        item = items.get(rid)
        if item is None:
            items[rid] = {"status": "pending", "statement_hash": digest, "comments": [], "updated_at": utc_now_iso()}
            dirty = True
        elif item.get("statement_hash") != digest:
            item.update(status="pending", statement_hash=digest, updated_at=utc_now_iso())
            dirty = True
    for rid in list(items):
        if rid not in present:
            del items[rid]
            dirty = True
    # Reports moved into review before submitted_at was stamped: use the first review decision.
    if reviews["review_status"] != "draft" and not reviews.get("submitted_at"):
        decided = [i.get("updated_at") for i in items.values() if i["status"] != "pending" and i.get("updated_at")]
        if decided:
            reviews["submitted_at"] = min(decided)
            dirty = True
    # A document no longer fully approved cannot stay "approved".
    if reviews["review_status"] == "approved" and any(i["status"] != "approved" for i in items.values()):
        reviews.update(review_status="in_review", approved_at=None, approved_version=None, approved_by=None)
        dirty = True
    return dirty


def get_review_state(report_id: str) -> Dict[str, Any]:
    """The review state reconciled against the current requirements (persisted if reconciliation changed it)."""
    with ReportManager.report_lock(report_id):
        reviews = _read(report_id)
        requirements = _requirements(report_id)
        if _reconcile(reviews, requirements):
            write_json_atomic(_reviews_path(report_id), reviews)
        return _public_state(reviews, requirements)


def _public_state(reviews: Dict[str, Any], requirements: List[Dict[str, Any]]) -> Dict[str, Any]:
    items = reviews["items"]
    rows = [
        {
            "req_id": req.get("req_id"),
            "statement": req.get("statement"),
            "status": items.get(str(req.get("req_id")), {}).get("status", "pending"),
            "comments": items.get(str(req.get("req_id")), {}).get("comments", []),
        }
        for req in requirements
    ]
    counts: Dict[str, int] = {s: 0 for s in REVIEW_STATUSES}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "review_status": reviews["review_status"],
        "approved_at": reviews["approved_at"],
        "approved_version": reviews["approved_version"],
        "approved_by": reviews["approved_by"],
        "submitted_at": reviews["submitted_at"],
        "total": len(rows),
        "counts": counts,
        "requirements": rows,
    }


def _check_version(report_id: str, base_version: int) -> Any:
    state = ReportManager.get_state(report_id)
    if state is None:
        raise ReviewError("Report not found")
    if state.status == ReportStatus.GENERATING:
        raise ReviewError("The SRS is still being compiled")
    if base_version != state.version:
        raise ReviewConflict(state.version)
    return state


def set_requirement_review(
    report_id: str,
    req_id: str,
    status: str,
    base_version: int,
    *,
    comment: Optional[str] = None,
    author: Optional[str] = None,
) -> Dict[str, Any]:
    """Set one requirement's review status and optionally attach a comment (optimistic concurrency)."""
    if status not in REVIEW_STATUSES:
        raise ReviewError(f"status must be one of {list(REVIEW_STATUSES)}")
    with ReportManager.report_lock(report_id):
        _check_version(report_id, base_version)
        reviews = _read(report_id)
        requirements = _requirements(report_id)
        _reconcile(reviews, requirements)
        if req_id not in reviews["items"]:
            raise ReviewError(f"Requirement {req_id} is not in the current document")
        item = reviews["items"][req_id]
        item["status"] = status
        item["updated_at"] = utc_now_iso()
        if comment and comment.strip():
            item.setdefault("comments", []).append(
                {"text": comment.strip(), "author": author or "reviewer", "at": utc_now_iso()}
            )
        # Any review activity moves a draft into review; a change undoes a prior approval.
        if reviews["review_status"] == "draft":
            reviews["review_status"] = "in_review"
            reviews["submitted_at"] = utc_now_iso()
        if reviews["review_status"] == "approved" and status != "approved":
            if reviews["approved_version"] == base_version:
                reviews["baseline_versions"].remove(base_version)
            reviews.update(review_status="in_review", approved_at=None, approved_version=None, approved_by=None)
        write_json_atomic(_reviews_path(report_id), reviews)
        return _public_state(reviews, requirements)


def submit_for_review(report_id: str) -> Dict[str, Any]:
    """Move the report from draft into review."""
    with ReportManager.report_lock(report_id):
        reviews = _read(report_id)
        requirements = _requirements(report_id)
        _reconcile(reviews, requirements)
        if reviews["review_status"] == "draft":
            reviews["review_status"] = "in_review"
        reviews["submitted_at"] = utc_now_iso()
        write_json_atomic(_reviews_path(report_id), reviews)
        return _public_state(reviews, requirements)


def approve(report_id: str, base_version: int, *, approver: Optional[str] = None) -> Dict[str, Any]:
    """Sign the SRS off. Requires every requirement approved and a clean verification of this version."""
    with ReportManager.report_lock(report_id):
        state = _check_version(report_id, base_version)
        reviews = _read(report_id)
        requirements = _requirements(report_id)
        _reconcile(reviews, requirements)
        if not requirements:
            raise ReviewError("The report has no requirements to approve")
        unapproved = [rid for rid, item in reviews["items"].items() if item["status"] != "approved"]
        if unapproved:
            raise ReviewError(f"{len(unapproved)} requirement(s) are not approved yet")
        verification = load_verification(report_id)
        if verification is None or verification.get("version") != state.version:
            raise ReviewError("Run verification on the current version before approving")
        if verification.get("metrics", {}).get("error_count", 0) > 0:
            raise ReviewError("Resolve the error-level verification findings before approving")
        reviews.update(
            review_status="approved",
            approved_at=utc_now_iso(),
            approved_version=state.version,
            approved_by=approver or "reviewer",
        )
        reviews["baseline_versions"] = sorted({*reviews["baseline_versions"], state.version})
        write_json_atomic(_reviews_path(report_id), reviews)
        return _public_state(reviews, requirements)
