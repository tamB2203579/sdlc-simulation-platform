"""Integration tests for simulation session create/get/list routes (S2-01)."""

import re

import pytest

from app import create_app
from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Flask test client with isolated project + simulation storage."""
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(
        ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects")
    )
    monkeypatch.setattr(
        SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations")
    )
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def _make_project() -> str:
    return ProjectManager.create_project(name="Demo").project_id


def test_create_requires_project_id(client):
    assert client.post("/api/simulation/create", json={}).status_code == 400


def test_create_unknown_project_returns_404(client):
    resp = client.post("/api/simulation/create", json={"project_id": "proj_000000000000"})
    assert resp.status_code == 404


def test_create_and_get(client):
    pid = _make_project()
    resp = client.post("/api/simulation/create", json={"project_id": pid})
    assert resp.status_code == 201
    sim = resp.get_json()["data"]
    assert sim["project_id"] == pid
    assert re.match(r"^sim_[0-9a-f]{12}$", sim["simulation_id"])
    assert sim["status"] == "created"

    got = client.get(f"/api/simulation/{sim['simulation_id']}")
    assert got.status_code == 200
    body = got.get_json()["data"]
    assert body["simulation_id"] == sim["simulation_id"]
    assert body["has_config"] is False
    assert body["has_profiles"] is False


def test_create_defaults_graph_id_from_project(client):
    project = ProjectManager.create_project(name="WithGraph")
    project.graph_id = "graph_abc"
    ProjectManager.save_project(project)
    resp = client.post("/api/simulation/create", json={"project_id": project.project_id})
    assert resp.get_json()["data"]["graph_id"] == "graph_abc"


def test_get_invalid_and_missing(client):
    assert client.get("/api/simulation/not-a-valid-id").status_code == 404
    assert client.get("/api/simulation/sim_000000000000").status_code == 404


def test_list_simulations(client):
    pid = _make_project()
    client.post("/api/simulation/create", json={"project_id": pid})
    client.post("/api/simulation/create", json={"project_id": pid})
    resp = client.get("/api/simulation/list")
    assert resp.status_code == 200
    assert len(resp.get_json()["data"]) == 2
