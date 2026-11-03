"""Tests for report storage: locating reports through the index and concurrent diagram edits."""

import os
import threading

import pytest

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.report_model import ReportManager
from app.models.simulation_model import SimulationManager

UNKNOWN_REPORT = "report_0123456789ab"


@pytest.fixture(autouse=True)
def data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))


def _report():
    sim = SimulationManager.create_simulation("proj_abcdef123456", "agora_graph")
    return ReportManager.create_report(sim.simulation_id, "proj_abcdef123456", "agora_graph", "nasa")


def _count_rescans(monkeypatch):
    scans = []
    original = ReportManager.rebuild_index
    monkeypatch.setattr(ReportManager, "rebuild_index", classmethod(lambda cls: scans.append(1) or original()))
    return scans


def test_a_new_report_can_be_found_by_id():
    report = _report()

    assert ReportManager.get_state(report.report_id).report_id == report.report_id


def test_unknown_ids_cannot_force_a_rescan_on_every_request(monkeypatch):
    _report()
    scans = _count_rescans(monkeypatch)

    for _ in range(3):
        assert ReportManager.get_state(UNKNOWN_REPORT) is None

    assert len(scans) == 1


def test_a_report_is_found_again_after_its_index_is_lost():
    report = _report()
    os.remove(ReportManager._index_path())

    assert ReportManager.get_state(report.report_id).report_id == report.report_id


def test_a_lost_index_is_rebuilt_even_right_after_a_rescan(monkeypatch):
    report = _report()
    assert ReportManager.get_state(UNKNOWN_REPORT) is None
    os.remove(ReportManager._index_path())
    scans = _count_rescans(monkeypatch)

    assert ReportManager.get_state(report.report_id) is not None
    assert len(scans) == 1


def test_a_report_without_diagrams_lists_none():
    assert ReportManager.get_diagrams(_report().report_id) == []


def test_concurrent_deletes_do_not_bring_a_diagram_back():
    report = _report()
    ids = [f"diag_{index:012d}" for index in range(12)]
    ReportManager.save_diagrams(report.report_id, [{"diagram_id": diagram_id} for diagram_id in ids])
    results = []

    def delete(diagram_id):
        results.append(ReportManager.delete_diagram(report.report_id, diagram_id))

    threads = [threading.Thread(target=delete, args=(diagram_id,)) for diagram_id in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [True] * len(ids)
    assert ReportManager.get_diagrams(report.report_id) == []
