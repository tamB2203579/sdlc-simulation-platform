"""Report API routes: SRS compilation, realtime streaming, retrieval (Module 5.0, Step 4)."""

from __future__ import annotations

import threading
from typing import Any, Dict

from flask import Blueprint, Response, jsonify, request

from app.models.report_model import ReportManager, ReportStatus, VALID_STANDARDS, DEFAULT_STANDARD
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.models.task_model import task_manager, TaskStatus
from app.services.report.diagrams import DIAGRAM_TYPES, generate_and_save_diagram
from app.services.report.export import ExportError, ExportUnavailable, export_report
from app.services.report.generator import generate_and_save_report
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

report_bp = Blueprint("report", __name__, url_prefix="/api/report")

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
    """Start async SRS compilation for a finished simulation; returns report_id + task_id immediately."""
    data = request.get_json(silent=True) or {}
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

    graph_id = data.get("graph_id") or sim.graph_id
    state = ReportManager.create_report(sim_id, sim.project_id, graph_id, standard)

    task = task_manager.create("report_generate")
    state.generate_task_id = task.task_id
    ReportManager.save_state(state)

    threading.Thread(target=_generate_task, args=(state.report_id, task.task_id), daemon=True).start()
    return jsonify({"success": True, "data": {
        "report_id": state.report_id,
        "task_id": task.task_id,
        "status": state.status.value,
    }}), 202


def _realtime_payload(state) -> Dict[str, Any]:
    """State + whatever document exists so far, for the Step 4 streaming view."""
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
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    return jsonify({"success": True, "data": _realtime_payload(state)})


@report_bp.get("/by-simulation/<sim_id>")
def report_by_simulation(sim_id: str):
    """Latest report for a simulation (Step 4 checks this before generating)."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    state = ReportManager.by_simulation(sim_id)
    if state is None:
        return jsonify({"success": False, "error": "No report for this simulation"}), 404
    return jsonify({"success": True, "data": {
        "report_id": state.report_id,
        "simulation_id": state.simulation_id,
        "status": state.status.value,
        "standard": state.standard,
        "version": state.version,
    }})


# --- S3-02: design diagrams (Mermaid) ---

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
    """Start async generation (or redraw) of one diagram type for a compiled report."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404

    data = request.get_json(silent=True) or {}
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
    data = request.get_json(silent=True) or {}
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


@report_bp.put("/<report_id>/diagrams/<diagram_id>")
def update_diagram(report_id: str, diagram_id: str):
    """Save edits to a diagram (Draw.io XML + rendered svg/png, or an edited Mermaid source)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    data = request.get_json(silent=True) or {}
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


# --- S3-05: multi-format export ---

@report_bp.get("/<report_id>/export")
def export_report_route(report_id: str):
    """Download the SRS as md | pdf | docx | drawio | zip (optionally a specific version)."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    fmt = (request.args.get("format") or "md").lower()
    version = request.args.get("version", type=int)
    diagram_id = request.args.get("diagram_id")
    try:
        result = export_report(report_id, fmt, version=version, diagram_id=diagram_id)
    except ExportUnavailable as exc:
        return jsonify({"success": False, "error": str(exc)}), 501
    except ExportError as exc:
        msg = str(exc)
        status = 409 if "compil" in msg else 400 if "Unsupported" in msg else 404
        return jsonify({"success": False, "error": msg}), status
    return Response(
        result.data,
        mimetype=result.mimetype,
        headers={"Content-Disposition": f'attachment; filename="{result.filename}"'},
    )


@report_bp.get("/<report_id>")
def get_report(report_id: str):
    """Full report document: markdown, sections, requirements, rtm and open items."""
    if not ReportManager.is_valid_report_id(report_id):
        return jsonify({"success": False, "error": "Invalid report ID"}), 404
    state = ReportManager.get_state(report_id)
    if state is None:
        return jsonify({"success": False, "error": "Report not found"}), 404
    content = ReportManager.get_content(report_id) or {}
    return jsonify({"success": True, "data": {
        **content,
        "report_id": report_id,
        "status": state.status.value,
        "standard": state.standard,
        "version": state.version,
        "error": state.error,
    }})
