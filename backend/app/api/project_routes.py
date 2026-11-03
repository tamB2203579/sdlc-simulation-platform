"""Project API routes: list, fetch, and delete persisted projects."""

from flask import Blueprint, jsonify

from app.models.project_model import ProjectManager
from app.services.project_deletion import ProjectBusyError, delete_project_data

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


@project_bp.delete("/<project_id>")
def delete_project(project_id: str):
    """Delete a project with its simulations and reports; its Zep graph stays and is listed in the response."""
    try:
        deleted = delete_project_data(project_id)
    except ProjectBusyError as error:
        return jsonify({"success": False, "error": str(error)}), 409
    if deleted is None:
        return jsonify({"success": False, "error": "Project not found"}), 404
    return jsonify({"success": True, "data": deleted})
