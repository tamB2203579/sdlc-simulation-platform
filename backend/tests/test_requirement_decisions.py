from app.services.meeting.transcript import RequirementThread, Utterance
from app.services.requirements.decisions import checked_evidence, finalize_decisions, item_open_items, transcript_open_items
from app.services.requirements.model import CanonicalItem, OpenItem, RequirementSet, ThreadSummary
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


def test_finalize_does_not_duplicate_curated_open_items_from_item_or_transcript():
    proposal = Utterance(1, 1, "Player", "Customer", "propose_requirement", "Search nearby courts.", post_id=1)
    spec = Utterance(
        15,
        1,
        "BA",
        "BA",
        "synthesize_spec",
        "Search nearby courts. Location input and boundary remain [TBD]. Error and offline handling is [TBD].",
        post_id=1,
    )
    review = Utterance(
        16,
        2,
        "Player",
        "Customer",
        "confirm_spec",
        "Confirmed; otherwise those search details should remain [TBD].",
        post_id=1,
    )
    thread = RequirementThread(1, proposal, [spec, review])
    item = CanonicalItem(
        "REQ-1.1",
        "T-1",
        "confirmed",
        "functional",
        "return nearby court options using a nearby rule that remains [TBD]",
        title="Nearby court search",
        exception_flows=[{"condition": "No results returned", "behaviour": "The handling is [TBD].", "source_rowids": [15]}],
        source_rowids=[15],
    )
    summary = ThreadSummary("T-1", 1, "Court search", "search", "must", "Player", "confirmed", item_ids=[item.id])
    curated = OpenItem(
        id="",
        kind="TBD",
        text="Determine location input, nearby boundary, ordering, and empty-result handling for court search.",
        item_id=item.id,
        source_rowids=[16],
        thread_id="T-1",
    )
    req_set = RequirementSet("sim", "proj", threads=[summary], items=[item], open_items=[curated])

    finalize_decisions(req_set, [thread])

    assert len(req_set.open_items) == 1
    assert req_set.open_items[0].id == "OI-1"
    assert req_set.open_items[0].text == curated.text
    assert item.status == "open" and summary.status == "open"


def test_fallback_item_and_transcript_open_items_keep_full_context():
    item = CanonicalItem(
        "REQ-1.1",
        "T-1",
        "specified",
        "functional",
        "search available courts by date",
        title="Availability search",
        exception_flows=[
            {"condition": "When availability data is unavailable", "behaviour": "The handling is [TBD].", "source_rowids": [15]}
        ],
        interfaces=[{"name": "Payment provider", "purpose": "[TBD]", "source_rowids": [15]}],
        source_rowids=[15],
    )
    extracted = item_open_items(item)
    texts = [issue.text for issue in extracted]
    assert "When availability data is unavailable: The handling is [TBD]." in texts
    assert "Availability search — Payment provider: [TBD]" in texts
    assert all(text != "The handling is [TBD]." for text in texts)

    proposal = Utterance(43, 1, "Owner", "Customer", "propose_requirement", "Show reservations and takings.", post_id=5)
    spec = Utterance(
        44,
        1,
        "BA",
        "BA",
        "synthesize_spec",
        "Show court, reserved time, status, and takings; otherwise status meanings and revenue rules remain [TBD].",
        post_id=5,
    )
    ba_q = Utterance(45, 2, "BA", "BA", "clarify_question", "Should we leave status meanings as [TBD]?", post_id=5)
    owner_a = Utterance(46, 2, "Owner", "Customer", "confirm_spec", "Please leave status meanings as [TBD].", post_id=5)
    thread = RequirementThread(5, proposal, [spec, ba_q, owner_a])

    fallback = transcript_open_items(thread)
    assert len(fallback) == 1
    assert fallback[0].source_rowids == [44]
    assert fallback[0].text.startswith("Show court, reserved time, status, and takings;")


def test_finalize_merges_identical_thread_open_items_across_items():
    proposal = Utterance(26, 1, "Owner", "Customer", "propose_requirement", "Manage availability and prices.", post_id=3)
    thread = RequirementThread(3, proposal, [])
    avail = CanonicalItem("REQ-3.1", "T-3", "confirmed", "functional", "update court availability", source_rowids=[26])
    price = CanonicalItem("REQ-3.2", "T-3", "confirmed", "functional", "update court pricing", source_rowids=[26])
    summary = ThreadSummary("T-3", 3, "Owner updates", "owner", "must", "Owner", "confirmed", item_ids=[avail.id, price.id])
    req_set = RequirementSet(
        "sim",
        "proj",
        threads=[summary],
        items=[avail, price],
        open_items=[
            OpenItem("", "TBD", "Determine whether owner updates depend on Facebook or Zalo.", avail.id, [37], "T-3"),
            OpenItem("", "TBD", "Determine whether owner updates depend on Facebook or Zalo", price.id, [38], "T-3"),
        ],
    )

    finalize_decisions(req_set, [thread])

    assert len(req_set.open_items) == 1
    merged = req_set.open_items[0]
    assert merged.item_id == "REQ-3.1"
    assert merged.related_item_ids == ["REQ-3.2"]
    assert merged.source_rowids == [37, 38]
    assert avail.status == "open" and price.status == "open" and summary.status == "open"
