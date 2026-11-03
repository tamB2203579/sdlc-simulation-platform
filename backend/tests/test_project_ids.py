"""Tests for project ID validation, which keeps every project path inside the projects root."""

import os

import pytest

from app.models.project_model import ProjectManager


@pytest.fixture
def layout(tmp_path, monkeypatch):
    """A projects root with folders beside it that a traversal would reach."""
    projects = tmp_path / "uploads" / "projects"
    projects.mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.mkdir()
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(projects))
    return tmp_path, victim


@pytest.mark.parametrize(
    "project_id",
    ["..", "../..", "..\..\victim", "proj_abc", "PROJ_ABCDEF123456", "proj_abcdef123456\n", "", None, 123],
)
def test_bad_project_ids_are_rejected(layout, project_id):
    root, _ = layout
    assert ProjectManager.is_valid_project_id(project_id) is False
    assert ProjectManager.delete_project(project_id) is False
    assert ProjectManager.get_project(project_id) is None
    assert ProjectManager.get_extracted_text(project_id) is None
    assert ProjectManager.get_graph(project_id) is None
    assert (root / "uploads").is_dir()


def test_absolute_path_cannot_be_deleted(layout):
    _, victim = layout
    assert ProjectManager.delete_project(str(victim)) is False
    assert victim.is_dir()


def test_writing_with_a_bad_id_raises(layout):
    with pytest.raises(ValueError, match="Invalid project ID"):
        ProjectManager.save_extracted_text("../outside", "text")


def test_real_projects_still_work(layout):
    project = ProjectManager.create_project("Demo")
    assert ProjectManager.is_valid_project_id(project.project_id)
    assert ProjectManager.get_project(project.project_id).name == "Demo"
    assert ProjectManager.delete_project(project.project_id) is True
    assert not os.path.exists(os.path.join(ProjectManager.PROJECTS_DIR, project.project_id))
