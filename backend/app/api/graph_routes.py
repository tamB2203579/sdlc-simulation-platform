"""Graph API routes: nodes/edges for a project's knowledge graph.

For now this returns an empty graph; it will be populated once the
ingestion → ontology → temporal-graph pipeline lands (Modules 1.0 / 4.0).
"""

from flask import Blueprint, abort, jsonify

from app.models.project_model import Project

graph_bp = Blueprint("graph", __name__, url_prefix="/api/projects")


@graph_bp.get("/<project_id>/graph")
def get_project_graph(project_id: str):
    """Return the knowledge-graph nodes and edges for a project."""
    if Project.get(project_id) is None:
        abort(404, "Project not found")
    return jsonify({"nodes": [], "edges": []})
