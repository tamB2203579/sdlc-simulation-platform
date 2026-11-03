"""Tests for loading a project's graph through the short cache in front of Zep."""

import pytest

from app.models.project_model import ProjectManager
from app.services import graph_builder
from app.services.graph_builder import clear_graph_cache, load_project_graph

GRAPH = {"nodes": [{"uuid": "n1"}], "edges": []}


class _Builder:
    def __init__(self, graph=None, error=None):
        self.graph, self.error = graph or GRAPH, error
        self.reads = 0

    def get_graph_data(self, graph_id):
        self.reads += 1
        if self.error:
            raise self.error
        return self.graph


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    clear_graph_cache()
    yield
    clear_graph_cache()


@pytest.fixture
def project():
    created = ProjectManager.create_project("Demo")
    created.graph_id = "agora_graph"
    return created


def test_polls_within_the_window_share_one_read(project):
    builder = _Builder()

    assert load_project_graph(project, builder) == (GRAPH, True)
    assert load_project_graph(project, builder) == (GRAPH, True)

    assert builder.reads == 1


def test_a_fresh_request_reads_again(project):
    builder = _Builder()
    load_project_graph(project, builder)

    load_project_graph(project, builder, fresh=True)

    assert builder.reads == 2


def test_a_fresh_read_updates_what_later_polls_get(project):
    load_project_graph(project, _Builder())
    newer = {"nodes": [{"uuid": "n2"}], "edges": []}

    load_project_graph(project, _Builder(newer), fresh=True)

    assert load_project_graph(project, _Builder())[0] == newer


def test_an_old_cache_entry_is_read_again(project, monkeypatch):
    monkeypatch.setattr(graph_builder, "GRAPH_CACHE_SECONDS", 0.0)
    builder = _Builder()

    load_project_graph(project, builder)
    load_project_graph(project, builder)

    assert builder.reads == 2


def test_each_graph_has_its_own_cache_entry(project):
    builder = _Builder()
    load_project_graph(project, builder)
    project.graph_id = "agora_other_graph"

    load_project_graph(project, builder)

    assert builder.reads == 2


def test_a_read_saves_the_local_copy(project):
    load_project_graph(project, _Builder())

    assert ProjectManager.get_graph(project.project_id) == GRAPH


def test_an_unchanged_graph_is_not_written_again(project, monkeypatch):
    load_project_graph(project, _Builder())
    writes = []
    monkeypatch.setattr(ProjectManager, "save_graph", classmethod(lambda cls, *args: writes.append(args)))

    load_project_graph(project, _Builder(), fresh=True)

    assert writes == []


def test_a_changed_graph_is_written(project):
    load_project_graph(project, _Builder())
    newer = {"nodes": [{"uuid": "n2"}], "edges": []}

    load_project_graph(project, _Builder(newer), fresh=True)

    assert ProjectManager.get_graph(project.project_id) == newer


def test_a_failed_local_save_still_returns_the_graph(project, monkeypatch):
    def disk_full(cls, *args):
        raise OSError("disk full")

    monkeypatch.setattr(ProjectManager, "save_graph", classmethod(disk_full))

    assert load_project_graph(project, _Builder()) == (GRAPH, True)


def test_zep_failure_serves_the_saved_copy_as_not_live(project):
    ProjectManager.save_graph(project.project_id, GRAPH)

    assert load_project_graph(project, _Builder(error=RuntimeError("down"))) == (GRAPH, False)


def test_without_a_builder_or_a_graph_id_only_the_saved_copy_is_used(project):
    ProjectManager.save_graph(project.project_id, GRAPH)
    builder = _Builder()

    assert load_project_graph(project, None) == (GRAPH, False)
    project.graph_id = None
    assert load_project_graph(project, builder) == (GRAPH, False)
    assert builder.reads == 0
