"""Tests for deleting a project together with its simulations and reports."""

import os

import pytest

from app.models.project_model import ProjectManager, ProjectStatus
from app.models.report_model import ReportManager
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.models.task_model import task_manager
from app.services import project_deletion
from app.services.project_deletion import (
    ENV_CLOSE_TIMEOUT_SECONDS,
    ProjectBusyError,
    delete_project_data,
)
from app.services.simulation_runner import SimulationRunner


@pytest.fixture(autouse=True)
def storage(tmp_path, monkeypatch):
    """Keep every store in the test's own folder; a finished meeting leaves nothing open."""
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))
    monkeypatch.setattr(ReportManager, "REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(SimulationRunner, "env_status", lambda sim_id: {"env_alive": False})


@pytest.fixture(autouse=True)
def zep_deleted(monkeypatch):
    """Record Zep graph deletions instead of calling Zep; a graph named "*_fails" fails to delete."""
    deleted = []
    monkeypatch.setattr(project_deletion, "_delete_zep_graph",
                        lambda gid: not gid.endswith("_fails") and (deleted.append(gid) or True))
    return deleted


def _project(**fields):
    project = ProjectManager.create_project("Demo")
    for key, value in fields.items():
        setattr(project, key, value)
    ProjectManager.save_project(project)
    return project


def _simulation(project_id, graph_id=None, status=None, **fields):
    state = SimulationManager.create_simulation(project_id=project_id, graph_id=graph_id)
    if status is not None:
        state.status = status
    for key, value in fields.items():
        setattr(state, key, value)
    SimulationManager.save_simulation(state)
    return state


def test_an_invalid_or_unknown_project_deletes_nothing():
    assert delete_project_data("not-a-project") is None
    assert delete_project_data("proj_000000000000") is None


def test_a_project_without_simulations_is_deleted_alone():
    project = _project(graph_id="graph_1")

    result = delete_project_data(project.project_id)

    assert result == {
        "project_id": project.project_id,
        "simulations_removed": 0,
        "reports_removed": 0,
        "zep_graphs_deleted": ["graph_1"],
        "zep_graphs_kept": [],
    }
    assert ProjectManager.get_project(project.project_id) is None


def test_deleting_removes_simulations_reports_and_the_zep_graphs(zep_deleted):
    project = _project(graph_id="graph_project")
    sim = _simulation(project.project_id, graph_id="graph_sim")
    ReportManager.create_report(sim.simulation_id, project.project_id, graph_id="graph_sim")
    sim_dir = SimulationManager.sim_dir(sim.simulation_id)
    reports_dir = ReportManager.sim_reports_dir(sim.simulation_id)

    result = delete_project_data(project.project_id)

    assert result["simulations_removed"] == 1
    assert result["reports_removed"] == 1
    assert result["zep_graphs_deleted"] == ["graph_project", "graph_sim"] == sorted(zep_deleted)
    assert not os.path.exists(sim_dir) and not os.path.exists(reports_dir)
    assert ProjectManager.get_project(project.project_id) is None


def test_a_project_whose_graph_is_building_is_busy():
    project = _project(
        status=ProjectStatus.GRAPH_BUILDING,
        graph_build_task_id=task_manager.create("graph_build").task_id,
    )

    with pytest.raises(ProjectBusyError, match="knowledge graph of this project is still being built"):
        delete_project_data(project.project_id)

    assert ProjectManager.get_project(project.project_id) is not None


def test_a_finished_graph_build_no_longer_blocks_deletion():
    task = task_manager.create("graph_build")
    task_manager.complete(task.task_id, {})
    project = _project(status=ProjectStatus.GRAPH_BUILDING, graph_build_task_id=task.task_id)

    assert delete_project_data(project.project_id)["simulations_removed"] == 0
    assert ProjectManager.get_project(project.project_id) is None


def test_a_running_meeting_blocks_deletion():
    project = _project()
    _simulation(project.project_id, status=SimulationStatus.RUNNING)

    with pytest.raises(ProjectBusyError, match="still running"):
        delete_project_data(project.project_id)

    assert ProjectManager.get_project(project.project_id) is not None


def test_a_simulation_still_being_prepared_blocks_deletion():
    project = _project()
    _simulation(
        project.project_id,
        status=SimulationStatus.PREPARING,
        prepare_task_id=task_manager.create("prepare").task_id,
    )

    with pytest.raises(ProjectBusyError, match="still being prepared"):
        delete_project_data(project.project_id)


def test_a_report_still_being_compiled_blocks_deletion():
    project = _project()
    sim = _simulation(project.project_id)
    ReportManager.create_report(
        sim.simulation_id, project.project_id, generate_task_id=task_manager.create("report_generate").task_id
    )

    with pytest.raises(ProjectBusyError, match="still being compiled"):
        delete_project_data(project.project_id)


def test_an_abandoned_preparation_no_longer_blocks_deletion():
    project = _project()
    task = task_manager.create("prepare")
    task_manager.fail(task.task_id, "LLM down")
    _simulation(project.project_id, status=SimulationStatus.PREPARING, prepare_task_id=task.task_id)

    assert delete_project_data(project.project_id)["simulations_removed"] == 1


def test_an_open_meeting_environment_is_closed_before_deleting(monkeypatch):
    project = _project()
    sim = _simulation(project.project_id)
    closed = []
    monkeypatch.setattr(SimulationRunner, "env_status", lambda sim_id: {"env_alive": True})
    monkeypatch.setattr(
        SimulationRunner,
        "close_env",
        lambda sim_id, timeout: closed.append((sim_id, timeout)) or {"closed": True},
    )

    delete_project_data(project.project_id)

    assert closed == [(sim.simulation_id, ENV_CLOSE_TIMEOUT_SECONDS)]


def test_an_environment_that_cannot_be_closed_blocks_deletion(monkeypatch):
    project = _project()
    _simulation(project.project_id)
    monkeypatch.setattr(SimulationRunner, "env_status", lambda sim_id: {"env_alive": True})
    monkeypatch.setattr(
        SimulationRunner, "close_env", lambda sim_id, timeout: {"closed": False, "message": "no answer"}
    )

    with pytest.raises(ProjectBusyError, match="could not be closed"):
        delete_project_data(project.project_id)

    assert ProjectManager.get_project(project.project_id) is not None


def test_leftover_simulation_files_abort_the_deletion_so_it_can_be_retried(monkeypatch):
    project = _project()
    sim = _simulation(project.project_id)
    monkeypatch.setattr(SimulationManager, "delete_simulation", lambda sim_id: False)

    with pytest.raises(OSError, match=f"Could not remove every file of simulation {sim.simulation_id}"):
        delete_project_data(project.project_id)

    assert ProjectManager.get_project(project.project_id) is not None


def test_a_zep_graph_another_project_uses_or_zep_fails_to_delete_is_kept(zep_deleted):
    project = _project(graph_id="graph_shared")
    _simulation(project.project_id, graph_id="graph_fails")
    _project(graph_id="graph_shared")

    result = delete_project_data(project.project_id)

    assert result["zep_graphs_deleted"] == [] and zep_deleted == []
    assert result["zep_graphs_kept"] == ["graph_fails", "graph_shared"]
    assert ProjectManager.get_project(project.project_id) is None
