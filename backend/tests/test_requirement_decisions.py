from app.services.meeting.transcript import RequirementThread, Utterance
from app.services.requirements.decisions import checked_evidence, finalize_decisions
from app.services.requirements.model import CanonicalItem, RequirementSet, ThreadSummary
from app.services.report.versions import _restore_open_appendix


def test_partial_confirmation_and_repair_preserve_unresolved_items():
    proposal = Utterance(4, 1, "BA", "BA", "propose_requirement", "Define cancellations.", post_id=1, priority="should")
    specification = Utterance(5, 1, "BA", "BA", "synthesize_spec", "Send a cancellation notice. Refund timing [TBD].", post_id=1)
    review = Utterance(6, 2, "Player", "Customer", "confirm_spec",
                       "I agree to the notice. Refund timing is not confirmed [TBD].", post_id=1)
    thread = RequirementThread(1, proposal, [specification, review])
    first = CanonicalItem("REQ-1.1", "T-1", "confirmed", "functional", "send a cancellation notice",
                          confirmation={"rowid": 6, "quote": "I agree to the notice."},
                          priority="should", scope="required")
    second = CanonicalItem("REQ-1.2", "T-1", "confirmed", "functional", "refund timing [TBD]", source_rowids=[6])
    third = CanonicalItem("REQ-1.3", "T-1", "confirmed", "functional", "retain reservation history")
    summary = ThreadSummary("T-1", 1, "Cancellation", "Cancellation", "should", "BA", "confirmed",
                            item_ids=[first.id, second.id, third.id])
    result = RequirementSet("sim", "proj", threads=[summary], items=[first, second, third])

    finalize_decisions(result, [thread])

    assert first.status == "confirmed" and first.confirmation["speaker"] == "Player"
    assert first.priority == "should" and first.scope == "required" and first.priority_source_rowids == [4]
    assert second.status == "open" and summary.status == "open"
    assert third.status == "specified"
    assert any(issue.item_id == second.id and issue.source_rowids == [6] for issue in result.open_items)
    assert checked_evidence({"rowid": 6, "quote": "Refund timing is not confirmed [TBD]."}, {6: review}, confirmation=True) is None
    before = result.to_dict()
    finalize_decisions(result, [thread])
    assert result.to_dict() == before


def test_open_items_are_restored_from_structured_data_on_report_edit():
    original = {"sections": [{"title": "6. Appendix: Open Items"}],
                "open_items": [{"id": "OI-1", "kind": "TBD", "text": "Refund timing", "req_id": "FR-001", "source_rowids": [6]}]}
    edited = "# Title\n\n## 6. Appendix: Open Items\n\nNothing open.\n\n## Extra notes\n\nRetain this."
    repaired = _restore_open_appendix(edited, original, "ieee")
    assert "- **OI-1 (TBD)** Refund timing (FR-001 · T6)" in repaired
    assert "Nothing open." not in repaired and repaired.endswith("Retain this.")
