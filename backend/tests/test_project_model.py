"""Tests for project persistence: broken project files, extracted text and the saved graph."""

import json
import os

import pytest

from app.models.project_model import ProjectManager


@pytest.fixture(autouse=True)
def projects_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))


def _write_project_file(project_id, content):
    folder = os.path.join(ProjectManager.PROJECTS_DIR, project_id)
    os.makedirs(folder)
    with open(os.path.join(folder, "project.json"), "w", encoding="utf-8") as handle:
        handle.write(content)


@pytest.mark.parametrize(
    "content",
    [
        json.dumps({"project_id": "proj_000000000bad", "status": "legacy_status"}),
        json.dumps(["not", "an", "object"]),
        "{not json",
    ],
)
def test_a_broken_project_file_reads_as_no_project(content):
    _write_project_file("proj_000000000bad", content)

    assert ProjectManager.get_project("proj_000000000bad") is None


def test_a_broken_project_file_does_not_hide_the_others():
    good = ProjectManager.create_project("Good")
    _write_project_file("proj_000000000bad", json.dumps({"status": "legacy_status"}))

    assert [project.project_id for project in ProjectManager.list_projects()] == [good.project_id]


def test_listing_respects_the_limit():
    for name in ("One", "Two", "Three"):
        ProjectManager.create_project(name)

    assert len(ProjectManager.list_projects(limit=2)) == 2
    assert len(ProjectManager.list_projects(limit=None)) == 3


def test_a_saved_project_reads_back():
    project = ProjectManager.create_project("Demo")
    project.graph_id = "agora_graph"
    ProjectManager.save_project(project)

    assert ProjectManager.get_project(project.project_id).graph_id == "agora_graph"


def test_deleting_a_project_removes_its_folder():
    project = ProjectManager.create_project("Demo")

    assert ProjectManager.delete_project(project.project_id) is True
    assert ProjectManager.get_project(project.project_id) is None
    assert ProjectManager.delete_project(project.project_id) is False


def test_extracted_text_reads_back_and_is_none_before_saving():
    project = ProjectManager.create_project("Demo")
    assert ProjectManager.get_extracted_text(project.project_id) is None

    ProjectManager.save_extracted_text(project.project_id, "Yêu cầu đặt sân")

    assert ProjectManager.get_extracted_text(project.project_id) == "Yêu cầu đặt sân"


def test_saved_graph_reads_back_and_is_none_before_saving():
    project = ProjectManager.create_project("Demo")
    assert ProjectManager.get_graph(project.project_id) is None

    graph = {"nodes": [{"uuid": "n1"}], "edges": []}
    ProjectManager.save_graph(project.project_id, graph)

    assert ProjectManager.get_graph(project.project_id) == graph


def test_project_name_from_prefers_candidate_then_file_name():
    from app.models.project_model import project_name_from

    assert project_name_from("Badminton Court Booking Platform for Clubs") == "Badminton Court Booking Platform"
    assert project_name_from("Unnamed Project", ["badminton-court-booking.md"]) == "Badminton Court Booking"
    assert project_name_from("", ["/x/HR_leave_portal.v2.pdf"]) == "HR Leave Portal V2"
    assert project_name_from(None, []) == "Unnamed Project"
