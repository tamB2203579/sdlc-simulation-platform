"""Project API routes: list, fetch and delete."""

from flask import Blueprint, jsonify

from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager
from app.services.project_deletion import ProjectBusyError, delete_project_data
from app.services.project_progress import resume_point

project_bp = Blueprint("project", __name__, url_prefix="/api/graph/project")


@project_bp.get("/list")
def list_projects():
    """List all persisted projects, newest first, each with the step where its workflow stopped."""
    projects = ProjectManager.list_projects()
    simulations = SimulationManager.list_simulations(limit=None)
    return jsonify({
        "success": True,
        "data": [{**p.to_dict(), "resume": resume_point(p, simulations)} for p in projects],
    })


@project_bp.get("/<project_id>")
def get_project(project_id: str):
    """Return a single project's metadata with the step where its workflow stopped, or 404 if it does not exist."""
    project = ProjectManager.get_project(project_id)
    if project is None:
        return jsonify({"success": False, "error": "Project not found"}), 404
    resume = resume_point(project, SimulationManager.list_simulations(limit=None))
    return jsonify({"success": True, "data": {**project.to_dict(), "resume": resume}})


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
