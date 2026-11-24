"""Tests for the step and page where a project's workflow stopped."""

import pytest

from app.config import Config
from app.models.project_model import ProjectManager, ProjectStatus
from app.models.report_model import ReportManager
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.project_progress import resume_point
from app.services.report.review import _reviews_path
from app.utils.json_store import write_json_atomic


@pytest.fixture(autouse=True)
def data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))


def _project(status=ProjectStatus.GRAPH_COMPLETED):
    project = ProjectManager.create_project(name="Tennis")
    project.status = status
    ProjectManager.save_project(project)
    return project


def _simulation(project, status, config_generated=False):
    state = SimulationManager.create_simulation(project.project_id, "graph_1")
    state.status = status
    state.config_generated = config_generated
    SimulationManager.save_simulation(state)
    return SimulationManager.get_simulation(state.simulation_id)


def _resume(project):
    return resume_point(project, SimulationManager.list_simulations(limit=None))


def test_project_without_a_simulation_resumes_at_the_knowledge_base():
    project = _project()

    point = _resume(project)

    assert (point["step"], point["path"], point["failed"]) == (1, f"/project/{project.project_id}", False)


def test_project_whose_graph_is_not_built_stays_at_step_one_even_with_a_simulation():
    project = _project(ProjectStatus.GRAPH_BUILDING)
    _simulation(project, SimulationStatus.READY)

    assert _resume(project)["step"] == 1


@pytest.mark.parametrize("status, config_generated, step, suffix", [
    (SimulationStatus.PREPARING, False, 2, ""),
    (SimulationStatus.READY, True, 2, ""),
    (SimulationStatus.FAILED, False, 2, ""),
    (SimulationStatus.RUNNING, True, 3, "/start"),
    (SimulationStatus.STOPPED, True, 3, "/start"),
    (SimulationStatus.FAILED, True, 3, "/start"),
    (SimulationStatus.COMPLETED, True, 3, "/start"),
])
def test_simulation_status_picks_the_setup_or_meeting_page(status, config_generated, step, suffix):
    project = _project()
    sim = _simulation(project, status, config_generated)

    point = _resume(project)

    assert (point["step"], point["path"]) == (step, f"/simulation/{sim.simulation_id}{suffix}")
    assert point["failed"] == (status == SimulationStatus.FAILED)


@pytest.mark.parametrize("review, step, suffix, done", [
    (None, 4, "/report", False),
    ("in_review", 5, "/review", False),
    ("approved", 5, "/review", True),
])
def test_report_review_state_picks_the_report_or_review_page(review, step, suffix, done):
    project = _project()
    sim = _simulation(project, SimulationStatus.COMPLETED, True)
    report = ReportManager.create_report(sim.simulation_id, project.project_id, "graph_1")
    if review:
        write_json_atomic(_reviews_path(report.report_id), {"review_status": review})

    point = _resume(project)

    assert (point["step"], point["path"], point["done"]) == (step, f"/simulation/{sim.simulation_id}{suffix}", done)
    assert point["report_id"] == report.report_id


def test_the_most_recently_updated_simulation_of_the_project_wins():
    project = _project()
    other = _project()
    older = _simulation(project, SimulationStatus.RUNNING, True)
    latest = _simulation(project, SimulationStatus.READY)
    foreign = _simulation(other, SimulationStatus.RUNNING, True)
    older.updated_at, latest.updated_at, foreign.updated_at = "2026-01-01", "2026-01-02", "2026-01-03"

    point = resume_point(project, [older, latest, foreign])

    assert (point["step"], point["simulation_id"]) == (2, latest.simulation_id)


@pytest.mark.parametrize("status, continuable", [
    (SimulationStatus.READY, False), (SimulationStatus.RUNNING, False),
    (SimulationStatus.STOPPED, True), (SimulationStatus.COMPLETED, True),
])
def test_only_an_ended_meeting_can_be_continued(status, continuable):
    project = _project()
    _simulation(project, status, config_generated=True)

    assert _resume(project)["continuable"] is continuable
