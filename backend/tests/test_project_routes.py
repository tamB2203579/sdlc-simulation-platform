"""Integration tests for the project + graph API routes."""

import io

import pytest

from app import create_app
from app.config import Config
from app.core import database


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Flask test client backed by an isolated temp DB and uploads dir."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr(database, "_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(database, "DATABASE_PATH", str(db_path))
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))

    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_create_project_with_text_only(client):
    resp = client.post("/api/projects", data={"description": "Build an app"})
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["project_id"]
    assert body["name"] == "Build an app"
    assert body["status"] == "created"
    assert body["file_names"] == []


def test_create_project_with_file(client):
    data = {
        "description": "Brief",
        "files": (io.BytesIO(b"hello"), "notes.md"),
    }
    resp = client.post(
        "/api/projects", data=data, content_type="multipart/form-data"
    )
    assert resp.status_code == 201
    assert resp.get_json()["file_names"] == ["notes.md"]


def test_create_project_rejects_empty(client):
    resp = client.post("/api/projects")
    assert resp.status_code == 400


def test_create_project_rejects_bad_extension(client):
    data = {"files": (io.BytesIO(b"x"), "malware.exe")}
    resp = client.post(
        "/api/projects", data=data, content_type="multipart/form-data"
    )
    assert resp.status_code == 400


def test_get_project_and_graph(client):
    created = client.post(
        "/api/projects", data={"description": "Demo"}
    ).get_json()
    pid = created["project_id"]

    got = client.get(f"/api/projects/{pid}")
    assert got.status_code == 200
    assert got.get_json()["project_id"] == pid

    graph = client.get(f"/api/projects/{pid}/graph")
    assert graph.status_code == 200
    assert graph.get_json() == {"nodes": [], "edges": []}


def test_get_missing_project_returns_404(client):
    assert client.get("/api/projects/nope").status_code == 404
    assert client.get("/api/projects/nope/graph").status_code == 404
