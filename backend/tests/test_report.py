"""Tests for SRS identifiers, standard templates, the generation pipeline and the report API."""

from __future__ import annotations

import os
import time

import pytest

from app import create_app
from app.config import Config
from app.models.project_model import ProjectManager
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.meeting.run_state import RunStore
from app.services.report.export import ExportError, ExportFormatError, ExportNotReady
from app.services.report.identifiers import assign_srs_ids, build_rtm, srs_id
from app.utils.language import detect_document_language
from app.services.report.templates import available_standards, get_template, RenderContext
from app.services.requirements.model import CanonicalItem, OpenItem, ProjectMeta, RequirementSet


# ---- Identifiers ----

def test_srs_id():
    assert srs_id("COURTB", 7) == "SRS-COURTB-007"


def _req_set() -> RequirementSet:
    rs = RequirementSet(simulation_id="sim_0123456789ab", project_id="proj_abcdef123456")
    rs.project = ProjectMeta(summary="Book badminton courts", stakeholders=[{"name": "Lan", "role": "Customer"}],
                             source_documents=["brief.pdf"], glossary=[{"name": "Court", "summary": "a playable court"}])
    rs.items = [
        CanonicalItem(id="REQ-1.1", thread_id="T-1", status="confirmed", kind="functional",
                      statement="allow players to book a court by the hour", rationale="players need it",
                      actors=["Player"], priority="must", verification_method="test",
                      acceptance_criteria=[{"given": "logged in", "when": "pick a slot", "then": "it is booked", "source_rowids": [10]}],
                      graph_node_ids=["n1"], source_rowids=[10]),
        CanonicalItem(id="REQ-2.1", thread_id="T-2", status="specified", kind="quality",
                      statement="respond within 2 seconds", priority="should", verification_method="test",
                      source_rowids=[20]),
    ]
    rs.open_items = [OpenItem(id="OI-1", kind="TBD", text="payment gateway not decided", item_id="REQ-1.1")]
    return rs


def test_assign_srs_ids_numbers_each_kind_separately_and_builds_rtm():
    reqs = assign_srs_ids(_req_set())
    assert [r["req_id"] for r in reqs] == ["FR-001", "NFR-001"]
    assert reqs[0]["graph_node_ids"] == ["n1"] and reqs[0]["canonical_id"] == "REQ-1.1"
    rtm = build_rtm(reqs)
    assert rtm[0] == {"req_id": "FR-001", "thread_id": "T-1", "graph_node_ids": ["n1"],
                      "source_rowids": [10], "diagram_ids": []}


# ---- Templates ----

def _ctx() -> RenderContext:
    rs = _req_set()
    reqs = assign_srs_ids(rs)
    return RenderContext(project_name="Court Booking", domain="COURTB", standard="nasa",
                         project=rs.project.to_dict(), requirements=reqs, rtm=build_rtm(reqs),
                         open_items=[oi.to_dict() for oi in rs.open_items], llm=None)


@pytest.mark.parametrize("standard", available_standards())
def test_every_template_renders_each_section_with_req_ids(standard):
    """Each standard renders all sections deterministically and surfaces the bracketed SRS ids."""
    ctx = _ctx()
    template = get_template(standard)
    rendered = "\n".join(section.render(ctx) for section in template.sections())
    assert "[FR-001]" in rendered
    assert "NFR-001" in rendered
    # Traceability + open items reach the document.
    assert "payment gateway not decided" in rendered


def test_nasa_marks_requirements_as_shall_and_agile_as_stories():
    nasa = "\n".join(s.render(_ctx()) for s in get_template("nasa").sections())
    assert "SHALL" in nasa
    agile = "\n".join(s.render(_ctx()) for s in get_template("agile").sections())
    assert "**As**" in agile and "**I want**" in agile


# ---- Section mapping (S4-01) ----

def test_nasa_subsection_routes_by_kind_then_category():
    from app.services.report.section_map import nasa_subsection
    assert nasa_subsection({"kind": "functional"}) == "functional"
    assert nasa_subsection({"kind": "interface"}) == "external_interface"
    assert nasa_subsection({"kind": "data"}) == "data"
    # Quality/constraint requirements are placed by their first recognised category.
    assert nasa_subsection({"kind": "quality", "categories": ["security"]}) == "security"
    assert nasa_subsection({"kind": "quality", "categories": ["privacy"]}) == "security"
    assert nasa_subsection({"kind": "quality", "categories": ["performance"]}) == "quality"
    assert nasa_subsection({"kind": "constraint", "categories": ["personnel"]}) == "personnel"
    assert nasa_subsection({"kind": "constraint", "categories": ["compliance"]}) == "constraint"
    # A forward-compatible category the model may gain later still lands in its subsection.
    assert nasa_subsection({"kind": "constraint", "categories": ["training"]}) == "training"
    # No category -> the generic quality / constraints subsection, never dropped.
    assert nasa_subsection({"kind": "quality", "categories": []}) == "quality"
    assert nasa_subsection({"kind": "constraint", "categories": ["mystery"]}) == "constraint"


def test_ieee_subsection_routes():
    from app.services.report.section_map import ieee_subsection
    assert ieee_subsection({"kind": "functional"}) == "functional"
    assert ieee_subsection({"kind": "interface"}) == "external_interface"
    assert ieee_subsection({"kind": "quality", "categories": ["performance"]}) == "performance"
    assert ieee_subsection({"kind": "quality", "categories": ["security"]}) == "attributes"
    assert ieee_subsection({"kind": "constraint"}) == "constraint"


def test_nasa_csci_renders_used_subsections_and_collapses_empty_ones():
    from app.services.report.section_map import NASA_CSCI
    nasa = "\n".join(s.render(_ctx()) for s in get_template("nasa").sections())
    assert len(NASA_CSCI) == 18
    # Subsections with requirements get their own heading (functional -> 3.2, quality -> 3.11).
    assert "### 3.2 CSCI Capability Requirements" in nasa
    assert "### 3.11 Software Quality Factors" in nasa
    # The empty mandated subsections are collapsed into one line that still names them.
    assert "Not applicable in this release:" in nasa
    assert "3.7 Safety Requirements" in nasa and "3.13 Personnel-Related Requirements" in nasa


def test_empty_subsection_has_no_heading():
    nasa = "\n".join(s.render(_ctx()) for s in get_template("nasa").sections())
    assert "### 3.7 Safety Requirements" not in nasa  # empty subsection is collapsed, not headed
    na_line = next(line for line in nasa.splitlines() if "Not applicable in this release" in line)
    assert "Safety Requirements" in na_line


def test_requirement_block_is_lean():
    from app.services.report.templates.base import render_requirement
    reqs = assign_srs_ids(_req_set())
    block = render_requirement(reqs[0], lang="en")  # a must-have requirement with rationale + acceptance
    assert "Rationale" in block and "Acceptance criteria" in block
    assert "Critical (Must)" in block  # the must-have tag is kept
    # Redundant per-requirement meta is dropped — it lives in the RTM and Qualification chapters.
    assert "Traceability" not in block and "Kind:" not in block and "tags:" not in block


def test_states_and_criticality_subsections_are_derived():
    from app.services.report.templates.base import criticality_md, states_modes_md
    rs = _req_set()
    reqs = assign_srs_ids(rs)
    reqs[0]["states_modes"] = ["Nominal", "Degraded"]
    ctx = RenderContext(project_name="Court Booking", domain="COURTB", standard="nasa",
                        project=rs.project.to_dict(), requirements=reqs, rtm=build_rtm(reqs),
                        open_items=[], llm=None)
    assert "Nominal" in states_modes_md(ctx) and "Degraded" in states_modes_md(ctx)
    # Criticality groups the two requirements by their must/should priority.
    crit = criticality_md(ctx)
    assert "[FR-001]" in crit and "[NFR-001]" in crit


class _ChapterLLM:
    """Calls the requirements tool three times, then answers with the given chapter."""

    def __init__(self, chapter):
        self.replies = ['<tool_call>{"name": "query_requirements", "parameters": {}}</tool_call>'] * 3
        self.replies.append("Final Answer:\n" + chapter)

    def chat(self, messages, **kwargs):
        return self.replies.pop(0)


def _agent_ctx(chapter):
    from app.services.report.react_writer import build_tools

    ctx = _ctx()
    ctx.llm = _ChapterLLM(chapter)
    ctx.tools = build_tools(ctx.requirements)
    steps = []
    ctx.on_step = lambda action, details: steps.append((action, details))
    return ctx, steps


def test_agent_writes_the_requirements_chapter_when_every_block_survives():
    from app.services.report.templates.ieee import _specific_requirements, _specific_requirements_md

    written = "These are the specific requirements.\n\n" + _specific_requirements_md(_ctx())
    ctx, steps = _agent_ctx(written)

    assert _specific_requirements(ctx) == written
    assert ("rejected", {"reason": "format_check"}) not in steps


def test_agent_chapter_falls_back_when_a_requirement_is_dropped_or_reworded():
    from app.services.report.templates.ieee import _specific_requirements, _specific_requirements_md

    full = _specific_requirements_md(_ctx())
    dropped = full.split("#### [NFR-001]")[0]
    reworded = full.replace("respond within 2 seconds", "respond quickly")
    for chapter in (dropped, reworded):
        ctx, steps = _agent_ctx(chapter)
        assert _specific_requirements(ctx) == full
        assert ("rejected", {"reason": "format_check"}) in steps


def test_agent_verification_matrix_must_keep_each_recorded_method():
    from app.services.report.templates.base import verification_chapter, verification_matrix

    chapter = verification_chapter("Verification")
    table = verification_matrix(_ctx())
    written = "Each requirement is verified as follows.\n\n" + table
    ctx, _ = _agent_ctx(written)
    assert chapter(ctx) == written

    ctx, steps = _agent_ctx(table.replace("| Test |", "| Inspection |", 1))
    assert chapter(ctx) == table
    assert ("rejected", {"reason": "format_check"}) in steps


# ---- Requirements sync + verify (S4-02) ----

def test_sync_drops_deleted_keeps_attrs_and_adds_new():
    from app.services.report.requirements_sync import sync_requirements
    prior = [
        {"req_id": "SRS-X-001", "statement": "old wording", "kind": "quality", "priority": "must",
         "graph_node_ids": ["n1"]},
        {"req_id": "SRS-X-002", "statement": "to be deleted", "kind": "functional"},
    ]
    md = (
        "#### [SRS-X-001] title\nThe system **SHALL** do the new thing.\n"
        "- **Priority:** Critical\n\n"
        "#### a brand new requirement\nThe system must send a receipt by email.\n"
    )
    out = sync_requirements(md, prior, "X")
    ids = [r["req_id"] for r in out]
    assert "SRS-X-001" in ids and "SRS-X-002" not in ids  # kept vs deleted
    kept = next(r for r in out if r["req_id"] == "SRS-X-001")
    assert kept["kind"] == "quality" and kept["graph_node_ids"] == ["n1"]  # structured attrs carried over
    assert kept["statement"] == "do the new thing."  # statement refreshed, lead-in + bold stripped
    added = [r for r in out if r["req_id"] not in ("SRS-X-001", "SRS-X-002")]
    assert len(added) == 1 and added[0]["req_id"] == "SRS-X-003"  # legacy report: fresh legacy id, never reused


def test_sync_kind_ids_keep_written_ids_and_number_per_prefix():
    from app.services.report.requirements_sync import sync_requirements
    prior = [
        {"req_id": "FR-001", "statement": "book a court", "kind": "functional"},
        {"req_id": "FR-002", "statement": "removed later", "kind": "functional"},
        {"req_id": "NFR-001", "statement": "respond fast", "kind": "quality"},
    ]
    md = (
        "#### [FR-001] book\nThe system SHALL book a court.\n"
        "#### [NFR-004] split off by the agent\nThe system SHALL answer within 2 s.\n"
        "#### [FR-001] pasted twice\nThe system SHALL send a receipt.\n"
        "#### no id\nThe system SHALL log every booking.\n"
    )
    out = sync_requirements(md, prior, "X")
    assert [r["req_id"] for r in out] == ["FR-001", "NFR-004", "FR-003", "FR-004"]
    assert out[1]["kind"] == "quality"  # a written, unused id is kept and its prefix sets the kind
    assert out[2]["kind"] == "functional"  # the duplicate gets the next FR number; FR-002 is never reused


def test_stamped_ids_stay_with_hand_added_requirements():
    from app.services.report.requirements_sync import stamp_requirement_ids
    prior = [{"req_id": "FR-001", "statement": "book a court", "kind": "functional"}]
    blk = lambda head, text: f"#### {head}\nThe system SHALL {text}.\n"
    v2, v2_records = stamp_requirement_ids(blk("[FR-001] book", "book a court") + blk("New A", "send a receipt"), prior, "X")
    assert "#### [FR-002] New A" in v2

    # Another hand-added block above it no longer shifts New A's id.
    v3, records = stamp_requirement_ids(blk("New Z", "log bookings") + v2, v2_records, "X", ["FR-002"])
    assert [r["req_id"] for r in records] == ["FR-003", "FR-001", "FR-002"]
    assert v3.splitlines()[0] == "#### [FR-003] New Z"


def test_sync_never_reuses_an_issued_id_that_was_deleted():
    from app.services.report.requirements_sync import sync_requirements
    prior = [{"req_id": "FR-001", "statement": "book a court", "kind": "functional"}]
    md = "#### [FR-001] book\nThe system SHALL book.\n#### fresh\nThe system SHALL log.\n"
    assert [r["req_id"] for r in sync_requirements(md, prior, "X", ["FR-001", "FR-002"])] == ["FR-001", "FR-003"]


def test_recompile_keeps_ids_of_the_same_meeting_items():
    from app.services.report.identifiers import carry_over_ids
    previous = [
        {"req_id": "FR-001", "canonical_id": "REQ-1.1"},
        {"req_id": "FR-002", "canonical_id": "REQ-2.1"},
        {"req_id": "FR-004", "canonical_id": None},  # hand-added in an edited version
    ]
    fresh = [
        {"req_id": "FR-001", "canonical_id": "REQ-2.1"},
        {"req_id": "FR-002", "canonical_id": "REQ-9.1"},
        {"req_id": "NFR-001", "canonical_id": "REQ-1.1"},
    ]
    issued = carry_over_ids(fresh, previous, ["FR-003"])
    assert [r["req_id"] for r in fresh] == ["FR-002", "FR-005", "FR-001"]
    assert issued == {"FR-001", "FR-002", "FR-003", "FR-004", "FR-005"}


def test_first_compile_keeps_plain_numbering():
    from app.services.report.identifiers import carry_over_ids
    fresh = [{"req_id": "FR-001", "canonical_id": "REQ-1.1"}]
    assert carry_over_ids(fresh, [], []) == {"FR-001"} and fresh[0]["req_id"] == "FR-001"


def test_sync_split_block_inherits_traceability_and_reads_its_own_fields():
    from app.services.report.requirements_sync import sync_requirements
    from app.services.report.verify import _requirement_findings
    prior = [
        {"req_id": "FR-001", "canonical_id": "REQ-3.1", "statement": "notify staff and gate visibility",
         "kind": "functional", "thread_id": "T-3", "graph_node_ids": ["n7"], "source_rowids": [42],
         "priority": "should", "rationale": "venues control skill claims", "verification_method": "test",
         "acceptance_criteria": [{"given": "a", "when": "b", "then": "c"}]},
        {"req_id": "NFR-001", "canonical_id": "REQ-9.1", "statement": "answer fast", "kind": "quality",
         "thread_id": "T-9", "graph_node_ids": ["n9"], "source_rowids": [90]},
    ]
    md = (
        "## 3. Requirements\n"
        "#### [FR-001] notify staff\nThe system **SHALL** notify venue staff.\n"
        "#### [NFR-001] answer fast\nThe system **SHALL** answer within 2 s.\n"
        "#### [FR-002] game visibility\nThe game **SHALL** be visible only after approval.\n"
        "- **Rationale:** *Unsupported* – not confirmed by source data.\n"
        "- **Priority:** Major (Should) · **Verification:** Demonstration · **Kind:** functional\n"
        "- **Actors:** Player, System\n"
        "- **Acceptance criteria:**\n"
        "  - *Given* an approved level *When* the game is listed *Then* players can see it\n"
        "- **Traceability:** thread T-3 · 1 graph node(s)\n"
        "## 4. Appendix\n"
        "#### [FR-003] orphan\nThe system **SHALL** export a log.\n"
    )
    out = {r["req_id"]: r for r in sync_requirements(md, prior, "X")}
    split = out["FR-002"]
    # Same thread as FR-001, so it is FR-001's child even though NFR-001 sits in between.
    assert split["derived_from"] == "FR-001"
    assert split["graph_node_ids"] == ["n7"] and split["source_rowids"] == [42] and split["thread_id"] == "T-3"
    assert split["priority"] == "should"
    assert split["rationale"] == "venues control skill claims"  # an "Unsupported" rationale falls back
    assert split["verification_method"] == "demonstration" and split["actors"] == ["Player", "System"]
    assert split["acceptance_criteria"] == [
        {"given": "an approved level", "when": "the game is listed", "then": "players can see it"}]
    assert not [f for f in _requirement_findings([split]) if f["severity"] == "error"]
    # A new block alone in another chapter has nothing to inherit and still needs its own evidence.
    orphan = out["FR-003"]
    assert "derived_from" not in orphan and orphan["graph_node_ids"] == []


def test_verify_checklist_flags_requirement_defects():
    from app.services.report.verify import _duplicate_findings, _requirement_findings
    reqs = [
        {"req_id": "R1", "statement": "store the booking", "priority": "must",
         "graph_node_ids": ["n1"], "rationale": "needed", "verification_method": "test",
         "acceptance_criteria": [{"given": "g", "when": "w", "then": "it is stored"}]},
        # Vague wording, and no acceptance criteria to pin it down -> flagged ambiguous.
        {"req_id": "R2", "statement": "the page must be fast and user-friendly", "priority": "should",
         "source_rowids": [1], "verification_method": "test"},
        {"req_id": "R3", "statement": "log in; the system also exports reports", "priority": "must",
         "graph_node_ids": ["n2"], "rationale": "x", "verification_method": "test",
         "acceptance_criteria": [{"given": "g", "when": "w", "then": "done"}]},
        {"req_id": "R4", "statement": "do a thing", "priority": "must"},
    ]
    codes = {(f["req_id"], f["code"]) for f in _requirement_findings(reqs)}
    assert not any(rid == "R1" for rid, _ in codes)  # clean requirement has no findings
    assert ("R2", "ambiguous") in codes
    assert ("R3", "compound") in codes  # the semicolon joins two obligations
    assert ("R4", "missing_traceability") in codes and ("R4", "untestable") in codes
    assert not any(code == "missing_rationale" for _, code in codes)  # rationale is no longer flagged
    # Without embeddings, near-identical statements still surface as possible duplicates (no LLM).
    dup = _duplicate_findings(
        [{"req_id": "A", "statement": "the system shall store the booking record"},
         {"req_id": "B", "statement": "the system shall store the booking record now"}],
        llm=None,
    )
    assert any(f["code"] == "possible_duplicate" for f in dup)


def test_recheck_clears_a_changed_requirement_only_when_its_evidence_supports_it(monkeypatch):
    from types import SimpleNamespace

    from app.services.report import verify

    said = {42: "retry the inventory update three times, then mark the cancellation pending"}
    monkeypatch.setattr(verify, "fetch_utterances", lambda db, after_rowid, until_rowid: (
        [SimpleNamespace(content=said[until_rowid])] if until_rowid in said else []))

    class _Judge:
        def chat(self, messages, **kwargs):
            return "Yes." if "pending" in messages[-1]["content"].split("Requirement:")[1] else "no"

    reqs = [
        {"req_id": "A", "statement": "mark the cancellation pending", "source_rowids": [42],
         "traceability_needs_review": True},
        {"req_id": "B", "statement": "refund the player", "source_rowids": [42], "traceability_needs_review": True},
        {"req_id": "C", "statement": "mark the cancellation pending", "source_rowids": [7],
         "traceability_needs_review": True},  # its evidence is gone, so nothing to check against
        {"req_id": "D", "statement": "mark the cancellation pending", "source_rowids": [42]},  # unchanged
    ]

    assert verify._recheck_traceability(reqs, _Judge(), "db") == ["A"]
    assert verify._recheck_traceability(reqs, None, "db") == []


def test_run_and_load_verification_persists_per_version(report_dirs):
    from app.services.report.verify import load_verification, run_verification
    rid = _completed_report_with_content()  # one untraced, un-rationaled, untestable requirement
    assert load_verification(rid) is None  # nothing stored before the first run
    result = run_verification(rid, llm_client=None)
    assert result["version"] == 1
    assert result["metrics"]["requirements_total"] == 1
    assert {f["code"] for f in result["findings"]} >= {"missing_traceability"}
    assert load_verification(rid) == result  # persisted for the current version


def test_verify_endpoints(report_client):
    rid = _completed_report_with_content()
    assert report_client.get(f"/api/report/{rid}/verify").get_json()["data"] is None  # not run yet
    started = report_client.post(f"/api/report/{rid}/verify")
    assert started.status_code == 202
    task_id = started.get_json()["data"]["task_id"]
    deadline = time.time() + 5.0
    while time.time() < deadline:
        task = report_client.post(f"/api/report/{rid}/verify/status", json={"task_id": task_id}).get_json()["data"]
        if task["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert task["status"] == "completed"
    stored = report_client.get(f"/api/report/{rid}/verify").get_json()["data"]
    assert stored is not None and "metrics" in stored and "findings" in stored


# ---- Review & sign-off (S4-03) ----

def _clean_report() -> str:
    """A completed one-requirement report with no verification errors, ready to approve."""
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")
    state.status = ReportStatus.COMPLETED
    ReportManager.save_state(state)
    from app.services.report.templates import get_template
    sections = "\n\n".join(f"## {section.title}\n\nSection content." for section in get_template("nasa").sections())
    ReportManager.save_content(state.report_id, {
        "report_id": state.report_id, "domain": "CLEAN", "standard": "nasa",
        "markdown_content": sections + "\n\n#### [SRS-CLEAN-001] book\nThe system shall book a court.\n",
        "requirements": [{"req_id": "SRS-CLEAN-001", "statement": "book a court", "thread_id": "T-1",
                          "kind": "functional", "priority": "must", "verification_method": "test",
                          "rationale": "players need it", "graph_node_ids": ["n1"], "source_rowids": [1],
                          "acceptance_criteria": [{"given": "logged in", "when": "pick a slot", "then": "booked"}]}],
        "rtm": [], "open_items": [], "generated_at": "2026-10-28T00:00:00Z",
    })
    return state.report_id


def test_review_approval_gate(report_dirs):
    import pytest as _pytest
    from app.services.report.review import ReviewError, approve, get_review_state, set_requirement_review
    from app.services.report.verify import run_verification
    rid = _clean_report()
    st = get_review_state(rid)
    assert st["review_status"] == "draft" and st["total"] == 1 and st["counts"]["pending"] == 1

    with _pytest.raises(ReviewError):  # no verification run yet
        approve(rid, 1)
    run_verification(rid, llm_client=None)
    with _pytest.raises(ReviewError):  # requirement not approved yet
        approve(rid, 1)

    reviewed = set_requirement_review(rid, "SRS-CLEAN-001", "approved", 1, comment="looks good")
    assert reviewed["review_status"] == "in_review" and reviewed["submitted_at"]  # first review submits the draft
    out = approve(rid, 1)
    assert out["review_status"] == "approved" and out["approved_version"] == 1


def test_review_resets_when_statement_changes(report_dirs):
    from app.services.report.review import approve, get_review_state, set_requirement_review
    from app.services.report.verify import run_verification
    rid = _clean_report()
    run_verification(rid, llm_client=None)
    set_requirement_review(rid, "SRS-CLEAN-001", "approved", 1)
    assert approve(rid, 1)["review_status"] == "approved"

    content = ReportManager.get_content(rid)
    content["requirements"][0]["statement"] = "book two courts at once"
    ReportManager.save_content(rid, content)

    st = get_review_state(rid)
    assert st["requirements"][0]["status"] == "pending"  # changed requirement goes back to pending
    assert st["review_status"] != "approved"  # the sign-off no longer holds


def test_version_history_keeps_a_legacy_baseline_after_a_new_save(report_dirs):
    from app.services.report.review import approve, get_review_state, set_requirement_review
    from app.services.report.verify import run_verification
    from app.services.report.versions import list_versions, save_edited_version
    from app.utils.json_store import read_json, write_json_atomic

    rid = _clean_report()
    run_verification(rid)
    set_requirement_review(rid, "SRS-CLEAN-001", "approved", 1)
    approve(rid, 1)
    assert list_versions(rid)[0]["is_baseline"] is True

    # An approval saved by an earlier release has only approved_version.
    path = os.path.join(ReportManager.report_dir(rid), "reviews.json")
    reviews = read_json(path)
    reviews.pop("baseline_versions")
    write_json_atomic(path, reviews)

    content = ReportManager.get_content(rid)
    markdown = content["markdown_content"].replace("book a court.", "cancel a booking.")
    save_edited_version(rid, markdown, 1)
    assert get_review_state(rid)["approved_version"] is None
    assert [(v["version"], v["is_baseline"]) for v in list_versions(rid)] == [(2, False), (1, True)]


def test_export_shows_draft_then_approved_signoff(report_dirs):
    from app.services.report.export import export_md
    from app.services.report.review import approve, set_requirement_review
    from app.services.report.verify import run_verification
    rid = _clean_report()
    assert "DRAFT" in export_md(rid).data.decode("utf-8")  # unapproved document is labelled a draft
    run_verification(rid, llm_client=None)
    set_requirement_review(rid, "SRS-CLEAN-001", "approved", 1)
    approve(rid, 1)
    text = export_md(rid).data.decode("utf-8")
    assert "APPROVED SRS" in text and "signed off" in text


def test_review_version_conflict(report_dirs):
    from app.services.report.review import ReviewConflict, set_requirement_review
    import pytest as _pytest
    rid = _clean_report()
    with _pytest.raises(ReviewConflict):
        set_requirement_review(rid, "SRS-CLEAN-001", "approved", 99)


# ---- Generator (mocked normalizer, no LLM) ----

class _FakeNormalizer:
    def __init__(self, llm_client=None, zep_client=None, graph_id=None):
        pass

    def normalize(self, sim_id):
        rs = _req_set()
        rs.simulation_id = sim_id
        return rs


@pytest.fixture()
def report_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))


def _finished_simulation() -> tuple[str, str]:
    project = ProjectManager.create_project(name="Court Booking")
    ProjectManager.save_project(project)
    sim = SimulationManager.create_simulation(project.project_id)
    sim.status = SimulationStatus.COMPLETED
    SimulationManager.save_simulation(sim)
    return sim.simulation_id, project.project_id


class _NoProseLLM:
    """Forces the deterministic prose: every narrative falls back to plain text."""

    def chat(self, *args, **kwargs):
        raise RuntimeError("no LLM in this test")


class _CountingNormalizer(_FakeNormalizer):
    calls = 0

    def normalize(self, sim_id):
        type(self).calls += 1
        return super().normalize(sim_id)


def test_every_standard_shares_one_normalized_requirement_set(report_dirs, monkeypatch):
    from app.services.report import generator as gen

    _CountingNormalizer.calls = 0
    monkeypatch.setattr(gen, "RequirementNormalizer", _CountingNormalizer)
    sim_id, project_id = _finished_simulation()
    nasa = ReportManager.create_report(sim_id, project_id, None, "nasa")
    ieee = ReportManager.create_report(sim_id, project_id, None, "ieee")

    first = gen.generate_and_save_report(nasa.report_id, llm_client=_NoProseLLM())
    again = gen.generate_and_save_report(nasa.report_id, llm_client=_NoProseLLM())
    other = gen.generate_and_save_report(ieee.report_id, llm_client=_NoProseLLM())

    assert _CountingNormalizer.calls == 1
    ids = [r["req_id"] for r in first["requirements"]]
    assert ids == [r["req_id"] for r in again["requirements"]] == [r["req_id"] for r in other["requirements"]]
    assert RunStore(SimulationManager.sim_dir(sim_id)).load_requirements() is not None


def test_generator_creates_an_llm_client_for_the_prose(report_dirs, monkeypatch):
    from app.services.report import generator as gen

    created = []

    class _FakeClient(_NoProseLLM):
        def __init__(self):
            created.append(self)

    monkeypatch.setattr(gen, "RequirementNormalizer", _FakeNormalizer)
    monkeypatch.setattr(gen, "LLMClient", _FakeClient)
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")

    gen.generate_and_save_report(state.report_id)

    assert len(created) == 1


def test_missing_llm_configuration_marks_the_report_failed(report_dirs, monkeypatch):
    from app.services.report import generator as gen

    def _unconfigured():
        raise ValueError("LLM_API_KEY is not configured")

    monkeypatch.setattr(gen, "LLMClient", _unconfigured)
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")

    with pytest.raises(ValueError):
        gen.generate_and_save_report(state.report_id)

    saved = ReportManager.get_state(state.report_id)
    assert saved.status is ReportStatus.FAILED and "LLM_API_KEY" in saved.error


def test_abandoned_compilation_is_marked_interrupted(report_dirs):
    from app.models.task_model import task_manager
    from app.services.report.versions import settle_interrupted

    sim_id, project_id = _finished_simulation()
    abandoned = ReportManager.create_report(sim_id, project_id, None, "nasa", "task_from_before_a_restart")
    active_task = task_manager.create("report_generate")
    running = ReportManager.create_report(sim_id, project_id, None, "ieee", active_task.task_id)

    settle_interrupted(abandoned.report_id)
    settle_interrupted(running.report_id)

    settled = ReportManager.get_state(abandoned.report_id)
    assert settled.status is ReportStatus.FAILED and "interrupted" in settled.error
    assert ReportManager.get_state(running.report_id).status is ReportStatus.GENERATING
    task_manager.complete(active_task.task_id, {})


def test_pdf_markup_is_cleaned_of_active_content():
    from app.services.report.export import _markdown_to_html

    document = _markdown_to_html(
        "# Title\n\n<script>fetch('http://localhost:5000')</script>\n\n<img src=x onerror=alert(1)>\n\n| A |\n|---|\n| 1 |\n",
        "<script>alert(2)</script>",
        [
            {"title": "<img src=x onerror=alert(3)>", "svg": "<svg viewBox='0 0 9 9' onload=alert(4)><script>alert(5)</script><rect width='9' height='9'/></svg>"},
            {"type": "sequence", "mermaid": "A -> B: <script>alert(6)</script>"},
        ],
    )

    assert "<script" not in document and "<img src=x onerror" not in document and "onload" not in document
    assert "&lt;script&gt;alert(2)" in document and "&lt;script&gt;alert(6)" in document
    assert "<table>" in document and "<rect" in document and "viewBox" in document


def test_generate_and_save_report_streams_document(report_dirs, monkeypatch):
    from app.services.report import generator as gen

    monkeypatch.setattr(gen, "RequirementNormalizer", _FakeNormalizer)
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")

    content = gen.generate_and_save_report(state.report_id, llm_client=_NoProseLLM())

    assert "[FR-001]" in content["markdown_content"]
    assert content["domain"] == "COURTB"
    assert [r["req_id"] for r in content["requirements"]] == ["FR-001", "NFR-001"]
    assert len(content["rtm"]) == 2 and content["sections"][0]["level"] == 1
    assert "_(ref FR-001)_" in content["markdown_content"]  # open items cite the SRS id, not REQ-1.1
    assert ReportManager.get_state(state.report_id).status is ReportStatus.COMPLETED


# ---- Report API ----

def _fake_generate(report_id, progress_callback=None, llm_client=None, zep_client=None):
    content = {"report_id": report_id, "markdown_content": "# SRS\n\n[SRS-X-001]", "sections": [],
               "requirements": [{"req_id": "SRS-X-001"}], "rtm": [], "open_items": []}
    ReportManager.save_content(report_id, content)
    state = ReportManager.get_state(report_id)
    state.status = ReportStatus.COMPLETED
    state.progress = 100
    ReportManager.save_state(state)
    return content


@pytest.fixture()
def report_client(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))
    monkeypatch.setattr("app.api.report_routes.generate_and_save_report", _fake_generate)
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as client:
        yield client


def _finished_sim_id() -> str:
    sim_id, _ = _finished_simulation()
    return sim_id


def test_generate_validates_simulation(report_client):
    assert report_client.post("/api/report/generate", json={}).status_code == 400
    assert report_client.post("/api/report/generate", json={"simulation_id": "sim_000000000000"}).status_code == 404


def test_generate_requires_finished_meeting(report_client):
    project = ProjectManager.create_project(name="Court")
    sim = SimulationManager.create_simulation(project.project_id)  # status created
    resp = report_client.post("/api/report/generate", json={"simulation_id": sim.simulation_id})
    assert resp.status_code == 409


def test_generate_rejects_unknown_standard(report_client):
    sim_id = _finished_sim_id()
    resp = report_client.post("/api/report/generate", json={"simulation_id": sim_id, "standard": "cobol"})
    assert resp.status_code == 400


def _wait_report_done(report_client, report_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = report_client.get(f"/api/report/{report_id}/realtime").get_json()["data"]
        if not data["is_generating"]:
            return data
        time.sleep(0.03)
    raise AssertionError("report did not finish in time")


def test_generate_then_realtime_and_fetch(report_client):
    sim_id = _finished_sim_id()
    resp = report_client.post("/api/report/generate", json={"simulation_id": sim_id, "standard": "ieee"})
    assert resp.status_code == 202
    report_id = resp.get_json()["data"]["report_id"]

    data = _wait_report_done(report_client, report_id)
    assert data["status"] == "completed"
    assert "[SRS-X-001]" in data["markdown_content"]

    # by-simulation resolves the latest report.
    by_sim = report_client.get(f"/api/report/by-simulation/{sim_id}").get_json()["data"]
    assert by_sim["report_id"] == report_id and by_sim["standard"] == "ieee"

    full = report_client.get(f"/api/report/{report_id}").get_json()["data"]
    assert full["status"] == "completed"
    assert full["requirements"][0]["req_id"] == "SRS-X-001"


def test_by_simulation_404_without_report(report_client):
    sim_id = _finished_sim_id()
    assert report_client.get(f"/api/report/by-simulation/{sim_id}").status_code == 404


# ---- diagram engine ----

@pytest.fixture
def diagram_renderer(monkeypatch):
    monkeypatch.setattr("app.services.report.diagrams._validate_source", lambda *_: None)

class _FakeDiagramLLM:
    model = "fake-diagram"

    def chat_json(self, messages, json_schema=None, schema_name="", max_tokens=None):
        source = "@startuml\nactor Player\n@enduml" if "PLANTUML" in messages[0]["content"] else "flowchart TB\nPlayer-->Book"
        return {"title": "Use Cases", "mermaid": source, "linked_req_ids": ["SRS-X-001", "bogus"]}


def _report_with_requirements() -> str:
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")
    state.status = ReportStatus.COMPLETED
    ReportManager.save_state(state)
    ReportManager.save_content(state.report_id, {
        "report_id": state.report_id,
        "title": "Court Booking SRS",
        "requirements": [
            {"req_id": "SRS-X-001", "kind": "functional", "statement": "book a court", "actors": ["Player"]},
            {"req_id": "SRS-X-002", "kind": "quality", "statement": "respond fast"},
        ],
    })
    return state.report_id


def test_generate_diagram_stores_mermaid_and_validates_links(report_dirs, diagram_renderer):
    from app.services.report.diagrams import generate_diagram

    report_id = _report_with_requirements()
    rec = generate_diagram(report_id, "use_case", llm_client=_FakeDiagramLLM())

    assert rec["type"] == "use_case" and rec["format"] == "plantuml"  # use-case is real UML
    assert rec["linked_req_ids"] == ["SRS-X-001"]  # 'bogus' dropped as not a real req id
    assert ReportManager.get_diagrams(report_id)[0]["diagram_id"] == rec["diagram_id"]


def test_generate_diagram_keeps_every_request_in_type_order(report_dirs, diagram_renderer):
    from app.services.report.diagrams import generate_diagram

    report_id = _report_with_requirements()
    generate_diagram(report_id, "use_case", llm_client=_FakeDiagramLLM())
    generate_diagram(report_id, "architecture", llm_client=_FakeDiagramLLM())
    generate_diagram(report_id, "use_case", llm_client=_FakeDiagramLLM())

    diagrams = ReportManager.get_diagrams(report_id)
    assert [d["type"] for d in diagrams] == ["use_case", "use_case", "architecture"]


@pytest.mark.parametrize(
    "source",
    [
        "@startuml left to right direction\nactor A\n@enduml",
        "@startuml\n\nleft to right direction\nactor A\n@enduml",
        "@startuml\ntop to bottom direction\nactor A\n@enduml",
        "@startuml\nactor A\n@enduml",
    ],
)
def test_use_case_direction_is_on_its_own_line(source):
    from app.services.report.diagrams import _left_to_right

    lines = [line for line in _left_to_right(source).split("\n") if line]
    assert lines == ["@startuml", "left to right direction", "actor A", "@enduml"]


def test_generate_diagram_stores_a_left_to_right_use_case(report_dirs, diagram_renderer):
    from app.services.report.diagrams import generate_diagram

    class _SameLineLLM(_FakeDiagramLLM):
        def chat_json(self, *a, **k):
            return {"title": "Use Cases", "mermaid": "@startuml left to right direction\nactor A\n@enduml", "linked_req_ids": []}

    record = generate_diagram(_report_with_requirements(), "use_case", llm_client=_SameLineLLM())
    assert record["mermaid"].startswith("@startuml\nleft to right direction\nactor A")


def test_delete_diagram_removes_only_that_diagram(report_dirs, diagram_renderer):
    from app.services.report.diagrams import generate_diagram

    report_id = _report_with_requirements()
    first = generate_diagram(report_id, "use_case", llm_client=_FakeDiagramLLM())
    second = generate_diagram(report_id, "use_case", llm_client=_FakeDiagramLLM())

    assert ReportManager.delete_diagram(report_id, first["diagram_id"]) is True
    assert [d["diagram_id"] for d in ReportManager.get_diagrams(report_id)] == [second["diagram_id"]]
    assert ReportManager.delete_diagram(report_id, first["diagram_id"]) is False


def test_delete_diagram_of_an_unknown_report_is_refused(report_dirs):
    assert ReportManager.delete_diagram("report_0123456789ab", "diag_000000000000") is False


def test_generate_diagram_reports_an_llm_failure(report_dirs):
    from app.services.report.diagrams import DiagramGenerationError, generate_diagram

    class _BrokenLLM:
        model = "broken"

        def chat_json(self, *a, **k):
            raise RuntimeError("down")

    report_id = _report_with_requirements()
    with pytest.raises(DiagramGenerationError):
        generate_diagram(report_id, "architecture", llm_client=_BrokenLLM())
    assert ReportManager.get_diagrams(report_id) == []


class _FakePlantumlLLM:
    model = "fake-puml"

    def chat_json(self, messages, json_schema=None, schema_name="", max_tokens=None):
        return {"title": "Model", "mermaid": "@startuml\nclass A\n@enduml", "linked_req_ids": ["SRS-X-001"]}


def test_every_diagram_type_has_a_spec():
    from app.services.report.diagrams import DIAGRAM_TYPES, _SPEC
    assert set(DIAGRAM_TYPES) == set(_SPEC)  # no type can be offered without authoring guidance


@pytest.mark.parametrize("dtype", ["class", "activity", "state", "component", "deployment", "er"])
def test_generate_software_design_diagram_types(report_dirs, diagram_renderer, dtype):
    from app.services.report.diagrams import generate_diagram
    rec = generate_diagram(_report_with_requirements(), dtype, llm_client=_FakePlantumlLLM())
    assert rec["type"] == dtype and rec["format"] == "plantuml"
    assert rec["mermaid"].startswith("@startuml")  # PlantUML source stored verbatim
    assert rec["linked_req_ids"] == ["SRS-X-001"]


def test_grounding_includes_data_for_structural_types():
    from app.services.report.diagrams import _grounding
    reqs = [{"req_id": "SRS-X-001", "kind": "data", "statement": "store bookings",
             "data_entities": ["Booking", "Court"], "interfaces": [{"name": "PaymentAPI"}]}]
    for dtype in ("class", "er", "component"):
        grounding = _grounding(reqs, dtype)
        assert "Booking" in grounding and "PaymentAPI" in grounding
    assert "Booking" not in _grounding(reqs, "use_case")  # use-case view ignores structural data


def _fake_gen_diagram(report_id, diagram_type, progress_callback=None, llm_client=None, *, expected_version=None):
    rec = {"diagram_id": "diag_000000000000", "report_id": report_id, "type": diagram_type,
           "title": "T", "mermaid": "flowchart LR\n A-->B", "linked_req_ids": [],
           "drawio_xml": "", "svg": "", "png": ""}
    ReportManager.save_diagrams(report_id, [rec])
    return rec


def test_diagram_api_generate_status_and_list(report_client, monkeypatch):
    monkeypatch.setattr("app.api.report_routes.generate_and_save_diagram", _fake_gen_diagram)
    report_id = _report_with_requirements()

    assert report_client.post(f"/api/report/{report_id}/diagrams/generate", json={"type": "nope"}).status_code == 400

    resp = report_client.post(f"/api/report/{report_id}/diagrams/generate", json={"type": "use_case"})
    assert resp.status_code == 202
    task_id = resp.get_json()["data"]["task_id"]

    deadline = time.time() + 5.0
    while time.time() < deadline:
        st = report_client.post(f"/api/report/{report_id}/diagrams/generate/status", json={"task_id": task_id})
        if st.get_json()["data"]["status"] in ("completed", "failed"):
            break
        time.sleep(0.03)
    assert st.get_json()["data"]["status"] == "completed"

    diagrams = report_client.get(f"/api/report/{report_id}/diagrams").get_json()["data"]
    assert len(diagrams) == 1 and diagrams[0]["type"] == "use_case"


def test_diagram_api_409_without_requirements(report_client):
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")  # no content yet
    resp = report_client.post(f"/api/report/{state.report_id}/diagrams/generate", json={"type": "use_case"})
    assert resp.status_code == 409


def test_update_diagram_saves_drawio_and_svg(report_client):
    report_id = _report_with_requirements()
    ReportManager.save_diagrams(report_id, [{"diagram_id": "diag_000000000000", "type": "use_case",
                                             "mermaid": "flowchart LR\n A-->B", "drawio_xml": "", "svg": ""}])

    resp = report_client.put(f"/api/report/{report_id}/diagrams/diag_000000000000",
                             json={"drawio_xml": "<mxGraphModel/>", "svg": "<svg/>"})
    assert resp.status_code == 200
    updated = resp.get_json()["data"]
    assert updated["drawio_xml"] == "<mxGraphModel/>" and updated["svg"] == "<svg/>"
    assert ReportManager.get_diagrams(report_id)[0]["svg"] == "<svg/>"

    missing = report_client.put(f"/api/report/{report_id}/diagrams/diag_zzzzzzzzzzzz", json={"svg": "x"})
    assert missing.status_code == 404


# ---- export ----

def _completed_report_with_content() -> str:
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")
    state.status = ReportStatus.COMPLETED
    ReportManager.save_state(state)
    ReportManager.save_content(state.report_id, {
        "report_id": state.report_id,
        "title": "Court Booking SRS",
        "domain": "COURTB",
        "markdown_content": "# Court Booking SRS\n\n## 1. Introduction\n\nThe system books courts.\n\n"
                            "## 2. Requirements\n\n#### [SRS-COURTB-001] book a court\nThe system **SHALL** book a court.\n\n"
                            "| Requirement | Method |\n|---|---|\n| [SRS-COURTB-001] | Test |\n",
        "requirements": [{"req_id": "SRS-COURTB-001", "kind": "functional", "statement": "book a court"}],
        "rtm": [{"req_id": "SRS-COURTB-001", "graph_node_ids": [], "source_rowids": []}],
        "open_items": [],
        "generated_at": "2026-10-28T00:00:00Z",
    })
    ReportManager.save_diagrams(state.report_id, [{
        "diagram_id": "diag_000000000000", "type": "use_case", "title": "Use Cases",
        "mermaid": "flowchart LR\n Player-->Book", "drawio_xml": "<mxGraphModel/>", "svg": "", "png": "",
        "linked_req_ids": ["SRS-COURTB-001"],
    }])
    return state.report_id


def test_export_md_includes_requirements_and_diagrams(report_dirs):
    from app.services.report.export import export_md

    res = export_md(_completed_report_with_content())
    text = res.data.decode("utf-8")
    assert res.filename.endswith(".md")
    assert "[SRS-COURTB-001]" in text and "## Design Diagrams" in text and "flowchart LR" in text


def test_export_docx_is_a_valid_office_file(report_dirs):
    from app.services.report.export import export_docx

    res = export_docx(_completed_report_with_content())
    assert res.filename.endswith(".docx") and res.data[:2] == b"PK" and len(res.data) > 1000

    import io
    from docx import Document

    doc = Document(io.BytesIO(res.data))
    xml = doc.element.xml
    assert 'TOC \\o' in xml and "w:tblHeader" in xml and "updateFields" not in doc.settings.element.xml
    texts = [p.text for p in doc.paragraphs]
    assert texts.count("Court Booking SRS") == 1  # cover only, body H1 skipped
    assert texts.count("2. Requirements") == 2  # prefilled TOC entry plus the heading itself


def test_markdown_to_docx_renders_inline_marks_lists_and_code():
    from docx import Document
    from app.services.report.export import _markdown_to_docx

    doc = Document()
    _markdown_to_docx(doc, "Use *must* and `api_key` for snake_case_name, see [docs](http://x).\n\n"
                           "1. first\n2) second\n\n```\nGET /a\n# not a heading\n```\nafter")
    first = doc.paragraphs[0]
    assert first.text == "Use must and api_key for snake_case_name, see docs."
    assert [r.text for r in first.runs if r.italic] == ["must"]
    assert [r.text for r in first.runs if r.font.name == "Consolas"] == ["api_key"]
    texts = [p.text for p in doc.paragraphs]
    assert texts[1:3] == ["1. first", "2) second"]
    assert "GET /a\n# not a heading" in texts[3] and texts[4] == "after"
    assert not any(p.style.name.startswith("Heading") for p in doc.paragraphs)


def test_export_zip_bundles_md_docx_and_manifest(report_dirs):
    import io
    import json
    import zipfile
    from app.services.report.export import export_zip

    res = export_zip(_completed_report_with_content())
    with zipfile.ZipFile(io.BytesIO(res.data)) as zf:
        names = zf.namelist()
        assert "srs.md" in names and "srs.docx" in names and "manifest.json" in names
        assert "diagrams/use_case.drawio" in names and "diagrams/use_case.mmd" in names
        assert b".svg, .png" in zf.read("diagrams/use_case.MISSING.txt")
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["standard"] == "nasa" and manifest["version"] == 1


def test_export_zip_gives_each_diagram_four_files(report_dirs, monkeypatch):
    import base64
    import io
    import json
    import zipfile
    from app.services.report import export
    from app.services.report.export import export_zip

    monkeypatch.setattr(export, "_render_pdf", lambda document: b"%PDF")  # no Chromium needed

    rid = _completed_report_with_content()
    png = "data:image/png;base64," + base64.b64encode(b"png-bytes").decode()
    common = {"title": "Use Cases", "type": "use_case", "linked_req_ids": []}
    ReportManager.save_diagrams(rid, [
        {**common, "diagram_id": "diag_000000000001", "format": "plantuml", "mermaid": "@startuml\n@enduml",
         "drawio_xml": "<mxfile/>", "svg": "<svg/>", "png": png},
        {**common, "diagram_id": "diag_000000000002", "format": "plantuml", "mermaid": "@startuml\nactor A\n@enduml",
         "drawio_xml": "<mxfile/>", "svg": "<svg/>", "png": png},
    ])

    with zipfile.ZipFile(io.BytesIO(export_zip(rid).data)) as zf:
        names = set(zf.namelist())
        expected = {f"diagrams/{stem}.{ext}" for stem in ("use_case", "use_case_2") for ext in ("svg", "png", "drawio", "plantuml")}
        assert expected <= names
        assert not [name for name in names if "MISSING" in name or name.endswith(".puml")]
        assert zf.read("diagrams/use_case.png") == b"png-bytes"
        assert zf.read("diagrams/use_case_2.plantuml") == b"@startuml\nactor A\n@enduml"
        assert expected <= set(json.loads(zf.read("manifest.json"))["files"])


def test_export_drawio_single_and_bundle(report_dirs):
    import io
    import zipfile
    from app.services.report.export import export_drawio

    rid = _completed_report_with_content()
    one = export_drawio(rid, diagram_id="diag_000000000000")
    assert one.filename.endswith(".drawio") and b"mxGraphModel" in one.data

    ReportManager.save_diagrams(rid, [
        {"diagram_id": "diag_000000000001", "type": "use_case", "drawio_xml": "<mxfile/>"},
        {"diagram_id": "diag_000000000002", "type": "sequence", "drawio_xml": ""},
    ])
    allz = export_drawio(rid)
    assert allz.filename.endswith(".zip")
    with zipfile.ZipFile(io.BytesIO(allz.data)) as zf:
        assert set(zf.namelist()) == {"use_case.drawio", "sequence.MISSING.txt"}


def test_export_drawio_refuses_a_diagram_that_was_never_converted(report_dirs):
    from app.services.report.export import ExportUnavailable, export_drawio

    rid = _completed_report_with_content()
    ReportManager.save_diagrams(rid, [{"diagram_id": "diag_000000000001", "type": "use_case", "mermaid": "x", "drawio_xml": ""}])
    with pytest.raises(ExportUnavailable):
        export_drawio(rid, diagram_id="diag_000000000001")
    with pytest.raises(ExportUnavailable):
        export_drawio(rid)


def test_export_unsupported_and_generating(report_dirs):
    from app.services.report.export import export_report, ExportError

    rid = _completed_report_with_content()
    with pytest.raises(ExportError, match="Unsupported"):
        export_report(rid, "xml")

    sim_id, project_id = _finished_simulation()
    gen = ReportManager.create_report(sim_id, project_id, None, "nasa")  # status generating, no content
    with pytest.raises(ExportError, match="compil"):
        export_report(gen.report_id, "md")


def test_report_rtm_lists_the_diagrams_linked_to_each_requirement(report_client):
    rid = _completed_report_with_content()
    rtm = report_client.get(f"/api/report/{rid}").get_json()["data"]["rtm"]
    assert rtm[0]["diagram_ids"] == ["diag_000000000000"]

def test_export_route_md_and_errors(report_client):
    rid = _completed_report_with_content()
    resp = report_client.get(f"/api/report/{rid}/export?format=md")
    assert resp.status_code == 200
    assert "attachment" in resp.headers.get("Content-Disposition", "")
    assert b"[SRS-COURTB-001]" in resp.data

    # Unknown version -> 404; PDF -> 200 if Chromium present else 501.
    assert report_client.get(f"/api/report/{rid}/export?format=md&version=99").status_code == 404
    assert report_client.get(f"/api/report/{rid}/export?format=pdf").status_code in (200, 501)


# ---- Saved versions ----

def test_outline_from_markdown_keeps_known_anchors_and_skips_fences():
    from app.services.report.generator import outline_from_markdown

    md = "# SRS\n\n## 1. Intro\n\n### Scope\n\n```\n## not a heading\n```\n\n## New Chapter\n"
    toc = outline_from_markdown(md, [{"title": "1. Intro", "anchor": "introduction"}])
    assert [(e["title"], e["anchor"]) for e in toc] == [("1. Intro", "introduction"), ("New Chapter", "new-chapter")]
    assert toc[0]["children"] == [{"title": "Scope", "anchor": "scope", "level": 2}]


def test_save_edited_version_snapshots_previous_and_bumps_version(report_dirs):
    from app.services.report.versions import get_version, list_versions, save_edited_version

    rid = _completed_report_with_content()
    original = ReportManager.get_content(rid)["markdown_content"]

    saved = save_edited_version(rid, original + "\n\n## Added\n", base_version=1)

    assert saved["version"] == 2 and saved["source"] == "edited"
    assert saved["sections"][-1]["title"] == "Added"
    assert ReportManager.get_state(rid).version == 2
    assert get_version(rid, 1)["markdown_content"] == original
    assert get_version(rid, 2)["markdown_content"].endswith("## Added\n")
    assert get_version(rid, 9) is None
    assert [(v["version"], v["is_current"], v["source"]) for v in list_versions(rid)] == [
        (2, True, "edited"), (1, False, "compiled"),
    ]


def test_save_edited_version_rejects_stale_base_and_ignores_unchanged_text(report_dirs):
    from app.services.report.versions import VersionConflict, save_edited_version

    rid = _completed_report_with_content()
    save_edited_version(rid, "# v2", base_version=1)

    with pytest.raises(VersionConflict) as conflict:
        save_edited_version(rid, "# stale", base_version=1)
    assert conflict.value.current_version == 2

    again = save_edited_version(rid, "# v2", base_version=2)
    assert again["version"] == 2 and ReportManager.list_version_snapshots(rid) == [1]


def test_save_edited_version_refuses_while_compiling_and_bad_input(report_dirs):
    from app.services.report.versions import ReportNotEditable, ReportNotFound, save_edited_version

    sim_id, project_id = _finished_simulation()
    compiling = ReportManager.create_report(sim_id, project_id, None, "nasa")
    with pytest.raises(ReportNotEditable):
        save_edited_version(compiling.report_id, "# x", base_version=1)
    with pytest.raises(ReportNotFound):
        save_edited_version("report_000000000000", "# x", base_version=1)
    with pytest.raises(ValueError):
        save_edited_version(_completed_report_with_content(), None, base_version=1)


def test_export_reads_a_saved_version(report_dirs):
    from app.services.report.export import export_md
    from app.services.report.versions import save_edited_version

    rid = _completed_report_with_content()
    save_edited_version(rid, "# Edited SRS\n\n[SRS-COURTB-001] edited", base_version=1)

    assert "edited" in export_md(rid).data.decode("utf-8")
    assert "edited" not in export_md(rid, version=1).data.decode("utf-8")


# ---- One report per standard ----

def test_reports_live_in_the_simulation_folder_one_per_standard(report_dirs):
    sim_id, project_id = _finished_simulation()
    nasa = ReportManager.create_report(sim_id, project_id, None, "nasa")
    ieee = ReportManager.create_report(sim_id, project_id, None, "ieee")
    ReportManager.save_state(nasa)  # most recently active

    assert ReportManager.report_dir(nasa.report_id) == os.path.join(Config.UPLOAD_FOLDER, "reports", sim_id, "nasa")
    # Compare as a set: both standards must be listed, but same-second updated_at can tie their order.
    assert {s.report_id for s in ReportManager.list_by_simulation(sim_id)} == {nasa.report_id, ieee.report_id}
    assert ReportManager.by_simulation(sim_id, "ieee").report_id == ieee.report_id
    assert ReportManager.by_simulation(sim_id, "agile") is None
    with pytest.raises(ValueError, match="already exists"):
        ReportManager.create_report(sim_id, project_id, None, "nasa")


def test_report_lookup_survives_a_lost_index(report_dirs):
    rid = _completed_report_with_content()
    os.remove(os.path.join(Config.UPLOAD_FOLDER, "reports", "index.json"))

    assert ReportManager.get_state(rid).report_id == rid
    assert ReportManager.get_content(rid)["title"] == "Court Booking SRS"
    assert ReportManager.get_state("report_ffffffffffff") is None


def test_version_snapshots_are_padded_and_indexed(report_dirs):
    from app.services.report.versions import save_edited_version

    rid = _completed_report_with_content()
    save_edited_version(rid, "# v2", base_version=1)
    save_edited_version(rid, "# v3", base_version=2)

    versions_dir = os.path.join(ReportManager.report_dir(rid), "versions")
    assert sorted(os.listdir(versions_dir)) == ["0001.json", "0002.json", "index.json"]
    assert [(e["version"], e["source"]) for e in ReportManager.version_index(rid)] == [(1, "compiled"), (2, "edited")]


def test_begin_recompile_keeps_history_and_diagrams(report_dirs):
    from app.services.report.versions import begin_recompile, get_version, list_versions, save_edited_version

    rid = _completed_report_with_content()
    save_edited_version(rid, "# Edited by hand", base_version=1)

    state = begin_recompile(rid)

    assert state.status is ReportStatus.GENERATING and state.version == 3 and state.progress == 0
    assert ReportManager.get_content(rid)["markdown_content"] == ""
    assert get_version(rid, 2)["markdown_content"] == "# Edited by hand"
    assert [v["version"] for v in list_versions(rid)] == [3, 2, 1]
    assert ReportManager.get_diagrams(rid)[0]["diagram_id"] == "diag_000000000000"


def test_begin_recompile_of_an_empty_report_does_not_add_a_version(report_dirs):
    from app.services.report.versions import begin_recompile

    sim_id, project_id = _finished_simulation()
    failed = ReportManager.create_report(sim_id, project_id, None, "nasa")
    failed.status = ReportStatus.FAILED
    ReportManager.save_state(failed)

    state = begin_recompile(failed.report_id)
    assert state.version == 1 and ReportManager.list_version_snapshots(failed.report_id) == []


# ---- SRS rendering fixes (bugs 1-6) ----

from app.services.report.identifiers import derive_domain  # noqa: E402
from app.services.report.templates.base import (  # noqa: E402
    clean_product_summary,
    curated_glossary,
    render_requirement,
    requirement_line,
    rtm_table,
    srs_requirements,
    without_elicitation,
    _short_title,
)


def test_requirement_line_no_double_shall_across_languages():
    """A Vietnamese statement is rendered verbatim; an English one gets a single SHALL lead-in."""
    vi = requirement_line("Hệ thống phải gửi thông báo nhắc lịch", "vi")
    assert vi == "Hệ thống phải gửi thông báo nhắc lịch" and "SHALL" not in vi
    en = requirement_line("allow a patient to book an appointment", "en")
    assert en.count("SHALL") == 1 and en.startswith("The system")
    assert requirement_line("The system shall log every change", "en") == "The system shall log every change"


def test_short_title_has_no_ellipsis():
    title = _short_title(
        "The system shall provide a web and mobile interface that lets patients view available slots and book"
    )
    assert "…" not in title and len(title) <= 81


def test_derive_domain_from_brief():
    assert derive_domain("Unnamed Project", "Build MediTrack, a clinic platform") == "MEDITR"
    assert derive_domain("Court Booking App", "") == "COURTB"
    assert derive_domain("", "") == "SYS"


def test_derive_domain_ignores_generic_words_and_accents():
    assert derive_domain("Unnamed Project", "Build the platform for clinics") == "SYS"
    assert derive_domain("Unnamed Project", "Build a Platform for clinics") == "SYS"
    assert derive_domain("Đặt sân", "") == "DATSAN"


def test_document_language_is_not_flipped_by_one_accented_word():
    statements = ["The system shall list every café near the user."]
    assert detect_document_language("", statements) == "en"
    assert detect_document_language("", ["Hệ thống phải hiển thị mọi sân gần người dùng."]) == "vi"


def test_project_language_follows_the_uploaded_documents_not_the_brief():
    from app.utils.language import project_language

    english_doc = (
        "Players in Hà Nội and Đà Nẵng want to find a badminton court near them and book it online. "
        "Court owners such as Nguyễn Văn Hùng set the opening hours and the price of each court."
    )
    # A short Vietnamese brief does not override an English document, nor do Vietnamese names in it.
    assert project_language(english_doc, "ứng dụng đặt sân cầu lông") == "en"
    assert project_language("Người chơi muốn tìm sân cầu lông gần nhà và đặt sân trực tuyến.", "court booking") == "vi"
    # Without documents the brief decides; with neither the default is English.
    assert project_language("", "ứng dụng đặt sân cầu lông") == "vi"
    assert project_language("", "") == "en"


def test_saved_requirements_in_another_language_are_normalized_again(report_dirs, monkeypatch):
    from app.services.report import generator as gen

    _CountingNormalizer.calls = 0
    monkeypatch.setattr(gen, "RequirementNormalizer", _CountingNormalizer)
    sim_id, _ = _finished_simulation()
    store = RunStore(SimulationManager.sim_dir(sim_id))
    saved = _req_set().to_dict()
    saved["stats"] = {"language": "vi"}
    store.save_requirements(saved)

    gen._meeting_requirements(sim_id, None, None, None, "vi")
    assert _CountingNormalizer.calls == 0
    gen._meeting_requirements(sim_id, None, None, None, "en")
    assert _CountingNormalizer.calls == 1


def test_an_english_set_with_untranslated_vietnamese_is_redone_once(report_dirs, monkeypatch):
    from app.services.report import generator as gen
    from app.services.requirements.normalizer import LANGUAGE_RULE

    _CountingNormalizer.calls = 0
    monkeypatch.setattr(gen, "RequirementNormalizer", _CountingNormalizer)
    sim_id, _ = _finished_simulation()
    store = RunStore(SimulationManager.sim_dir(sim_id))
    mixed = _req_set()
    mixed.items[0].statement = "display message “Không tìm thấy sân phù hợp” when no courts match"
    mixed.stats = {"language": "en"}
    store.save_requirements(mixed.to_dict())

    gen._meeting_requirements(sim_id, None, None, None, "en")
    assert _CountingNormalizer.calls == 1
    # Written under the translate rule: kept even if the model left a literal untranslated.
    mixed.stats = {"language": "en", "language_rule": LANGUAGE_RULE}
    store.save_requirements(mixed.to_dict())
    gen._meeting_requirements(sim_id, None, None, None, "en")
    assert _CountingNormalizer.calls == 1


def test_export_errors_have_their_own_types():
    assert issubclass(ExportNotReady, ExportError) and issubclass(ExportFormatError, ExportError)


def test_curated_glossary_drops_person_names():
    project = {
        "stakeholders": [{"name": "Maya Patel", "role": "Customer"}],
        "glossary": [
            {"name": "Dr. Maya Patel", "summary": "the clinic owner"},
            {"name": "Sofia García, RN", "summary": "domain expert"},
            {"name": "Appointment", "summary": "a scheduled visit"},
        ],
    }
    out = "\n".join(curated_glossary(project))
    assert "Appointment" in out and "Maya Patel" not in out and "Sofia" not in out


def test_glossary_keeps_only_definitions_not_who_raised_the_term():
    project = {
        "stakeholders": [{"name": "Emily Turner", "role": "BA"}, {"name": "Nguyễn Văn Hùng", "role": "Customer"}],
        "glossary": [
            {"name": "price filter", "summary": "Emily Turner (BA) asked Nguyễn Văn Hùng (Customer) to specify the range."},
            {"name": "giao diện người chơi", "summary": "Nguyễn Văn Hùng confirmed requirement #8 on 2026-11-14."},
            {"name": "Discount Service", "summary": "An external pricing API. For requirement #5, the app calls it."},
            {"name": "Sân", "summary": "Sân cầu lông cho thuê. Người chơi đặt tối đa ba lần."},
            {"name": "yêu cầu #3", "summary": "Main flow: the player pays."},
            {"name": "sync", "summary": "Keeps calendars aligned. He also asked about latency."},
        ],
    }
    out = "\n".join(curated_glossary(project))
    assert "price filter" not in out and "giao diện người chơi" not in out and "#3" not in out
    assert "- **sync:** Keeps calendars aligned." in out
    assert "- **Discount Service:** An external pricing API." in out
    assert "ba lần" in out  # the Vietnamese word "ba" is not the BA role


def test_glossary_keeps_to_the_srs_language():
    project = {"glossary": [
        {"name": "Cơ sở dữ liệu sân", "summary": "The court database is queried by the search flow."},
        {"name": "price management", "summary": 'Errors include "Mức giảm vượt giới hạn" for big discounts.'},
        {"name": "court database", "summary": "Under the updated round 24 specification, results are paged. It stores courts."},
        {"name": "Google Maps API", "summary": "Dịch vụ bản đồ dùng để tìm sân gần người chơi."},
    ]}
    en = "\n".join(curated_glossary(project, lang="en"))
    assert "Cơ sở dữ liệu sân" not in en and "price management" not in en
    assert "- **court database:** It stores courts." in en
    # English technical names stay in a Vietnamese SRS; only definitions in another language go.
    vi = "\n".join(curated_glossary(project, lang="vi"))
    assert "Google Maps API" in vi and "court database" not in vi


def test_srs_text_drops_participants_and_meeting_traces():
    names = ["Emily Turner"]
    text = "- Players book courts. Emily Turner asked about refunds.\nAs discussed in the meeting, it is fast."
    assert without_elicitation(text, names) == "- Players book courts."
    reqs = srs_requirements(
        [{"req_id": "FR-001", "actors": ["Emily Turner", "Player"], "rationale": "Players hate calling. Raised in thread #3.",
          "constraints": [{"text": "Refund rules as described in #14."}, {"text": "Max 3 retries."}]}],
        names,
    )
    assert reqs[0]["actors"] == ["Player"] and reqs[0]["rationale"] == "Players hate calling."
    assert [c["text"] for c in reqs[0]["constraints"]] == ["Max 3 retries."]


def test_rtm_shows_category_priority_and_verification_not_meeting_or_graph():
    table = rtm_table(_ctx())
    assert "| Requirement | Category | Priority | Verification Method |" in table
    assert "| [NFR-001] | Quality & Performance Requirements | Major (Should) | Test |" in table
    assert "T-1" not in table and "#10" not in table and "Graph" not in table


def test_clean_product_summary_strips_meta():
    cleaned = clean_product_summary(
        "Build MediTrack, a clinic platform. Simulate a requirements workshop with a Customer and a BA. "
        "The ontology captures the core actors."
    )
    assert "MediTrack" in cleaned
    assert "workshop" not in cleaned.lower() and "ontology" not in cleaned.lower()


def test_vietnamese_labels_in_rendered_requirement():
    req = {
        "req_id": "SRS-X-001", "statement": "Hệ thống phải đặt lịch", "kind": "functional",
        "priority": "must", "verification_method": "test", "rationale": "người dùng cần",
        "thread_id": "T-1", "graph_node_ids": [],
    }
    md = render_requirement(req, lang="vi")
    # Lean block: the Vietnamese rationale label and the must-have tag render in Vietnamese.
    assert "Lý do" in md and "Bắt buộc" in md
    assert "Rationale" not in md and "Critical" not in md


def test_quoted_text_is_not_split_into_clauses():
    from app.services.report.verify import _is_compound
    assert not _is_compound('The reminder wording must be exactly: "Your deposit restriction begins tomorrow. '
                            'Please pay the full amount for any bookings."')
    assert not _is_compound("show “Booking saved. You must pay within 24 h.” after booking")
    assert _is_compound('show "Saved." and the system must email the receipt; it shall also log it')


def test_compound_needs_two_obligations_not_just_an_and():
    from app.services.report.verify import _is_compound
    # One obligation with several effects, or a range, is one requirement.
    assert not _is_compound("Slot phải là giờ nguyên, tối thiểu 1 giờ và tối đa 4 giờ")
    assert not _is_compound("Khi thanh toán thành công, hệ thống xác nhận đặt, tạo QR code và gửi tin xác nhận qua SMS")
    assert not _is_compound("The system must confirm the order and send a receipt to the buyer")
    # Two obligations joined by and/và, or in two sentences, are two requirements.
    assert _is_compound("Hệ thống phải lưu lịch sử giao dịch và phải gửi báo cáo hằng tuần cho quản trị viên")
    assert _is_compound("The clinic must keep records for five years. Staff shall review them every month")
    assert _is_compound("Users must verify their email and admins should approve every new account")


def test_split_off_attribute_blocks_fold_back_into_their_requirement():
    from app.services.report.requirements_sync import fold_attribute_blocks, sync_requirements
    md = (
        "## 3. Requirements\n\n"
        "#### [FR-010] Lock the account after failed logins\n"
        "The system shall lock the account after five failed logins.\n"
        "- **Priority:** Critical (Must) · **Verification:** Test · **Kind:** functional\n"
        "- **Traceability:** thread T-2\n\n"
        "#### [FR-011] Rationale for locking the account\n"
        "Stops password guessing.\n\n"
        "#### [FR-012] Acceptance criteria for account lock\n"
        "*Given* four failed logins *When* a fifth fails *Then* the account is locked.\n\n"
        "#### [FR-013] Constraint: lock the account after failed logins\n"
        "The system shall lock the account after five failed logins.\n\n"
        "#### [FR-014] Send a weekly digest email\n"
        "The system shall send a weekly digest email.\n"
    )
    out = fold_attribute_blocks(md)
    records = sync_requirements(out, [], "X")
    assert [r["req_id"] for r in records] == ["FR-010", "FR-014"]
    lock = records[0]
    assert lock["rationale"] == "Stops password guessing."
    assert lock["acceptance_criteria"][0]["then"] == "the account is locked."
    assert out.count("lock the account after five failed logins") == 1  # restated constraint is dropped
    assert out.index("**Acceptance criteria:**") < out.index("**Traceability:**")


def test_folding_reads_vietnamese_labels():
    from app.services.report.requirements_sync import fold_attribute_blocks, sync_requirements
    md = (
        "#### [FR-001] Gửi email xác nhận đặt sân\n"
        "Hệ thống phải gửi email xác nhận đặt sân.\n\n"
        "#### [FR-002] Tiêu chí chấp nhận cho email xác nhận đặt sân\n"
        "- *Khi* đặt sân thành công *Lúc* thanh toán xong *Thì* email được gửi.\n"
    )
    records = sync_requirements(fold_attribute_blocks(md), [], "X")
    assert [r["req_id"] for r in records] == ["FR-001"]
    assert records[0]["acceptance_criteria"][0]["then"] == "email được gửi."


def test_genuine_requirements_that_start_with_an_attribute_word_stay():
    from app.services.report.requirements_sync import fold_attribute_blocks
    md = (
        "#### [FR-001] Book a court\nThe system shall let a player book a court.\n\n"
        "#### [CON-001] Constraint: customer data stays in the EU\nAll customer data shall be stored in the EU.\n\n"
        "## 4. Other\n\n"
        "#### [FR-002] Rationale for booking a court\nA block in another chapter is not folded.\n"
    )
    assert fold_attribute_blocks(md) == md


def test_acceptance_criteria_without_a_when_part_are_read_and_rendered():
    from app.services.report.requirements_sync import sync_requirements
    from app.services.report.templates.base import _acceptance_md
    md = (
        "#### [FR-001] Giữ slot khi thanh toán\n"
        "Hệ thống phải giữ slot trong 10 phút.\n"
        "- **Tiêu chí chấp nhận:**\n"
        "  - *Khi* người dùng chọn thanh toán *Thì* hệ thống giữ slot 10 phút\n"
        "  - *Khi* đã chọn sân *Lúc* nhấn Tiếp *Thì* màn hình xác nhận hiện ra\n"
    )
    criteria = sync_requirements(md, [], "X")[0]["acceptance_criteria"]
    assert criteria[0] == {"given": "người dùng chọn thanh toán", "when": "", "then": "hệ thống giữ slot 10 phút"}
    assert criteria[1]["when"] == "nhấn Tiếp"
    rendered = _acceptance_md({"acceptance_criteria": criteria}, "vi")
    assert "*Khi* người dùng chọn thanh toán *Thì* hệ thống giữ slot 10 phút" in rendered
    assert "*Lúc* nhấn Tiếp" in rendered


def test_acceptance_criteria_added_to_an_existing_requirement_are_synced():
    from app.services.report.requirements_sync import sync_requirements
    stored = [{"req_id": "FR-001", "statement": "giữ slot", "kind": "functional",
               "acceptance_criteria": [{"given": "a", "when": "b", "then": "c", "source_rowids": [7]}]}]
    md = (
        "#### [FR-001] Giữ slot\n"
        "Hệ thống phải giữ slot.\n"
        "- **Tiêu chí chấp nhận:**\n"
        "  - *Khi* a *Lúc* b *Thì* c\n"
        "  - *Khi* người dùng chọn thanh toán *Thì* hệ thống giữ slot 10 phút\n"
    )
    criteria = sync_requirements(md, stored, "X")[0]["acceptance_criteria"]
    assert criteria[0]["source_rowids"] == [7]  # an unchanged criterion keeps its stored record
    assert criteria[1]["then"] == "hệ thống giữ slot 10 phút"
    # Removing the acceptance block removes the stored criteria.
    assert sync_requirements("#### [FR-001] Giữ slot\nHệ thống phải giữ slot.\n", stored, "X")[0]["acceptance_criteria"] == []


class _RelinkingNormalizer(_FakeNormalizer):
    relinked = 0

    def relink(self, req_set, graph_id):
        type(self).relinked += 1
        for item in req_set.items:
            item.graph_node_ids = ["fresh-node"]
        req_set.stats = {**req_set.stats, "graph_link_method": "llm-confirmed-v1"}
        return req_set


def test_compiling_relinks_a_set_saved_by_an_older_link_method_once(report_dirs, monkeypatch):
    """A recompile refreshes only the graph links of the saved set; ids stay, and it happens once."""
    from app.services.report import generator as gen
    import app.utils.zep_client as zep_module

    _RelinkingNormalizer.relinked = 0
    monkeypatch.setattr(gen, "RequirementNormalizer", _RelinkingNormalizer)
    monkeypatch.setattr(zep_module, "get_zep_client", lambda: object())
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, "graph_1", "nasa")

    first = gen.generate_and_save_report(state.report_id, llm_client=_NoProseLLM())  # normalizes and links
    store = RunStore(SimulationManager.sim_dir(sim_id))
    saved = store.load_requirements()
    saved["stats"].pop("graph_link_method", None)  # as if linked before the LLM-confirmed method
    store.save_requirements(saved)

    again = gen.generate_and_save_report(state.report_id, llm_client=_NoProseLLM())
    third = gen.generate_and_save_report(state.report_id, llm_client=_NoProseLLM())

    assert _RelinkingNormalizer.relinked == 1
    assert [r["req_id"] for r in again["requirements"]] == [r["req_id"] for r in first["requirements"]]
    assert all(r["graph_node_ids"] == ["fresh-node"] for r in again["requirements"])


def test_verify_discloses_failed_and_skipped_pair_classifications(monkeypatch):
    from app.services.report import verify

    class Unavailable:
        def chat(self, *args, **kwargs):
            raise ConnectionError("provider unavailable")

    reqs = [{"req_id": f"FR-{i:03}", "statement": f"Requirement {i}"} for i in range(14)]
    monkeypatch.setattr(verify, "similar_pairs", lambda *_a, **_k: [(0, i, 0.99) for i in range(1, 14)])
    coverage = {}
    findings = verify._duplicate_findings(reqs, Unavailable(), coverage)

    assert coverage == {"status": "partial", "candidates": 13, "classified": 0, "inconclusive": 12, "skipped": 1}
    assert {f["code"] for f in findings} == {"pair_check_incomplete", "possible_duplicate"}


def test_verify_structure_ignores_headings_in_code_and_rejects_empty_chapters():
    from app.services.report.templates import get_template
    from app.services.report.verify import _structure_findings

    titles = [section.title for section in get_template("nasa").sections()]
    fake = "  ~~~\n" + "\n".join(f"## {title}" for title in titles) + "\n  ~~~"
    assert len(_structure_findings(fake, "nasa")) == len(titles)
    real = "\n\n".join(f"## {title}\n\nBody text." for title in titles[1:])
    findings = _structure_findings(f"## {titles[0]}\n\n{real}", "nasa")
    assert [f["section"] for f in findings] == titles[:1]


@pytest.mark.parametrize("standard", ["ieee", "nasa", "agile"])
def test_vietnamese_chapter_titles_keep_english_anchors_and_pass_structure_check(standard):
    from app.services.report.templates.base import slug
    from app.services.report.verify import _structure_findings

    template = get_template(standard)
    sections = template.sections()
    assert template.title_for("vi") != template.title_for("en")
    assert all(s.title_for("vi") != s.title and s.anchor == slug(s.title) for s in sections)
    vi_doc = "\n\n".join(f"## {s.title_for('vi')}\n\nNội dung." for s in sections)
    assert _structure_findings(vi_doc, standard) == []
