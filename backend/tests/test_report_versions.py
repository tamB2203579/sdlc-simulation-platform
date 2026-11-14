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
    saved = save_edited_version(report_id, "#### [SRS-X-001] A\nThe system shall a.\n\n"
                                           "#### Added by hand\nThe system shall b, see [SRS-X-009].", 1)

    assert saved["version"] == 2
    assert ReportManager.get_state(report_id).version == 2
    # The hand-added block has a record; only the reference to a requirement nobody defines is drift.
    assert saved["traceability_drift"] == {"missing_req_ids": [], "unknown_req_ids": ["SRS-X-009"]}


def test_saving_removes_deleted_requirements_but_preserves_the_snapshot(report_id):
    save_edited_version(report_id, "Everything rewritten", 1)

    assert ReportManager.get_content(report_id)["requirements"] == []
    assert ReportManager.get_version_snapshot(report_id, 1)["requirements"] == REQUIREMENTS


def test_saving_writes_new_requirement_ids_into_the_text(report_id):
    saved = save_edited_version(report_id, "#### [SRS-X-001] Kept\nText.\n#### Added by hand\nNew text.", 1)

    assert "#### [SRS-X-003] Added by hand" in saved["markdown_content"]
    assert saved["issued_req_ids"] == ["SRS-X-001", "SRS-X-002", "SRS-X-003"]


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


# ---- Knowledge graph sync ----

class _FakeGraph:
    def __init__(self):
        self.episodes = []

    def add(self, **kwargs):
        self.episodes.append(kwargs)


class _FakeZep:
    def __init__(self):
        self.graph = _FakeGraph()


def test_a_saved_version_sends_only_its_requirement_changes_to_the_graph(report_id):
    from app.services.report.graph_sync import sync_saved_version
    ReportManager.save_content(report_id, {
        **ReportManager.get_content(report_id),
        "markdown_content": "#### [SRS-X-001] A\nThe system shall book.\n#### [SRS-X-002] B\nThe system shall pay.\n",
        "requirements": [{"req_id": "SRS-X-001", "statement": "book."}, {"req_id": "SRS-X-002", "statement": "pay."}],
    })
    md = "#### [SRS-X-001] A\nThe system shall book.\n#### New\nThe system shall refund.\n"
    saved = save_edited_version(report_id, md, 1)
    zep = _FakeZep()

    result = sync_saved_version(report_id, saved["version"], zep_client=zep)

    assert result == {"sent": 1, "episodes": 1, "changed": 1, "removed": 1, "pending": 0}
    episode = zep.graph.episodes[0]
    assert episode["graph_id"] == "agora_graph" and episode["metadata"]["version"] == 2
    assert "specifies requirement SRS-X-003 (functional): refund." in episode["data"]
    assert "removed requirement SRS-X-002; it no longer applies: pay." in episode["data"]
    assert "SRS-X-001" not in episode["data"]  # unchanged requirements are not resent


def test_a_reworded_requirement_names_what_it_replaces_and_a_failed_episode_is_resent(report_id):
    from app.services.report.graph_sync import sync_saved_version
    ReportManager.save_content(report_id, {
        **ReportManager.get_content(report_id),
        "markdown_content": "#### [SRS-X-001] A\nThe system shall book.\n",
        "requirements": [{"req_id": "SRS-X-001", "statement": "The system shall book."}],
    })
    save_edited_version(report_id, "#### [SRS-X-001] A\nThe system shall book online.\n", 1)
    down = _FakeZep()
    down.graph.add = lambda **kwargs: (_ for _ in ()).throw(ConnectionError("zep down"))

    assert sync_saved_version(report_id, 2, zep_client=down)["pending"] == 1

    # The next saved version (here with no requirement change) resends it.
    save_edited_version(report_id, "#### [SRS-X-001] A\nThe system shall book online.\n\nNote.\n", 2)
    zep = _FakeZep()
    result = sync_saved_version(report_id, 3, zep_client=zep)
    assert (result["sent"], result["episodes"], result["pending"]) == (1, 0, 0)
    text = zep.graph.episodes[0]["data"]
    assert zep.graph.episodes[0]["metadata"]["version"] == 2
    assert "changed requirement SRS-X-001; it now requires: book online. It no longer requires: " in text


def test_a_superseded_version_is_not_sent_to_the_graph(report_id):
    from app.services.report.graph_sync import sync_saved_version
    save_edited_version(report_id, "First edit", 1)
    save_edited_version(report_id, "Second edit", 2)
    zep = _FakeZep()

    assert sync_saved_version(report_id, 2, zep_client=zep)["sent"] == 0
    assert zep.graph.episodes == []


def test_saving_folds_split_off_attributes_and_retires_their_ids(report_id):
    ReportManager.save_content(report_id, {
        **ReportManager.get_content(report_id),
        "markdown_content": "#### [SRS-X-001] Pay\nThe system shall take payment.\n\n"
                            "#### [SRS-X-005] Rationale for payment\nRevenue.\n",
    })
    saved = save_edited_version(report_id, "#### [SRS-X-001] Pay\nThe system shall take card payment.\n\n"
                                           "#### [SRS-X-005] Rationale for payment\nRevenue.\n", 1)

    assert "SRS-X-005" not in saved["markdown_content"] and "**Rationale:** Revenue." in saved["markdown_content"]
    assert "SRS-X-005" in saved["issued_req_ids"]  # never handed to another requirement


def test_saving_syncs_edited_fields_and_verification_uses_them(report_id):
    from app.services.report.verify import run_verification

    content = ReportManager.get_content(report_id)
    before = (
        "#### [SRS-X-001] Booking\nThe system shall book.\n"
        "- **Rationale:** Old reason\n"
        "- **Actors:** Player\n"
        "- **Acceptance criteria:**\n  - *Given* a slot *Then* it is booked\n\n"
        "## 4. Qualification Provisions\n\n"
        "| Requirement | Verification Method |\n|---|---|\n| [SRS-X-001] | Test |"
    )
    ReportManager.save_content(report_id, {
        **content, "markdown_content": before,
        "requirements": [{"req_id": "SRS-X-001", "statement": "book.", "priority": "must",
                          "verification_method": "test", "rationale": "Old reason", "actors": ["Player"],
                          "source_rowids": [7], "acceptance_criteria": [{"given": "a slot", "then": "it is booked"}]}],
    })
    after = (
        before.replace("shall book.", "shall cancel.").replace("Old reason", "New reason")
        .replace("- **Actors:** Player\n", "")
        .replace("- **Acceptance criteria:**\n  - *Given* a slot *Then* it is booked\n", "")
        .replace("| Test |", "| Analysis |")
    )
    saved = save_edited_version(report_id, after, 1)
    req, = saved["requirements"]
    assert (req["statement"], req["rationale"], req["verification_method"]) == ("cancel.", "New reason", "analysis")
    assert req["actors"] == [] and req["acceptance_criteria"] == []
    assert req["source_rowids"] == [7] and req["traceability_needs_review"]
    result = run_verification(report_id)
    assert {f["code"] for f in result["findings"]} >= {"untestable", "traceability_needs_review"}
    assert result["metrics"]["source_grounding"] == 0

    from app.services.report.review import set_requirement_review

    set_requirement_review(report_id, "SRS-X-001", "approved", ReportManager.get_state(report_id).version)
    result = run_verification(report_id)
    assert "traceability_needs_review" not in {f["code"] for f in result["findings"]}
    assert result["metrics"]["source_grounding"] == 100


def test_an_old_edited_report_keeps_live_ids_but_never_reuses_them_after_deletion(report_id):
    from app.services.report.requirements_sync import current_requirements

    content = ReportManager.get_content(report_id)
    original = "#### [SRS-X-003] Hand-added\nSend a receipt."
    ReportManager.save_content(report_id, {
        **content, "markdown_content": original, "source": "edited", "issued_req_ids": ["SRS-X-003"],
    })
    live = current_requirements(ReportManager.get_content(report_id), "X")
    assert [r["req_id"] for r in live] == ["SRS-X-003"]
    assert save_edited_version(report_id, "", 1)["requirements"] == []
    new = save_edited_version(report_id, "#### [SRS-X-003] New\nCollect payment.", 2)
    assert [r["req_id"] for r in new["requirements"]] == ["SRS-X-004"]
    assert "#### [SRS-X-004] New" in new["markdown_content"]


def test_historical_export_uses_the_diagram_frozen_at_save(report_id):
    from app.services.report.export import export_md

    ReportManager.save_diagrams(report_id, [{"title": "Frozen design", "mermaid": "flowchart TB\nA --> B"}])
    save_edited_version(report_id, "First edit", 1)
    ReportManager.save_diagrams(report_id, [{"title": "New design", "mermaid": "flowchart TB\nA --> C"}])

    old = export_md(report_id, 1).data.decode()
    assert "Frozen design" in old and "New design" not in old
    assert "New design" in export_md(report_id).data.decode()


def test_legacy_snapshot_export_notes_missing_diagram_history(report_id):
    from app.services.report.export import export_md

    save_edited_version(report_id, "Current text", 1)
    ReportManager.save_version_snapshot(report_id, 1, {"markdown_content": "Original text"})
    ReportManager.save_diagrams(report_id, [{"title": "New design"}])

    old = export_md(report_id, 1).data.decode()
    assert "Diagram history is unavailable" in old and "Original text" in old
    assert "New design" not in old
