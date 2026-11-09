"""Tests for the pipeline run mode (S4-09)."""

from __future__ import annotations

import pytest

from app.models.project_model import ProjectManager
from app.services.run_mode import (
    DEFAULT_RUN_MODE,
    PIPELINE_STEPS,
    RunModeError,
    get_run_state,
    normalize_mode,
    record_continue,
    requires_approval,
    set_run_mode,
)


@pytest.fixture(autouse=True)
def _project_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))


def test_requires_approval_per_mode():
    # step pauses at every step; auto only at the final sign-off; hybrid at the two decision gates.
    assert all(requires_approval("step", s) for s in PIPELINE_STEPS)
    assert requires_approval("auto", "review") and not requires_approval("auto", "report")
    assert requires_approval("hybrid", "graph") and requires_approval("hybrid", "review")
    assert not requires_approval("hybrid", "setup") and not requires_approval("hybrid", "meeting")


def test_normalize_mode_rejects_unknown():
    assert normalize_mode("AUTO") == "auto"
    with pytest.raises(RunModeError):
        normalize_mode("turbo")


def test_default_mode_and_persistence():
    project = ProjectManager.create_project("Demo")
    assert project.run_mode == DEFAULT_RUN_MODE  # step-by-step preserves today's manual flow
    set_run_mode(project.project_id, "hybrid")
    assert ProjectManager.get_project(project.project_id).run_mode == "hybrid"  # survives reload


def test_update_project_keeps_a_run_mode_changed_meanwhile():
    # A graph build holds an old copy of the project; its later save must not undo the user's change.
    project = ProjectManager.create_project("Demo")
    set_run_mode(project.project_id, "hybrid")
    ProjectManager.update_project(project.project_id, lambda p: setattr(p, "graph_id", "g1"))
    saved = ProjectManager.get_project(project.project_id)
    assert (saved.run_mode, saved.graph_id) == ("hybrid", "g1")
    assert ProjectManager.update_project("proj_000000000000", lambda p: None) is None


def test_record_continue_audits_with_note():
    project = ProjectManager.create_project("Demo")
    state = record_continue(project.project_id, "report", note="fixed two requirements")
    assert state["log"][-1]["step"] == "report"
    assert state["log"][-1]["note"] == "fixed two requirements"
    # The log is persisted on the project.
    assert ProjectManager.get_project(project.project_id).run_mode_log[-1]["step"] == "report"


def test_run_state_shape_and_unknown_inputs():
    project = ProjectManager.create_project("Demo")
    set_run_mode(project.project_id, "auto")
    state = get_run_state(project.project_id)
    assert state["run_mode"] == "auto"
    assert {s["step"] for s in state["steps"]} == set(PIPELINE_STEPS)
    with pytest.raises(RunModeError):
        record_continue(project.project_id, "nonsense")
    with pytest.raises(RunModeError):
        get_run_state("proj_doesnotexist")
