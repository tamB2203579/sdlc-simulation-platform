"""Project API routes: list, fetch, delete, and the pipeline run mode."""

from flask import Blueprint, jsonify

from app.models.project_model import ProjectManager
from app.services.project_deletion import ProjectBusyError, delete_project_data
from app.services.run_mode import RunModeError, get_run_state, record_continue, set_run_mode
from app.utils.request_body import json_object_body

project_bp = Blueprint("project", __name__, url_prefix="/api/graph/project")


@project_bp.get("/list")
def list_projects():
    """List all persisted projects, newest first."""
    projects = ProjectManager.list_projects()
    return jsonify({
        "success": True,
        "data": [p.to_dict() for p in projects],
    })


@project_bp.get("/<project_id>")
def get_project(project_id: str):
    """Return a single project's metadata, or 404 if it does not exist."""
    project = ProjectManager.get_project(project_id)
    if project is None:
        return jsonify({"success": False, "error": "Project not found"}), 404
    return jsonify({"success": True, "data": project.to_dict()})


@project_bp.get("/<project_id>/run-mode")
def get_run_mode(project_id: str):
    """The project's pipeline run mode, per-step approval requirements and continue log."""
    try:
        return jsonify({"success": True, "data": get_run_state(project_id)})
    except RunModeError as error:
        return jsonify({"success": False, "error": str(error)}), 404


@project_bp.put("/<project_id>/run-mode")
def update_run_mode(project_id: str):
    """Change the project's run mode (auto | step | hybrid)."""
    data = json_object_body()
    try:
        return jsonify({"success": True, "data": set_run_mode(project_id, data.get("run_mode"))})
    except RunModeError as error:
        status = 404 if "not found" in str(error).lower() else 400
        return jsonify({"success": False, "error": str(error)}), status


@project_bp.post("/<project_id>/run-mode/continue")
def continue_step(project_id: str):
    """Audit a manual continue past one pipeline step, with an optional note of what was changed."""
    data = json_object_body()
    try:
        result = record_continue(project_id, str(data.get("step") or ""), data.get("note"))
    except RunModeError as error:
        status = 404 if "not found" in str(error).lower() else 400
        return jsonify({"success": False, "error": str(error)}), status
    return jsonify({"success": True, "data": result})


@project_bp.delete("/<project_id>")
def delete_project(project_id: str):
    """Delete a project with its simulations, reports and Zep graphs; graphs that could not be deleted are listed as kept."""
    try:
        deleted = delete_project_data(project_id)
    except ProjectBusyError as error:
        return jsonify({"success": False, "error": str(error)}), 409
    if deleted is None:
        return jsonify({"success": False, "error": "Project not found"}), 404
    return jsonify({"success": True, "data": deleted})
