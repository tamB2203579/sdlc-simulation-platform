"""Tests for saving edited SRS text as a new version and for noting drift from the requirement records."""

import pytest

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager
from app.services.report import versions
from app.services.report.versions import (
    ReportNotEditable,
    ReportNotFound,
    VersionConflict,
    save_edited_version,
    traceability_drift,
)

REQUIREMENTS = [{"req_id": "SRS-X-001"}, {"req_id": "SRS-X-002"}]


@pytest.fixture(autouse=True)
def data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))


@pytest.fixture
def report_id():
    sim = SimulationManager.create_simulation("proj_abcdef123456", "agora_graph")
    state = ReportManager.create_report(sim.simulation_id, "proj_abcdef123456", "agora_graph", "nasa")
    ReportManager.save_content(state.report_id, {
        "title": "Demo",
        "markdown_content": "[SRS-X-001] and [SRS-X-002]",
        "sections": [],
        "requirements": REQUIREMENTS,
    })
    state.status = ReportStatus.COMPLETED
    state.version = 1
    ReportManager.save_state(state)
    return state.report_id


# ---- Drift ----

def test_text_that_matches_its_records_has_no_drift():
    assert traceability_drift("[SRS-X-001] and [SRS-X-002]", REQUIREMENTS) == {"missing_req_ids": [], "unknown_req_ids": []}


def test_drift_is_reported_in_both_directions():
    drift = traceability_drift("Keeps [SRS-X-001] and adds [SRS-X-009].", REQUIREMENTS)

    assert drift == {"missing_req_ids": ["SRS-X-002"], "unknown_req_ids": ["SRS-X-009"]}


def test_a_requirement_cited_twice_counts_once():
    drift = traceability_drift("SRS-X-009 and SRS-X-009 and SRS-X-001 and SRS-X-002", REQUIREMENTS)

    assert drift["unknown_req_ids"] == ["SRS-X-009"]


def test_text_that_only_resembles_an_id_is_ignored():
    assert traceability_drift("SRS-X-1 and SRS-lower-001", [])["unknown_req_ids"] == []


def test_records_without_an_id_are_ignored():
    assert traceability_drift("", [{"statement": "No id"}, {"req_id": ""}])["missing_req_ids"] == []


# ---- Saving ----

def test_saving_creates_a_version_and_records_the_drift(report_id):
    saved = save_edited_version(report_id, "Only [SRS-X-001] and [SRS-X-009]", 1)

    assert saved["version"] == 2
    assert ReportManager.get_state(report_id).version == 2
    assert saved["traceability_drift"] == {"missing_req_ids": ["SRS-X-002"], "unknown_req_ids": ["SRS-X-009"]}


def test_saving_does_not_change_the_requirement_records(report_id):
    save_edited_version(report_id, "Everything rewritten", 1)

    assert ReportManager.get_content(report_id)["requirements"] == REQUIREMENTS


def test_saving_unchanged_text_makes_no_new_version(report_id):
    saved = save_edited_version(report_id, "[SRS-X-001] and [SRS-X-002]", 1)

    assert saved["version"] == 1
    assert ReportManager.get_state(report_id).version == 1


def test_saving_from_an_old_version_is_a_conflict(report_id):
    save_edited_version(report_id, "First edit", 1)

    with pytest.raises(VersionConflict):
        save_edited_version(report_id, "Second edit", 1)


def test_a_compiling_report_cannot_be_edited(report_id):
    state = ReportManager.get_state(report_id)
    state.status = ReportStatus.GENERATING
    ReportManager.save_state(state)

    with pytest.raises(ReportNotEditable):
        save_edited_version(report_id, "Edit", 1)


def test_saving_to_an_unknown_report_fails():
    with pytest.raises(ReportNotFound):
        save_edited_version("report_0123456789ab", "Edit", 1)


@pytest.mark.parametrize("markdown", [None, 5, ["text"]])
def test_only_text_can_be_saved(report_id, markdown):
    with pytest.raises(ValueError, match="must be a string"):
        save_edited_version(report_id, markdown, 1)


def test_oversized_text_is_refused(report_id, monkeypatch):
    monkeypatch.setattr(versions, "MAX_MARKDOWN_CHARS", 5)

    with pytest.raises(ValueError, match="exceeds"):
        save_edited_version(report_id, "Too long for the limit", 1)
