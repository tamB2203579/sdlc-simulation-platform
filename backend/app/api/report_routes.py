"""Report API routes: SRS compilation, realtime streaming, retrieval."""

from __future__ import annotations

import threading
from typing import Any, Dict

from flask import Blueprint, Response, jsonify, request

from app.models.report_model import ReportManager, ReportStatus, VALID_STANDARDS, DEFAULT_STANDARD
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.models.task_model import task_manager, TaskStatus
from app.services.report.diagrams import DIAGRAM_TYPES, diagram_patch_error, generate_and_save_diagram
from app.services.report.export import ExportError, ExportFormatError, ExportNotReady, ExportUnavailable, export_report
from app.services.report.generator import generate_and_save_report
from app.services.report.graph_sync import sync_in_background
from app.services.report.requirements_sync import current_requirements
from app.services.report.review import (
    ReviewConflict,
    ReviewError,
    approve,
    get_review_state,
    set_requirement_review,
    submit_for_review,
)
from app.services.report.test_cases import (
    TestCaseConflict,
    TestCaseError,
    generate_test_cases,
    load_test_cases,
    update_test_case,
)
from app.services.report.verify import load_verification, run_verification
from app.services.report.versions import (
    ReportNotEditable,
    ReportNotFound,
    VersionConflict,
    begin_recompile,
    get_version,
    list_versions,
    save_edited_version,
    settle_interrupted,
    traceability_drift,
)
from app.utils.locks import KeyedLocks
from app.utils.logger import get_logger
from app.utils.request_body import json_object_body
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

report_bp = Blueprint("report", __name__, url_prefix="/api/report")

# Two requests for one standard must not both start a compilation.
_compile_locks: KeyedLocks[threading.Lock] = KeyedLocks(threading.Lock)

# A report may only be compiled once the meeting has finished.
_REPORTABLE_STATUSES = frozenset({SimulationStatus.COMPLETED, SimulationStatus.STOPPED})


def _generate_task(report_id: str, task_id: str) -> None:
    """Background SRS compilation; failures are surfaced to the task and the report state."""
    try:
        task_manager.update(task_id, status=TaskStatus.PROCESSING, message="Generating SRS...", progress=5)
        generate_and_save_report(
            report_id,
            progress_callback=lambda msg, pct: task_manager.update(task_id, message=msg, progress=pct),
        )
        task_manager.complete(task_id, result={"report_id": report_id}, message="SRS generated.")
    except Exception as exc:  # noqa: BLE001 - report state already marked failed by the generator
        logger.exception("Report generation task failed for %s", report_id)
        task_manager.fail(task_id, error=str(exc), message=f"Generation failed: {exc}")


@report_bp.post("/generate")
def generate_report():
    """Start async SRS compilation; one report per standard, so recompiling a standard reuses its report."""
    data = json_object_body()
    sim_id = str(data.get("simulation_id") or "").strip()
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "A valid simulation_id is required"}), 400

    sim = SimulationManager.get_simulation(sim_id)
    if sim is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    if sim.status not in _REPORTABLE_STATUSES:
        return jsonify({"success": False, "error": "The meeting has not finished yet"}), 409

    standard = str(data.get("standard") or DEFAULT_STANDARD).lower()
    if standard not in VALID_STANDARDS:
        return jsonify({"success": False, "error": f"standard must be one of {list(VALID_STANDARDS)}"}), 400

    # Only the simulation's own graph: a graph_id from the body could point the report at another project.
    graph_id = sim.graph_id
    with _compile_locks.get(f"{sim_id}:{standard}"):
        existing = ReportManager.by_simulation(sim_id, standard)
        if existing is not None and existing.status == ReportStatus.GENERATING and task_manager.is_active(
            existing.generate_task_id
        ):
            return jsonify({"success": False, "error": f"The {standard.upper()} SRS is already being compiled"}), 409
        # The task exists before the report says it is compiling, so a reader never sees it as interrupted.
        task = task_manager.create("report_generate")
        if existing is not None:
            state = begin_recompile(existing.report_id, graph_id, task.task_id)
        else:
            state = ReportManager.create_report(sim_id, sim.project_id, graph_id, standard, task.task_id)

    threading.Thread(target=_generate_task, args=(state.report_id, task.task_id), daemon=True).start()
    return jsonify({"success": True, "data": {
        "report_id": state.report_id,
        "task_id": task.task_id,
        "status": state.status.value,
        "standard": state.standard,
        "version": state.version,
        "replaced": existing is not None,
    }}), 202


def _realtime_payload(state) -> Dict[str, Any]:
    """State + whatever document exists so far, for the report streaming view."""
    content = ReportManager.get_content(state.report_id) or {}
    return {
        "report_id": state.report_id,
        "simulation_id": state.simulation_id,
        "status": state.status.value,
        "current_stage": state.current_stage,
        "progress": state.progress,
        "is_generating": state.status == ReportStatus.GENERATING,
        "error": state.error,
        "standard": state.standard,
        "version": state.version,
        "markdown_content": content.get("markdown_content", ""),
        "sections": content.get("sections", []),
        "requirements": content.get("requirements", []),
    }


@report_bp.get("/<report_id>/realtime")
def report_realtime(report_id: str):
    """Compilation progress plus the document built so far (markdown, sections, requirements)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    settle_interrupted(report_id)
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, "data": _realtime_payload(state)})


def _settle_simulation_reports(sim_id: str) -> None:
    """Bring the status of a simulation's reports up to date before listing them."""
    for state in ReportManager.list_by_simulation(sim_id):
        settle_interrupted(state.report_id)


def _summary(state) -> Dict[str, Any]:
    """Report metadata without the document."""
    return {
        "report_id": state.report_id,
        "simulation_id": state.simulation_id,
        "status": state.status.value,
        "standard": state.standard,
        "version": state.version,
        "updated_at": state.updated_at,
    }


@report_bp.get("/by-simulation/<sim_id>")
def report_by_simulation(sim_id: str):
    """Most recently active report for a simulation, or the one of ?standard= (the report workspace loads this first)."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    standard = (request.args.get("standard") or "").lower() or None
    if standard is not None and standard not in VALID_STANDARDS:
        return jsonify({"success": False, "error": f"standard must be one of {list(VALID_STANDARDS)}"}), 400
    _settle_simulation_reports(sim_id)
    state = ReportManager.by_simulation(sim_id, standard)
    if state is None:
        return jsonify({"success": False, "error": "No report for this simulation"}), 404
    return jsonify({"success": True, "data": _summary(state)})


@report_bp.get("/by-simulation/<sim_id>/reports")
def reports_by_simulation(sim_id: str):
    """One report per SRS standard for a simulation, most recently active first."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    _settle_simulation_reports(sim_id)
    return jsonify({"success": True, "data": [_summary(s) for s in ReportManager.list_by_simulation(sim_id)]})


def _diagram_task(report_id: str, diagram_type: str, task_id: str) -> None:
    """Background diagram generation; surfaces failures to the task."""
    try:
        task_manager.update(task_id, status=TaskStatus.PROCESSING, message="Generating diagram...", progress=10)
        record = generate_and_save_diagram(
            report_id,
            diagram_type,
            progress_callback=lambda msg, pct: task_manager.update(task_id, message=msg, progress=pct),
        )
        task_manager.complete(task_id, result={"diagram_id": record["diagram_id"], "type": diagram_type})
    except Exception as exc:  # noqa: BLE001
        logger.exception("Diagram task failed for %s/%s", report_id, diagram_type)
        task_manager.fail(task_id, error=str(exc), message=f"Diagram generation failed: {exc}")


@report_bp.post("/<report_id>/diagrams/generate")
def generate_diagram_route(report_id: str):
    """Start async generation of a new diagram of one type for a compiled report."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404

    data = json_object_body()
    diagram_type = str(data.get("type") or "").strip().lower()
    if diagram_type not in DIAGRAM_TYPES:
        return jsonify({"success": False, "error": f"type must be one of {list(DIAGRAM_TYPES)}"}), 400

    content = ReportManager.get_content(report_id)
    if not content or not content.get("requirements"):
        return jsonify({"success": False, "error": "Report has no requirements yet"}), 409

    task = task_manager.create("diagram_generate")
    threading.Thread(target=_diagram_task, args=(report_id, diagram_type, task.task_id), daemon=True).start()
    return jsonify({"success": True, "data": {"task_id": task.task_id, "type": diagram_type}}), 202


@report_bp.post("/<report_id>/diagrams/generate/status")
def diagram_generate_status(report_id: str):
    """Poll a diagram generation task."""
    data = json_object_body()
    task = task_manager.get(str(data.get("task_id") or ""))
    if task is None:
        return jsonify({"success": False, "error": "Task not found"}), 404
    return jsonify({"success": True, "data": task.to_dict()})


@report_bp.get("/<report_id>/diagrams")
def list_diagrams(report_id: str):
    """All design diagrams for a report (Mermaid source, renders, and linked requirement ids)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    if ReportManager.get_state(report_id) is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, "data": ReportManager.get_diagrams(report_id)})


@report_bp.delete("/<report_id>/diagrams/<diagram_id>")
def delete_diagram(report_id: str, diagram_id: str):
    """Delete one diagram from a report."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    if not ReportManager.delete_diagram(report_id, diagram_id):
        return jsonify({"success": False, "error": "Diagram not found"}), 404
    return jsonify({"success": True, "data": {"diagram_id": diagram_id}})


@report_bp.put("/<report_id>/diagrams/<diagram_id>")
def update_diagram(report_id: str, diagram_id: str):
    """Save edits to a diagram (Draw.io XML + rendered svg/png, or an edited Mermaid source)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    data = json_object_body()
    patch_error = diagram_patch_error(data)
    if patch_error:
        return jsonify({"success": False, "error": patch_error}), 400

    with ReportManager.report_lock(report_id):
        diagrams = ReportManager.get_diagrams(report_id)
        target = next((d for d in diagrams if d.get("diagram_id") == diagram_id), None)
        if target is None:
            return jsonify({"success": False, "error": "Diagram not found"}), 404

        for key in ("mermaid", "drawio_xml", "svg", "png", "title", "linked_req_ids"):
            if key in data:
                target[key] = data[key]
        target["updated_at"] = utc_now_iso()
        ReportManager.save_diagrams(report_id, diagrams)
    return jsonify({"success": True, "data": target})


def _verify_task(report_id: str, task_id: str) -> None:
    """Background SRS verification; surfaces failures to the task."""
    try:
        task_manager.update(task_id, status=TaskStatus.PROCESSING, message="Verifying SRS...", progress=20)
        result = run_verification(report_id)
        task_manager.complete(task_id, result={"report_id": report_id, "version": result["version"]},
                              message="Verification complete.")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Verification task failed for %s", report_id)
        task_manager.fail(task_id, error=str(exc), message=f"Verification failed: {exc}")


@report_bp.post("/<report_id>/verify")
def verify_report(report_id: str):
    """Start async verification of the report's current version (quality checklist + metrics)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    if state.status == ReportStatus.GENERATING:
        return jsonify({"success": False, "error": "The SRS is still being compiled"}), 409

    task = task_manager.create("report_verify")
    threading.Thread(target=_verify_task, args=(report_id, task.task_id), daemon=True).start()
    return jsonify({"success": True, "data": {"task_id": task.task_id, "version": state.version}}), 202


@report_bp.post("/<report_id>/verify/status")
def verify_status(report_id: str):
    """Poll a verification task."""
    data = json_object_body()
    task = task_manager.get(str(data.get("task_id") or ""))
    if task is None:
        return jsonify({"success": False, "error": "Task not found"}), 404
    return jsonify({"success": True, "data": task.to_dict()})


@report_bp.get("/<report_id>/verify")
def get_verification(report_id: str):
    """The latest verification result for the current version (never runs the LLM); null if none yet."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    if ReportManager.get_state(report_id) is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, "data": load_verification(report_id)})


def _review_error(exc: Exception) -> Any:
    """Map a review exception to its HTTP response."""
    if isinstance(exc, ReviewConflict):
        return jsonify({"success": False, "error": str(exc), "data": {"current_version": exc.current_version}}), 409
    return jsonify({"success": False, "error": str(exc)}), 409


@report_bp.get("/<report_id>/reviews")
def report_reviews(report_id: str):
    """Per-requirement review status + comments and the report's overall review status."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    if ReportManager.get_state(report_id) is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, "data": get_review_state(report_id)})


@report_bp.put("/<report_id>/requirements/<req_id>/review")
def review_requirement(report_id: str, req_id: str):
    """Set one requirement's review status (pending/approved/rejected/needs_change) and optional comment."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    data = json_object_body()
    base_version = data.get("base_version")
    if not isinstance(base_version, int) or isinstance(base_version, bool):
        return jsonify({"success": False, "error": "base_version must be an integer"}), 400
    try:
        result = set_requirement_review(
            report_id, req_id, str(data.get("status") or ""), base_version,
            comment=data.get("comment"), author=data.get("author"),
        )
    except ReviewConflict as exc:
        return _review_error(exc)
    except ReviewError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "data": result})


@report_bp.post("/<report_id>/submit-review")
def submit_review(report_id: str):
    """Move the report from draft into review."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    if ReportManager.get_state(report_id) is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, "data": submit_for_review(report_id)})


@report_bp.post("/<report_id>/approve")
def approve_report(report_id: str):
    """Sign the SRS off (requires every requirement approved and a clean verification of this version)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    data = json_object_body()
    base_version = data.get("base_version")
    if not isinstance(base_version, int) or isinstance(base_version, bool):
        return jsonify({"success": False, "error": "base_version must be an integer"}), 400
    try:
        result = approve(report_id, base_version, approver=data.get("approver"))
    except ReviewConflict as exc:
        return _review_error(exc)
    except ReviewError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    return jsonify({"success": True, "data": result})


def _test_cases_task(report_id: str, task_id: str) -> None:
    """Background acceptance test-case generation."""
    try:
        task_manager.update(task_id, status=TaskStatus.PROCESSING, message="Generating test cases...", progress=30)
        result = generate_test_cases(report_id)
        task_manager.complete(task_id, result={"report_id": report_id, "total": result["total"]},
                              message="Test cases generated.")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Test-case task failed for %s", report_id)
        task_manager.fail(task_id, error=str(exc), message=f"Test-case generation failed: {exc}")


@report_bp.post("/<report_id>/test-cases/generate")
def generate_test_cases_route(report_id: str):
    """Start async acceptance test-case generation for the current version."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    if state.status == ReportStatus.GENERATING:
        return jsonify({"success": False, "error": "The SRS is still being compiled"}), 409
    task = task_manager.create("report_test_cases")
    threading.Thread(target=_test_cases_task, args=(report_id, task.task_id), daemon=True).start()
    return jsonify({"success": True, "data": {"task_id": task.task_id, "version": state.version}}), 202


@report_bp.post("/<report_id>/test-cases/generate/status")
def test_cases_status(report_id: str):
    """Poll a test-case generation task."""
    data = json_object_body()
    task = task_manager.get(str(data.get("task_id") or ""))
    if task is None:
        return jsonify({"success": False, "error": "Task not found"}), 404
    return jsonify({"success": True, "data": task.to_dict()})


@report_bp.get("/<report_id>/test-cases")
def get_test_cases(report_id: str):
    """The stored acceptance test suite for the current version (null if not generated yet)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    if ReportManager.get_state(report_id) is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, "data": load_test_cases(report_id)})


@report_bp.put("/<report_id>/test-cases/<case_id>")
def update_test_case_route(report_id: str, case_id: str):
    """Edit one generated test case (base_version guards against overwriting a newer version)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    data = json_object_body()
    base_version = data.get("base_version")
    if not isinstance(base_version, int) or isinstance(base_version, bool):
        return jsonify({"success": False, "error": "base_version must be an integer"}), 400
    try:
        result = update_test_case(report_id, case_id, data, base_version)
    except TestCaseConflict as exc:
        return jsonify({"success": False, "error": str(exc), "data": {"current_version": exc.current_version}}), 409
    except TestCaseError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    return jsonify({"success": True, "data": result})


@report_bp.get("/<report_id>/export")
def export_report_route(report_id: str):
    """Download the SRS as md | pdf | docx | drawio | zip (optionally a specific version)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    settle_interrupted(report_id)
    fmt = (request.args.get("format") or "md").lower()
    version = request.args.get("version", type=int)
    diagram_id = request.args.get("diagram_id")
    try:
        result = export_report(report_id, fmt, version=version, diagram_id=diagram_id)
    except ExportUnavailable as exc:
        return jsonify({"success": False, "error": str(exc)}), 501
    except ExportNotReady as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except ExportFormatError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except ExportError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    return Response(
        result.data,
        mimetype=result.mimetype,
        headers={"Content-Disposition": f'attachment; filename="{result.filename}"'},
    )


def _document_payload(state, content: Dict[str, Any], version: int) -> Dict[str, Any]:
    """A report document as the report UI reads it (current or a saved version)."""
    markdown = content.get("markdown_content") or ""
    synced = current_requirements(content, content.get("domain") or "")
    return {
        **content,
        "requirements": synced,  # the records of the text as it reads, so every id links to its graph nodes
        "traceability_drift": traceability_drift(markdown, synced) if content.get("source") == "edited" else None,
        "report_id": state.report_id,
        "status": state.status.value,
        "standard": state.standard,
        "version": version,
        "error": state.error,
    }


@report_bp.get("/<report_id>")
def get_report(report_id: str):
    """Full report document: markdown, sections, requirements, rtm and open items."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    settle_interrupted(report_id)
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    content = ReportManager.get_content(report_id) or {}
    return jsonify({"success": True, "data": _document_payload(state, content, state.version)})


@report_bp.put("/<report_id>")
def save_report(report_id: str):
    """Save the editor's markdown as a new version; base_version must be the version that was edited."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    data = json_object_body()
    settle_interrupted(report_id)
    base_version = data.get("base_version")
    if not isinstance(base_version, int) or isinstance(base_version, bool):
        return jsonify({"success": False, "error": "base_version must be an integer"}), 400
    try:
        content = save_edited_version(report_id, data.get("markdown_content"), base_version)
    except ReportNotFound as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except VersionConflict as exc:
        return jsonify({"success": False, "error": str(exc), "data": {"current_version": exc.current_version}}), 409
    except ReportNotEditable as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if content["version"] != base_version:  # a new version was saved: feed its changes to the graph
        threading.Thread(target=sync_in_background, args=(report_id, content["version"]), daemon=True).start()
    state = ReportManager.get_state(report_id)
    return jsonify({"success": True, "data": _document_payload(state, content, content["version"])})


@report_bp.get("/<report_id>/versions")
def report_versions(report_id: str):
    """Every saved version of the SRS (metadata only), newest first."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    try:
        return jsonify({"success": True, "data": list_versions(report_id)})
    except ReportNotFound as exc:
        return jsonify({"success": False, "error": str(exc)}), 404


@report_bp.get("/<report_id>/versions/<int:version>")
def report_version(report_id: str, version: int):
    """The SRS document as it was at one saved version."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    try:
        content = get_version(report_id, version)
    except ReportNotFound as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    if content is None:
        return jsonify({"success": False, "error": f"Version {version} not found"}), 404
    state = ReportManager.get_state(report_id)
    return jsonify({"success": True, "data": _document_payload(state, content, version)})
