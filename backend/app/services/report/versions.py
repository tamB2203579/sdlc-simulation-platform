"""Saved SRS versions with optimistic concurrency: a save against an outdated version is rejected."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.models.report_model import ReportManager, ReportState, ReportStatus, snapshot_meta
from app.models.task_model import task_manager
from app.services.report.generator import outline_from_markdown
from app.services.report.identifiers import REQ_ID_PATTERN, build_rtm
from app.services.report.requirements_sync import current_requirements, stamp_requirement_ids
from app.services.report.review import get_baseline_versions
from app.services.report.templates import get_template
from app.services.report.templates.base import open_items_markdown
from app.utils.timestamps import utc_now_iso

# Longest markdown accepted from the editor.
MAX_MARKDOWN_CHARS = 2_000_000

_REQ_ID = re.compile(REQ_ID_PATTERN)


class ReportNotFound(Exception):
    """The report does not exist."""


class ReportNotEditable(Exception):
    """The report cannot be saved while it is still compiling."""


class VersionConflict(Exception):
    """The document was saved by someone else since the caller loaded it."""

    def __init__(self, current_version: int):
        super().__init__(f"The SRS was saved as version {current_version} in the meantime")
        self.current_version = current_version


def traceability_drift(markdown: str, requirements: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Requirement ids missing from the text, and ids cited in the text with no requirement record."""
    in_text = set(_REQ_ID.findall(markdown))
    recorded = {str(req.get("req_id")) for req in requirements if req.get("req_id")}
    return {"missing_req_ids": sorted(recorded - in_text), "unknown_req_ids": sorted(in_text - recorded)}


def _version_info(content: Dict[str, Any], version: int, is_current: bool) -> Dict[str, Any]:
    """Dropdown metadata for one version."""
    return {**snapshot_meta(content, version), "is_current": is_current}


def _freeze_version(state: ReportState, content: Dict[str, Any]) -> None:
    ReportManager.save_version_snapshot(state.report_id, state.version, {
        **content,
        "version": state.version,
        "diagrams": ReportManager.get_diagrams(state.report_id),
    })


def _restore_open_appendix(markdown: str, content: Dict[str, Any], standard: str) -> str:
    section = get_template(standard).sections()[-1]
    published_headings = {entry.get("title") for entry in content.get("sections", [])}
    lang = "vi" if section.vi_title in published_headings else "en"
    heading = section.title_for(lang)
    appendix = f"## {heading}\n\n{open_items_markdown(content.get('open_items') or [], lang)}"
    pattern = rf"^## {re.escape(heading)}[ \t]*\n.*?(?=^##\s|\Z)"
    restored, count = re.subn(pattern, lambda match: appendix + ("\n\n" if match.end() < len(markdown) else ""),
                              markdown, count=1, flags=re.MULTILINE | re.DOTALL)
    return restored if count else f"{markdown.rstrip()}\n\n{appendix}"


def save_edited_version(report_id: str, markdown: str, base_version: int) -> Dict[str, Any]:
    """Save edited markdown as a new version and return the new document; unchanged text is not re-versioned."""
    if not isinstance(markdown, str):
        raise ValueError("markdown_content must be a string")
    if len(markdown) > MAX_MARKDOWN_CHARS:
        raise ValueError(f"The SRS exceeds {MAX_MARKDOWN_CHARS} characters")

    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None:
            raise ReportNotFound("Report not found")
        if state.status == ReportStatus.GENERATING:
            raise ReportNotEditable("The SRS is still being compiled")
        if base_version != state.version:
            raise VersionConflict(state.version)

        content = ReportManager.get_content(report_id) or {}
        canonical_appendix = content.get("canonical_open_items") or content.get("source") == "reconciled"
        if canonical_appendix and markdown != content.get("markdown_content"):
            markdown = _restore_open_appendix(markdown, content, state.standard)
        domain = content.get("domain") or ""
        prior = current_requirements(content, domain)
        issued = (set(content.get("issued_req_ids") or ()) | {r["req_id"] for r in prior}
                  | {r["req_id"] for r in content.get("requirements") or [] if r.get("req_id")}
                  | set(_REQ_ID.findall(content.get("markdown_content") or "")))  # ids of blocks this save folds or drops
        markdown, synced = stamp_requirement_ids(markdown, prior, domain, issued,
                                                 previous_markdown=content.get("markdown_content") or "")
        if content.get("markdown_content", "") == markdown:
            return {**content, "version": state.version}

        _freeze_version(state, content)

        now = utc_now_iso()
        new_version = state.version + 1
        updated = {
            **content,
            "markdown_content": markdown,
            "sections": outline_from_markdown(markdown, content.get("sections")),
            "requirements": synced,
            "requirements_synced": True,
            "rtm": build_rtm(synced),
            "traceability_drift": traceability_drift(markdown, synced),
            "issued_req_ids": sorted(issued | {r["req_id"] for r in synced}),
            "version": new_version,
            "source": "edited",
            "saved_at": now,
            "updated_at": now,
        }
        if canonical_appendix:
            updated["canonical_open_items"] = True
        ReportManager.save_content(report_id, updated)
        state.version = new_version
        ReportManager.save_state(state)
        return updated


def settle_interrupted(report_id: str) -> None:
    """Mark a report failed when it says it is compiling but its background task is gone, e.g. after a server restart."""
    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None or state.status != ReportStatus.GENERATING or task_manager.is_active(state.generate_task_id):
            return
        state.status = ReportStatus.FAILED
        state.current_stage = "failed"
        state.error = "The compilation was interrupted, for example by a server restart. Compile the SRS again."
        ReportManager.save_state(state)


def begin_recompile(report_id: str, graph_id: Optional[str] = None, generate_task_id: Optional[str] = None) -> ReportState:
    """Prepare an existing report to be compiled again; its current document is kept as a version."""
    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None:
            raise ReportNotFound("Report not found")

        content = ReportManager.get_content(report_id) or {}
        if content.get("markdown_content") or content.get("source") == "edited":
            _freeze_version(state, content)
            state.version += 1
        ReportManager.save_content(report_id, {"report_id": report_id, "markdown_content": "", "sections": [],
                                               "requirements": [], "rtm": [], "open_items": []})

        state.status = ReportStatus.GENERATING
        state.generate_task_id = generate_task_id
        state.progress = 0
        state.current_stage = None
        state.error = None
        if graph_id:
            state.graph_id = graph_id
        ReportManager.save_state(state)
        return state


def list_versions(report_id: str) -> List[Dict[str, Any]]:
    """Every version of a report, newest first, with current and baseline flags."""
    state = ReportManager.get_state(report_id)
    if state is None:
        raise ReportNotFound("Report not found")

    versions = [_version_info(ReportManager.get_content(report_id) or {}, state.version, True)]
    indexed = {entry["version"]: entry for entry in ReportManager.version_index(report_id)}
    for number in reversed(ReportManager.list_version_snapshots(report_id)):
        if number >= state.version:
            continue
        if number in indexed:
            versions.append({**indexed[number], "is_current": False})
            continue
        snapshot = ReportManager.get_version_snapshot(report_id, number)  # snapshot missing from the index
        if snapshot is not None:
            versions.append(_version_info(snapshot, number, False))
    baselines = get_baseline_versions(report_id)
    return [{**entry, "is_baseline": entry["version"] in baselines} for entry in versions]


def get_version(report_id: str, version: int) -> Optional[Dict[str, Any]]:
    """The document as it was at one version, or None if that version does not exist."""
    state = ReportManager.get_state(report_id)
    if state is None:
        raise ReportNotFound("Report not found")
    if version == state.version:
        return {**(ReportManager.get_content(report_id) or {}), "version": version}
    snapshot = ReportManager.get_version_snapshot(report_id, version)
    return {**snapshot, "version": version} if snapshot is not None else None
