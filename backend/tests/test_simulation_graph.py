"""Tests for simulations sharing the project's knowledge graph, briefs, and continuations."""

from types import SimpleNamespace

import pytest

from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.simulation_continuation import (
    ContinuationError,
    continue_simulation,
    ingest_added_documents,
    new_simulation,
    simulation_brief,
    simulation_documents,
    simulation_graph_id,
)


@pytest.fixture(autouse=True)
def data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))


def _project_with_graph(graph_id="project_graph"):
    project = ProjectManager.create_project(name="Tennis")
    project.graph_id = graph_id
    project.ontology = {"entity_types": [], "edge_types": []}
    project.simulation_requirement = "Court booking"
    ProjectManager.save_project(project)
    return project


def test_new_simulation_shares_the_project_graph_and_can_override_brief():
    project = _project_with_graph()
    default_sim = new_simulation(project.project_id)
    custom_sim = new_simulation(project.project_id, "  Coaching sessions  ")

    assert default_sim.graph_id == "project_graph"
    assert custom_sim.graph_id == "project_graph"
    assert simulation_graph_id(default_sim) == "project_graph"
    assert simulation_brief(default_sim) == "Court booking"
    assert simulation_brief(custom_sim) == "Coaching sessions"


def test_continuing_keeps_the_personas_shares_the_graph_and_stores_added_documents(tmp_path):
    project = _project_with_graph()
    parent = new_simulation(project.project_id)
    parent.status = SimulationStatus.COMPLETED
    SimulationManager.save_simulation(parent)
    SimulationManager.save_profiles(parent.simulation_id, [{"agent_id": 0, "role": "Customer", "name": "Lan"}])
    ProjectManager.save_extracted_text(project.project_id, "Project text")

    upload = tmp_path / "0.txt"
    upload.write_text("Coaching rules", encoding="utf-8")

    child = continue_simulation(
        parent.simulation_id,
        " ",
        [{"filename": "coaching.txt", "path": str(upload), "size": 14, "text": "Coaching rules"}],
    )

    assert child.parent_simulation_id == parent.simulation_id
    assert child.graph_id == "project_graph"
    assert child.simulation_requirement is None
    assert simulation_brief(child) == "Court booking"
    assert child.profiles_generated
    assert SimulationManager.get_profiles(child.simulation_id)[0]["name"] == "Lan"
    assert child.files == [{"filename": "coaching.txt", "size": 14}] and not upload.exists()
    assert "Project text" in simulation_documents(child) and "Coaching rules" in simulation_documents(child)


def test_only_a_finished_simulation_can_be_continued():
    project = _project_with_graph()
    running = new_simulation(project.project_id)
    running.status = SimulationStatus.RUNNING
    SimulationManager.save_simulation(running)

    with pytest.raises(ContinuationError):
        continue_simulation(running.simulation_id)


def test_added_documents_are_ingested_into_the_shared_project_graph_once():
    project = _project_with_graph()
    state = new_simulation(project.project_id)
    SimulationManager.save_extracted_text(state.simulation_id, "Coaching rules")
    appended = []
    builder = SimpleNamespace(
        append_text=lambda graph_id, text, **kw: appended.append((graph_id, text))
        or SimpleNamespace(graph_id=graph_id, graph_data={"node_count": 3, "edge_count": 2})
    )

    assert ingest_added_documents(state.simulation_id, builder) == "project_graph"
    assert ingest_added_documents(state.simulation_id, builder) == "project_graph"
    assert appended == [("project_graph", "Coaching rules")]
    assert SimulationManager.get_simulation(state.simulation_id).documents_ingested is True
    updated_project = ProjectManager.get_project(project.project_id)
    assert (updated_project.graph_node_count, updated_project.graph_edge_count) == (3, 2)
