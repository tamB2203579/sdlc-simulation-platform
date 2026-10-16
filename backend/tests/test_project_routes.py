"""Integration tests for the file-based project + ontology API routes."""

import io
import os
import re

import pytest

from app import create_app
from app.config import Config
from app.models.project_model import ProjectManager, ProjectStatus


# A fixed ontology stands in for a real LLM response.
_FAKE_ONTOLOGY = {
    "entity_types": [{"name": "FunctionalRequirement"}],
    "edge_types": [{"name": "DEPENDS_ON"}],
    "analysis_summary": "A concise analysis of the requirements.",
}


class _FakeOntologyGenerator:
    """Stand-in for OntologyGenerator that never touches a real LLM."""

    def __init__(self, *args, **kwargs):
        pass

    def generate(self, *args, **kwargs):
        return dict(_FAKE_ONTOLOGY)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Flask test client backed by an isolated temp uploads dir."""
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    # Keep the manager's cached root in sync with the patched config.
    monkeypatch.setattr(
        ProjectManager,
        "PROJECTS_DIR",
        str(tmp_path / "uploads" / "projects"),
    )

    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


@pytest.fixture()
def mock_ontology(monkeypatch):
    """Replace the route's OntologyGenerator with a no-LLM fake."""
    monkeypatch.setattr(
        "app.api.graph_routes.OntologyGenerator", _FakeOntologyGenerator
    )


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_create_project_id_format(client):
    project = ProjectManager.create_project(name="Demo")
    assert re.match(r"^proj_[0-9a-f]{12}$", project.project_id)
    assert project.status == ProjectStatus.CREATED


def test_generate_ontology_persists_project(client, mock_ontology):
    data = {
        "simulation_requirement": "Simulate a review of the login flow.",
        "project_name": "Login Review",
        "files": (io.BytesIO(b"The system shall authenticate users."), "spec.txt"),
    }
    resp = client.post(
        "/api/graph/ontology/generate",
        data=data,
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["success"] is True
    pid = body["data"]["project_id"]
    assert re.match(r"^proj_[0-9a-f]{12}$", pid)
    assert body["data"]["ontology"]["entity_types"]
    assert body["data"]["analysis_summary"]

    # On-disk layout exists.
    project_dir = os.path.join(Config.UPLOAD_FOLDER, "projects", pid)
    assert os.path.exists(os.path.join(project_dir, "project.json"))
    assert os.path.exists(os.path.join(project_dir, "extracted_text.txt"))
    files_dir = os.path.join(project_dir, "files")
    stored = os.listdir(files_dir)
    assert len(stored) == 1
    assert re.match(r"^[0-9a-f]{8}\.txt$", stored[0])

    # Persisted status reflects completion.
    project = ProjectManager.get_project(pid)
    assert project.status == ProjectStatus.ONTOLOGY_GENERATED


def test_generate_requires_simulation_requirement(client, mock_ontology):
    data = {"files": (io.BytesIO(b"x"), "spec.txt")}
    resp = client.post(
        "/api/graph/ontology/generate",
        data=data,
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert resp.get_json()["success"] is False


def test_generate_requires_files(client, mock_ontology):
    resp = client.post(
        "/api/graph/ontology/generate",
        data={"simulation_requirement": "Do a thing."},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert resp.get_json()["success"] is False


def test_generate_rejects_unsupported_files_only(client, mock_ontology):
    # Only an unsupported file -> nothing processed -> 400, project cleaned up.
    data = {
        "simulation_requirement": "Analyze this.",
        "files": (io.BytesIO(b"bad"), "malware.exe"),
    }
    resp = client.post(
        "/api/graph/ontology/generate",
        data=data,
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert resp.get_json()["success"] is False


def test_get_project(client, mock_ontology):
    data = {
        "simulation_requirement": "Review the checkout.",
        "files": (io.BytesIO(b"Checkout requirements."), "spec.txt"),
    }
    created = client.post(
        "/api/graph/ontology/generate",
        data=data,
        content_type="multipart/form-data",
    ).get_json()
    pid = created["data"]["project_id"]

    got = client.get(f"/api/graph/project/{pid}")
    assert got.status_code == 200
    body = got.get_json()
    assert body["success"] is True
    assert body["data"]["project_id"] == pid


def test_list_projects(client, mock_ontology):
    ProjectManager.create_project(name="A")
    ProjectManager.create_project(name="B")
    resp = client.get("/api/graph/project/list")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["success"] is True
    assert len(body["data"]) == 2


def test_delete_project(client):
    project = ProjectManager.create_project(name="Doomed")
    pid = project.project_id
    project_dir = os.path.join(Config.UPLOAD_FOLDER, "projects", pid)
    assert os.path.exists(project_dir)

    resp = client.delete(f"/api/graph/project/{pid}")
    assert resp.status_code == 200
    assert resp.get_json()["success"] is True
    assert not os.path.exists(project_dir)


def test_get_missing_project_returns_404(client):
    assert client.get("/api/graph/project/nope").status_code == 404
    assert client.delete("/api/graph/project/nope").status_code == 404
