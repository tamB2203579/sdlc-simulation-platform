"""Tests for the prepare flow + profiles endpoints (S2-03).

The persona and config generators are mocked (no LLM), so this exercises the
async orchestration, state transitions, and the profiles endpoints only.
"""

import time

import pytest

from app import create_app
from app.config import Config
from app.models.simulation_model import SimulationManager, SimulationStatus


def _fake_profiles(sim_id, progress_callback=None, llm_client=None):
    profiles = [
        {"agent_id": 0, "role": "Customer", "name": "Alice"},
        {"agent_id": 1, "role": "BA", "name": "Bob"},
        {"agent_id": 2, "role": "Domain Expert", "name": "Carol"},
    ]
    SimulationManager.save_profiles(sim_id, profiles)
    state = SimulationManager.get_simulation(sim_id)
    state.profiles_generated = True
    state.generation_stage = "generating_config"
    SimulationManager.save_simulation(state)
    return profiles


def _fake_config(sim_id, progress_callback=None, llm_client=None):
    config = {
        "simulation_id": sim_id,
        "project_id": "proj_demo",
        "round_config": {"max_rounds": 10},
        "event_config": {"initial_posts": []},
    }
    SimulationManager.save_config(sim_id, config)
    state = SimulationManager.get_simulation(sim_id)
    state.config_generated = True
    state.status = SimulationStatus.READY
    state.generation_stage = "completed"
    SimulationManager.save_simulation(state)
    return config


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(
        SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations")
    )
    monkeypatch.setattr(
        "app.api.simulation_routes.generate_and_save_profiles", _fake_profiles
    )
    monkeypatch.setattr(
        "app.api.simulation_routes.generate_and_save_config", _fake_config
    )
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def _wait_ready(client, sim_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/simulation/{sim_id}").get_json()["data"]
        if body["status"] in ("ready", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError("simulation did not reach a terminal prepare state in time")


def test_prepare_invalid_id(client):
    assert client.post("/api/simulation/prepare", json={"simulation_id": "x"}).status_code == 400


def test_prepare_missing_sim(client):
    resp = client.post("/api/simulation/prepare", json={"simulation_id": "sim_000000000000"})
    assert resp.status_code == 404


def test_prepare_generates_profiles_and_config(client):
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id

    resp = client.post("/api/simulation/prepare", json={"simulation_id": sim_id})
    assert resp.status_code == 202
    assert resp.get_json()["data"]["task_id"]

    body = _wait_ready(client, sim_id)
    assert body["status"] == "ready"
    assert body["has_profiles"] is True
    assert body["has_config"] is True

    # Profiles endpoints.
    profs = client.get(f"/api/simulation/{sim_id}/profiles")
    assert profs.status_code == 200
    assert len(profs.get_json()["data"]) == 3

    rt = client.get(f"/api/simulation/{sim_id}/profiles/realtime").get_json()["data"]
    assert rt["count"] == 3
    assert rt["profiles_generated"] is True


def test_prepare_is_idempotent_when_ready(client):
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id
    client.post("/api/simulation/prepare", json={"simulation_id": sim_id})
    _wait_ready(client, sim_id)

    again = client.post("/api/simulation/prepare", json={"simulation_id": sim_id})
    assert again.status_code == 200
    assert again.get_json()["data"]["already_prepared"] is True


def test_profiles_404_before_generation(client):
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id
    assert client.get(f"/api/simulation/{sim_id}/profiles").status_code == 404
