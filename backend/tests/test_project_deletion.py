"""Tests for deleting a project together with its local simulations and reports."""

import os

import pytest

from app.models.project_model import ProjectManager, ProjectStatus
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.models.task_model import task_manager
from app.services.meeting.run_state import RunState, RunStatus, RunStore
from app.services.project_deletion import ProjectBusyError, delete_project_data


@pytest.fixture(autouse=True)
def data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))
    monkeypatch.setattr(ReportManager, "REPORTS_DIR", str(tmp_path / "reports"))


def _project_with_report(status=SimulationStatus.COMPLETED):
    project = ProjectManager.create_project("Demo")
    project.graph_id = "agora_graph"
    ProjectManager.save_project(project)
    sim = SimulationManager.create_simulation(project.project_id, "agora_graph")
    sim.status = status
    SimulationManager.save_simulation(sim)
    report = ReportManager.create_report(sim.simulation_id, project.project_id, "agora_graph", "nasa")
    report.status = ReportStatus.COMPLETED
    ReportManager.save_state(report)
    return project, sim, report


def test_delete_removes_local_data_and_reports_the_kept_graph():
    project, sim, report = _project_with_report()
    other_project, other_sim, other_report = _project_with_report()

    result = delete_project_data(project.project_id)

    assert result == {
        "project_id": project.project_id,
        "simulations_removed": 1,
        "reports_removed": 1,
        "zep_graphs_kept": ["agora_graph"],
    }
    assert ProjectManager.get_project(project.project_id) is None
    assert SimulationManager.get_simulation(sim.simulation_id) is None
    assert ReportManager.get_state(report.report_id) is None
    assert not os.path.exists(ReportManager.sim_reports_dir(sim.simulation_id))

    assert ProjectManager.get_project(other_project.project_id) is not None
    assert SimulationManager.get_simulation(other_sim.simulation_id) is not None
    assert ReportManager.get_state(other_report.report_id) is not None


def test_unknown_or_invalid_project_returns_none():
    assert delete_project_data("proj_000000000000") is None
    assert delete_project_data("..") is None


def test_running_meeting_blocks_deletion_and_keeps_everything():
    project, sim, report = _project_with_report(SimulationStatus.RUNNING)
    RunStore(SimulationManager.sim_dir(sim.simulation_id)).save_state(
        RunState(sim.simulation_id, status=RunStatus.RUNNING, pid=os.getpid())
    )

    with pytest.raises(ProjectBusyError, match="still running"):
        delete_project_data(project.project_id)

    assert ProjectManager.get_project(project.project_id) is not None
    assert ReportManager.get_state(report.report_id) is not None


def test_active_graph_build_blocks_deletion():
    project = ProjectManager.create_project("Demo")
    task = task_manager.create("graph_build")
    project.status = ProjectStatus.GRAPH_BUILDING
    project.graph_build_task_id = task.task_id
    ProjectManager.save_project(project)

    with pytest.raises(ProjectBusyError, match="being built"):
        delete_project_data(project.project_id)
    task_manager.complete(task.task_id, {})


def test_compiling_report_blocks_deletion():
    project, _, report = _project_with_report()
    task = task_manager.create("report_generate")
    report.status = ReportStatus.GENERATING
    report.generate_task_id = task.task_id
    ReportManager.save_state(report)

    with pytest.raises(ProjectBusyError, match="being compiled"):
        delete_project_data(project.project_id)
    task_manager.complete(task.task_id, {})
