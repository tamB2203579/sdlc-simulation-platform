"""Tests for PUT /api/simulation/<sim_id>/config (editing a prepared config)."""

import pytest

from app import create_app
from app.config import Config
from app.models.simulation_model import SimulationManager, SimulationStatus


def _base_config(sim_id: str, project_id: str, max_rounds: int = 10) -> dict:
    return {
        "simulation_id": sim_id,
        "project_id": project_id,
        "graph_id": None,
        "simulation_requirement": "req",
        "round_config": {"max_rounds": max_rounds, "complexity": "medium", "reasoning": ""},
        "event_config": {"initial_posts": [], "hot_topics": [], "narrative_direction": ""},
        "agents": [],
    }


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(
        SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations")
    )
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def _ready_sim_with_config(max_rounds: int = 10) -> str:
    state = SimulationManager.create_simulation(project_id="proj_demo")
    sim_id = state.simulation_id
    SimulationManager.save_config(sim_id, _base_config(sim_id, "proj_demo", max_rounds))
    state.status = SimulationStatus.READY
    state.config_generated = True
    SimulationManager.save_simulation(state)
    return sim_id


def test_put_requires_ready_status(client):
    # Freshly created (status=created) → editing rejected.
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id
    SimulationManager.save_config(sim_id, _base_config(sim_id, "proj_demo"))
    resp = client.put(f"/api/simulation/{sim_id}/config", json={"round_config": {"max_rounds": 8}})
    assert resp.status_code == 409


def test_put_updates_fields(client):
    sim_id = _ready_sim_with_config(max_rounds=10)
    resp = client.put(
        f"/api/simulation/{sim_id}/config",
        json={
            "round_config": {"max_rounds": 12},
            "event_config": {"narrative_direction": "focus on checkout"},
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["round_config"]["max_rounds"] == 12
    assert data["event_config"]["narrative_direction"] == "focus on checkout"
    # Persisted.
    assert SimulationManager.get_config(sim_id)["round_config"]["max_rounds"] == 12


def test_put_rejects_out_of_range_rounds(client):
    sim_id = _ready_sim_with_config()
    too_big = Config.SIMULATION_MAX_ROUNDS + 5
    resp = client.put(
        f"/api/simulation/{sim_id}/config", json={"round_config": {"max_rounds": too_big}}
    )
    assert resp.status_code == 400


def test_put_missing_simulation(client):
    assert client.put(
        "/api/simulation/sim_000000000000/config", json={}
    ).status_code == 404
