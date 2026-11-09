"""Unit tests for the canonical, standard-neutral requirements layer and normalizer."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from app import create_app
from app.config import Config
from app.models.simulation_model import SimulationManager
from app.services.graph_search import hybrid_search
from app.services.meeting.run_state import RunStore
from app.services.meeting.srs import SrsAction
from app.services.meeting.transcript import RequirementThread, Utterance
from app.services.requirements.model import (
    CanonicalItem,
    OpenItem,
    ProjectMeta,
    RequirementSet,
    ThreadSummary,
    thread_normalizer_schema,
)
from app.services.requirements.normalizer import RequirementNormalizer, _thread_status


def _make_utterance(rowid: int, speaker: str, role: str, action: SrsAction, content: str, post_id: int, priority: str = "") -> Utterance:
    return Utterance(
        rowid=rowid,
        agent_id=0 if role == "Customer" else (1 if role == "BA" else 2),
        speaker=speaker,
        role=role,
        action=action.value,
        content=content,
        post_id=post_id,
        priority=priority,
    )


def test_canonical_item_round_trip():
    """CanonicalItem serializes to dict and deserializes back cleanly."""
    item = CanonicalItem(
        id="REQ-1.1",
        thread_id="T-1",
        status="specified",
        kind="functional",
        statement="App shall allow hourly booking.",
        categories=["operational_state", "usability"],
        rationale="Convenience for users",
        actors=["Customer"],
        priority="must",
        states_modes=["normal", "offline"],
        main_flow=["Step 1", "Step 2"],
        exception_flows=[{"condition": "No slot", "behaviour": "Show alert", "source_rowids": [3]}],
        interfaces=[{"name": "PaymentGW", "purpose": "Pay", "source_rowids": [2]}],
        data_entities=["Booking"],
        constraints=[{"text": "Max 2 hours", "source_rowids": [3]}],
        acceptance_criteria=[{"given": "Slot free", "when": "User clicks", "then": "Booked", "source_rowids": [4]}],
        verification_method="test",
        source_rowids=[1, 2, 3, 4],
        graph_node_ids=["node-1"],
    )

    data = item.to_dict()
    assert data["id"] == "REQ-1.1"
    assert data["priority"] == "must"
    assert data["verification_method"] == "test"

    restored = CanonicalItem.from_dict(data)
    assert restored.id == item.id
    assert restored.categories == item.categories
    assert restored.acceptance_criteria == item.acceptance_criteria
    assert restored.source_rowids == item.source_rowids


def test_requirement_set_round_trip():
    """RequirementSet round-trips through dictionary and JSON."""
    req_set = RequirementSet(
        simulation_id="sim_123",
        project_id="proj_456",
        model="test-model",
        project=ProjectMeta(
            summary="Court booking app",
            stakeholders=[{"role": "Customer", "name": "Alice", "description": "User"}],
            source_documents=["spec.pdf"],
            glossary=[{"uuid": "uuid-1", "name": "Court", "summary": "Badminton court"}],
        ),
        threads=[
            ThreadSummary(
                thread_id="T-1",
                post_id=1,
                title="Booking feature",
                agenda_topic="booking",
                priority="must",
                proposer="Alice",
                status="confirmed",
                spec_rowid=4,
                item_ids=["REQ-1.1"],
                normalization="ok",
            )
        ],
        items=[
            CanonicalItem(
                id="REQ-1.1",
                thread_id="T-1",
                status="confirmed",
                kind="functional",
                statement="Book courts online",
                priority="must",
                source_rowids=[1, 4],
            )
        ],
        open_items=[
            OpenItem(
                id="OI-1",
                kind="TBD",
                text="Missing threshold for timeout",
                item_id="REQ-1.1",
                source_rowids=[4],
            )
        ],
        stats={"total_items": 1, "by_kind": {"functional": 1}},
    )

    d = req_set.to_dict()
    restored = RequirementSet.from_dict(d)
    assert restored.simulation_id == "sim_123"
    assert restored.project.summary == "Court booking app"
    assert len(restored.threads) == 1
    assert restored.threads[0].thread_id == "T-1"
    assert len(restored.items) == 1
    assert restored.items[0].statement == "Book courts online"
    assert len(restored.open_items) == 1
    assert restored.open_items[0].kind == "TBD"

    # JSON serialization
    serialized = json.dumps(d)
    assert "sim_123" in serialized


def test_thread_normalizer_schema_valid():
    """Schema for structured normalization is an object with items array."""
    schema = thread_normalizer_schema()
    assert schema["type"] == "object"
    assert "items" in schema["properties"]
    assert "statement" in schema["properties"]["items"]["items"]["properties"]


def test_normalizer_splits_thread_into_atomic_items():
    """LLM splits one thread into atomic items with IDs REQ-<post_id>.<n> and grounded sources."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân theo giờ và thông báo SMS", 1, priority="must")
    clarify = _make_utterance(2, "Bob", "BA", SrsAction.CLARIFY_QUESTION, "Thông báo gửi lúc nào?", 1)
    spec = _make_utterance(3, "Bob", "BA", SrsAction.SYNTHESIZE_SPEC, "Hệ thống hỗ trợ đặt sân và gửi SMS ngay sau khi thanh toán", 1)

    thread = RequirementThread(post_id=1, proposal=proposal, replies=[clarify, spec])

    mock_llm = MagicMock()
    mock_llm.model = "gpt-mock"
    mock_llm.chat_json_with_retry.return_value = {
        "items": [
            {
                "kind": "functional",
                "statement": "Hệ thống cho phép khách hàng đặt sân theo từng khung giờ",
                "categories": ["operational_state"],
                "rationale": "Khách cần đặt sân linh hoạt",
                "actors": ["Customer"],
                "priority": "must",
                "states_modes": ["normal"],
                "main_flow": ["Chọn sân", "Chọn giờ", "Xác nhận"],
                "exception_flows": [],
                "interfaces": [],
                "data_entities": ["Court"],
                "constraints": [],
                "acceptance_criteria": [
                    {
                        "given": "Sân còn trống",
                        "when": "Người dùng chọn giờ và thanh toán",
                        "then": "Sân chuyển sang trạng thái đã đặt",
                        "source_rowids": [3],
                    }
                ],
                "verification_method": "test",
                "source_rowids": [1, 3],
            },
            {
                "kind": "interface",
                "statement": "Hệ thống gửi tin nhắn SMS xác nhận ngay sau khi thanh toán thành công",
                "categories": ["reliability"],
                "actors": ["Customer", "SMS Gateway"],
                "priority": "must",
                "interfaces": [{"name": "SMS Gateway", "purpose": "Gửi SMS", "source_rowids": [3]}],
                "verification_method": "test",
                "source_rowids": [1, 3],
            },
        ]
    }

    normalizer = RequirementNormalizer(llm_client=mock_llm)
    summary, items, open_items, stats = normalizer._normalize_thread(thread)

    assert summary.thread_id == "T-1"
    assert summary.post_id == 1
    assert summary.priority == "must"
    assert summary.normalization == "ok"
    assert len(items) == 2
    assert items[0].id == "REQ-1.1"
    assert items[1].id == "REQ-1.2"
    assert items[0].kind == "functional"
    assert items[1].kind == "interface"
    assert items[0].source_rowids == [1, 3]
    assert items[0].acceptance_criteria[0]["source_rowids"] == [3]
    assert stats["dropped_fields"] == 0
    assert stats["fallbacks"] == 0


def test_normalizer_drops_ungrounded_rowids_and_records_open_item():
    """Values citing rowids outside the thread are dropped and converted to TBD OpenItems."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân trực tuyến", 1)
    spec = _make_utterance(2, "Bob", "BA", SrsAction.SYNTHESIZE_SPEC, "Cho phép chọn giờ và thanh toán", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[spec])

    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.return_value = {
        "items": [
            {
                # Valid statement source, but hallucinated constraint source (rowid 999)
                "kind": "functional",
                "statement": "Cho phép chọn giờ và thanh toán trực tuyến",
                "source_rowids": [1, 2],
                "constraints": [{"text": "Phải dùng thẻ nội địa", "source_rowids": [999]}],
            },
            {
                # Completely hallucinated item source (rowid 888) -> entire item dropped
                "kind": "quality",
                "statement": "Thời gian phản hồi dưới 100ms",
                "source_rowids": [888],
            },
        ]
    }

    normalizer = RequirementNormalizer(llm_client=mock_llm)
    summary, items, open_items, stats = normalizer._normalize_thread(thread)

    assert len(items) == 1
    assert items[0].id == "REQ-1.1"
    assert len(items[0].constraints) == 0  # constraint dropped
    assert stats["dropped_fields"] >= 2  # 1 for ungrounded constraint, 1 for ungrounded item
    assert any(oi.kind == "TBD" and "888" in str(oi.source_rowids) for oi in open_items)
    assert any(oi.kind == "TBD" and "Phải dùng thẻ nội địa" in oi.text for oi in open_items)


def test_normalizer_survives_nested_fields_that_are_not_lists():
    """A provider that ignores the schema (a bare int instead of a list) loses that field, not the whole thread."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân trực tuyến", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])

    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.return_value = {
        "items": [{
            "kind": "functional",
            "statement": "Cho phép đặt sân trực tuyến",
            "source_rowids": [1, True],
            "constraints": [{"text": "Trong giờ mở cửa", "source_rowids": 1}],
            "acceptance_criteria": [{"given": "g", "when": "w", "then": "t", "source_rowids": 1}],
            "exception_flows": [{"condition": "c", "behaviour": "b", "source_rowids": 1}],
            "interfaces": [{"name": "Cổng thanh toán", "source_rowids": 1}],
        }]
    }

    summary, items, open_items, stats = RequirementNormalizer(llm_client=mock_llm)._normalize_thread(thread)

    assert summary.normalization == "ok" and items[0].source_rowids == [1]
    assert items[0].constraints == [] and stats["dropped_fields"] == 4


def test_normalizer_preserves_domain_figures_and_references_without_regex_mangling():
    """Domain terms, figures and references from thread are preserved naturally without domain-specific regex mangling."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Hệ thống cần đạt uptime 99.99% và tuân thủ Decree 13/2023", 1)
    spec = _make_utterance(2, "Bob", "BA", SrsAction.SYNTHESIZE_SPEC, "Hệ thống cam kết 99.99% uptime theo Decree 13/2023", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[spec])

    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.return_value = {
        "items": [
            {
                "kind": "quality",
                "statement": "Hệ thống cam kết độ sẵn sàng 99.99% và tuân thủ Decree 13/2023",
                "source_rowids": [1, 2],
            }
        ]
    }

    normalizer = RequirementNormalizer(llm_client=mock_llm)
    summary, items, open_items, stats = normalizer._normalize_thread(thread)

    assert len(items) == 1
    assert "99.99%" in items[0].statement
    assert "Decree 13/2023" in items[0].statement
    assert "[TBD]" not in items[0].statement
    assert "[needs legal verification]" not in items[0].statement


def test_normalizer_llm_failure_creates_fallback_item():
    """When LLM call fails or returns empty, normalizer creates 1 fallback item and logs stats."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân theo giờ", 1, priority="could")
    spec = _make_utterance(2, "Bob", "BA", SrsAction.SYNTHESIZE_SPEC, "Mỗi lượt đặt tối đa 2 giờ", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[spec])

    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.side_effect = RuntimeError("API quota exceeded")

    normalizer = RequirementNormalizer(llm_client=mock_llm)
    summary, items, open_items, stats = normalizer._normalize_thread(thread)

    assert summary.normalization == "fallback"
    assert stats["fallbacks"] == 1
    assert len(items) == 1
    assert items[0].id == "REQ-1.1"
    assert items[0].kind == "functional"
    assert items[0].statement == "Mỗi lượt đặt tối đa 2 giờ"
    assert items[0].source_rowids == [2]
    assert items[0].priority == "could"


def test_normalizer_graph_linking_and_glossary():
    """Zep client hybrid_search links graph node UUIDs and builds project glossary."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân tennis", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])

    mock_llm = MagicMock()
    mock_llm.model = "test-model"
    mock_llm.chat_json_with_retry.return_value = {
        "items": [
            {
                "kind": "functional",
                "statement": "Khách hàng chọn sân tennis theo khung giờ",
                "source_rowids": [1],
            }
        ]
    }

    mock_zep = MagicMock()
    fake_search_res = MagicMock()
    fake_search_res.entities = [
        {"uuid": "node-uuid-1", "name": "TennisCourt", "summary": "A standard tennis court"}
    ]

    normalizer = RequirementNormalizer(llm_client=mock_llm, zep_client=mock_zep, graph_id="graph_999")

    with patch("app.services.requirements.normalizer.SimulationManager.get_simulation") as mock_sim, \
         patch("app.services.requirements.normalizer.ProjectManager.get_project") as mock_proj, \
         patch("app.services.requirements.normalizer.SimulationManager.get_agents", return_value=[]), \
         patch("app.services.requirements.normalizer.fetch_utterances", return_value=[proposal]), \
         patch("app.services.requirements.normalizer.build_threads", return_value=[thread]), \
         patch("app.services.requirements.normalizer.hybrid_search", return_value=fake_search_res):

        mock_sim.return_value = MagicMock(project_id="p1", graph_id="graph_999")
        mock_proj.return_value = MagicMock(files=[], simulation_requirement="Req", analysis_summary="Summary")

        req_set = normalizer.normalize("sim_1234567890ab")

        assert len(req_set.items) == 1
        assert req_set.items[0].graph_node_ids == ["node-uuid-1"]
        assert len(req_set.project.glossary) == 1
        assert req_set.project.glossary[0]["uuid"] == "node-uuid-1"
        assert req_set.project.glossary[0]["name"] == "TennisCourt"


def test_get_simulation_requirements_endpoint(tmp_path, monkeypatch):
    """GET /api/simulation/<sim_id>/requirements returns 404 when missing and 200 with data when present."""
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))

    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as client:
        # Invalid sim_id
        res = client.get("/api/simulation/invalid_id/requirements")
        assert res.status_code == 404

        # Non-existent simulation
        res = client.get("/api/simulation/sim_123456789012/requirements")
        assert res.status_code == 404

        # Create real simulation
        sim = SimulationManager.create_simulation(project_id="proj_123456789012")
        sim_id = sim.simulation_id

        # Not normalized yet -> 404
        res = client.get(f"/api/simulation/{sim_id}/requirements")
        assert res.status_code == 404

        # Save requirements.json via RunStore
        store = RunStore(SimulationManager.sim_dir(sim_id))
        sample_data = {"simulation_id": sim_id, "items": [{"id": "REQ-1.1", "statement": "Test"}]}
        store.save_requirements(sample_data)

        # Now returns 200 with data
        res = client.get(f"/api/simulation/{sim_id}/requirements")
        assert res.status_code == 200
        json_data = res.get_json()
        assert json_data["success"] is True
        assert json_data["data"]["items"][0]["statement"] == "Test"


# ---- Graph search wiring, enum coercion and thread status ----


class _FakeNode:
    """Minimal Zep node as returned by graph.search."""

    def __init__(self, uuid: str, name: str, summary: str = "") -> None:
        self.uuid_ = uuid
        self.name = name
        self.summary = summary
        self.labels: list = []
        self.attributes: dict = {}


class _FakeSearchResponse:
    def __init__(self, nodes=None, edges=None) -> None:
        self.nodes = nodes or []
        self.edges = edges or []


class _FakeGraph:
    """Records which scopes hybrid_search asks for and returns one node."""

    def __init__(self) -> None:
        self.scopes: list = []
        self.nodes = [_FakeNode("node-uuid-1", "TennisCourt", "A standard tennis court")]

    def search(self, graph_id, query, scope, limit, reranker):  # noqa: ANN001 - fake client signature
        self.scopes.append((scope, limit))
        if scope == "nodes":
            return _FakeSearchResponse(nodes=self.nodes[:limit])
        return _FakeSearchResponse(edges=[])


class _FakeZep:
    def __init__(self) -> None:
        self.graph = _FakeGraph()


def test_hybrid_search_skips_edges_when_edge_limit_is_zero():
    """edge_limit=0 must search nodes only instead of failing Zep's minimum-limit check."""
    zep = _FakeZep()
    result = hybrid_search(zep, "graph_1", "tennis court", edge_limit=0, node_limit=3)
    assert zep.graph.scopes == [("nodes", 3)]
    assert result.facts == []
    assert [entity["uuid"] for entity in result.entities] == ["node-uuid-1"]


def _normalize_with_patches(normalizer: RequirementNormalizer, thread: RequirementThread, proposal: Utterance) -> RequirementSet:
    """Run normalize() over one fake thread with simulation and project lookups patched."""
    with patch("app.services.requirements.normalizer.SimulationManager.get_simulation") as mock_sim, \
         patch("app.services.requirements.normalizer.ProjectManager.get_project") as mock_proj, \
         patch("app.services.requirements.normalizer.SimulationManager.get_agents", return_value=[]), \
         patch("app.services.requirements.normalizer.fetch_utterances", return_value=[proposal]), \
         patch("app.services.requirements.normalizer.build_threads", return_value=[thread]):
        mock_sim.return_value = MagicMock(project_id="p1", graph_id=normalizer.graph_id)
        mock_proj.return_value = MagicMock(files=[], simulation_requirement="Req", analysis_summary="Summary")
        return normalizer.normalize("sim_1234567890ab")


def test_normalizer_graph_links_through_real_hybrid_search():
    """Graph linking goes through hybrid_search (nodes only) and fills graph_node_ids plus the glossary."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân tennis", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])

    mock_llm = MagicMock()
    mock_llm.model = "test-model"
    mock_llm.chat_json_with_retry.return_value = {
        "items": [{"kind": "functional", "statement": "Khách hàng chọn sân tennis theo khung giờ", "source_rowids": [1]}]
    }

    zep = _FakeZep()
    normalizer = RequirementNormalizer(llm_client=mock_llm, zep_client=zep, graph_id="graph_999")
    req_set = _normalize_with_patches(normalizer, thread, proposal)

    assert req_set.items[0].graph_node_ids == ["node-uuid-1"]
    assert req_set.project.glossary[0]["name"] == "TennisCourt"
    assert zep.graph.scopes == [("nodes", 8)]


def test_normalizer_without_zep_leaves_graph_links_empty():
    """Without a Zep client no graph links or glossary entries are produced."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân tennis", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])

    mock_llm = MagicMock()
    mock_llm.model = "test-model"
    mock_llm.chat_json_with_retry.return_value = {
        "items": [{"kind": "functional", "statement": "Khách hàng chọn sân tennis", "source_rowids": [1]}]
    }

    req_set = _normalize_with_patches(RequirementNormalizer(llm_client=mock_llm), thread, proposal)

    assert req_set.items[0].graph_node_ids == []
    assert req_set.project.glossary == []


def test_normalizer_coerces_invalid_enums():
    """Unknown kind, priority and verification method fall back to the documented values."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân theo giờ", 1, priority="could")
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])

    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.return_value = {
        "items": [
            {
                "kind": "banana",
                "statement": "Hệ thống gửi SMS sau khi thanh toán",
                "priority": "urgent",
                "verification_method": "vibes",
                "acceptance_criteria": [{"given": "Đã thanh toán", "when": "Giao dịch xong", "then": "Có SMS", "source_rowids": [1]}],
                "source_rowids": [1],
            },
            {
                "kind": "quality",
                "statement": "Hệ thống chạy ổn định",
                "verification_method": "",
                "source_rowids": [1],
            },
        ]
    }

    _, items, _, _ = RequirementNormalizer(llm_client=mock_llm)._normalize_thread(thread)

    assert items[0].kind == "functional"
    assert items[0].priority == "could"
    assert items[0].verification_method == "test"
    assert items[1].kind == "quality"
    assert items[1].verification_method == "inspection"


def test_normalizer_leaves_priority_unknown_when_meeting_stated_none():
    """A meeting recorded before priority capture yields unknown item priority, not an invented one."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])

    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.return_value = {
        "items": [{"kind": "functional", "statement": "Khách hàng chọn sân", "source_rowids": [1]}]
    }

    summary, items, _, _ = RequirementNormalizer(llm_client=mock_llm)._normalize_thread(thread)

    assert summary.priority == "should"
    assert items[0].priority == "unknown"


def test_normalizer_keeps_the_priority_the_proposer_stated():
    """The LLM may fill in a missing priority but never overrides the one stated in the meeting."""
    stated = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân", 1, priority="must")
    unstated = _make_utterance(2, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Xem lịch", 2)
    mock_llm = MagicMock()
    normalizer = RequirementNormalizer(llm_client=mock_llm)

    mock_llm.chat_json_with_retry.return_value = {
        "items": [{"kind": "functional", "statement": "Khách hàng chọn sân", "source_rowids": [1], "priority": "could"}]
    }
    _, items, _, _ = normalizer._normalize_thread(RequirementThread(post_id=1, proposal=stated, replies=[]))
    assert items[0].priority == "must"

    mock_llm.chat_json_with_retry.return_value = {
        "items": [{"kind": "functional", "statement": "Khách hàng xem lịch", "source_rowids": [2], "priority": "could"}]
    }
    _, items, _, _ = normalizer._normalize_thread(RequirementThread(post_id=2, proposal=unstated, replies=[]))
    assert items[0].priority == "could"


def test_thread_status_mapping_confirmed_specified_open():
    """Thread state maps to confirmed, specified or open."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân", 1)
    spec = _make_utterance(2, "Bob", "BA", SrsAction.SYNTHESIZE_SPEC, "Cho phép chọn giờ", 1)
    confirm = _make_utterance(3, "Alice", "Customer", SrsAction.CONFIRM_SPEC, "Đúng nhu cầu", 1)

    assert _thread_status(RequirementThread(post_id=1, proposal=proposal, replies=[])) == "open"
    assert _thread_status(RequirementThread(post_id=1, proposal=proposal, replies=[spec])) == "specified"
    assert _thread_status(RequirementThread(post_id=1, proposal=proposal, replies=[spec, confirm])) == "confirmed"


def test_normalizer_records_open_items_for_ungrounded_nested_values():
    """Exception flows and interfaces without a thread rowid are dropped and listed as TBD open items."""
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT, "Đặt sân", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])

    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.return_value = {
        "items": [
            {
                "kind": "functional",
                "statement": "Hệ thống xử lý thanh toán",
                "exception_flows": [{"condition": "Thẻ bị từ chối", "behaviour": "Báo lỗi", "source_rowids": [999]}],
                "interfaces": [{"name": "PaymentGW", "purpose": "Thanh toán", "source_rowids": []}],
                "source_rowids": [1],
            }
        ]
    }

    _, items, open_items, stats = RequirementNormalizer(llm_client=mock_llm)._normalize_thread(thread)

    assert items[0].exception_flows == []
    assert items[0].interfaces == []
    assert stats["dropped_fields"] == 2
    assert any("Exception flow dropped" in oi.text for oi in open_items)
    assert any("Interface dropped" in oi.text for oi in open_items)
    assert all(oi.kind == "TBD" for oi in open_items)



# ---- language anchor, titles, selective graph links, hybrid dedup ----

from app.services.requirements.normalizer import (  # noqa: E402
    _clean_title,
    _entity_matches_statement,
    _remap_ids,
    _remap_open_items,
)


class _DedupLLM:
    """Fake client: answers only the dedup call and records it."""

    def __init__(self, groups=None, fail: bool = False):
        self.groups = groups or []
        self.fail = fail
        self.calls = []

    def chat_json_with_retry(self, messages, json_schema=None, schema_name="", **kwargs):
        self.calls.append({"messages": messages, "schema_name": schema_name, "schema": json_schema})
        if self.fail:
            raise RuntimeError("dedup provider down")
        return {"groups": self.groups}


def _dedup_item(item_id: str, thread_id: str, statement: str, kind: str = "constraint", **fields) -> CanonicalItem:
    return CanonicalItem(id=item_id, thread_id=thread_id, status="specified", kind=kind,
                         statement=statement, **fields)


def test_normalizer_schema_requires_title_and_clean_title_never_adds_ellipsis():
    schema = thread_normalizer_schema()
    assert "title" in schema["properties"]["items"]["items"]["required"]
    assert _clean_title("  Nearby court search.  ", "x") == "Nearby court search"
    fallback = _clean_title("", "allow players to book a court by the hour at night")
    assert "…" not in fallback and len(fallback.split()) <= 6


def test_thread_prompt_pins_language_and_forbids_notification_fragmentation():
    proposal = _make_utterance(1, "Alice", "Customer", SrsAction.PROPOSE_REQUIREMENT,
                               "Khách hàng muốn tìm sân trống gần đây", 1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])
    mock_llm = MagicMock()
    mock_llm.chat_json_with_retry.return_value = {"items": []}

    _, items, _, stats = RequirementNormalizer(llm_client=mock_llm)._normalize_thread(thread)

    system = mock_llm.chat_json_with_retry.call_args.kwargs["messages"][0]["content"]
    assert "Vietnamese" in system
    assert "acceptance_criteria or exception_flows" in system
    assert "bare predicate" in system
    assert stats["fallbacks"] == 1
    assert items[0].title and len(items[0].title.split()) <= 6 and "…" not in items[0].title


def test_entity_filter_links_only_real_name_overlap():
    statement = "Khách hàng chọn sân tennis theo khung giờ"
    assert _entity_matches_statement({"name": "TennisCourt", "summary": "A standard tennis court"}, statement)
    assert not _entity_matches_statement(
        {"name": "Nguyen Anh", "summary": "Nguyen Anh is a customer looking for courts"}, statement
    )
    assert not _entity_matches_statement(
        {"name": "Requirement #1", "summary": "Requirement #1 proposed by the customer"}, statement
    )


def test_dedup_lexical_merges_restatements_and_unions_evidence():
    normalizer = RequirementNormalizer(dedup_llm=False)
    items = [
        _dedup_item("REQ-1.1", "T-1", "The system shall respond to search queries within 2 seconds.",
                    kind="quality", source_rowids=[10]),
        _dedup_item("REQ-2.1", "T-2", "The system must respond to search queries within 2 seconds.",
                    kind="quality", source_rowids=[20]),
    ]

    survivors, remap, stats = normalizer._dedup(items, "en")

    assert len(survivors) == 1 and remap == {"REQ-2.1": "REQ-1.1"}
    assert survivors[0].source_rowids == [10, 20]
    assert survivors[0].related_thread_ids == ["T-2"]
    assert stats["dedup_lexical_merged"] == 1


def test_dedup_keeps_scope_divergent_encryption_requirements():
    """'all personal data at rest' and 'offline booking records' are different scopes and stay apart."""
    normalizer = RequirementNormalizer(dedup_llm=False)
    items = [
        _dedup_item("REQ-1.1", "T-4", "The system shall encrypt all personal data at rest with AES-256.",
                    source_rowids=[1]),
        _dedup_item("REQ-5.1", "T-5", "The system shall encrypt offline booking records with AES-256.",
                    source_rowids=[2]),
    ]

    survivors, remap, stats = normalizer._dedup(items, "en")

    assert len(survivors) == 2 and not remap
    assert stats["dedup_lexical_merged"] == 0


def test_dedup_llm_merges_cross_language_pci_restatement():
    llm = _DedupLLM([{"ids": [0, 1], "reason": "same PCI-DSS obligation"}])
    normalizer = RequirementNormalizer(llm_client=llm)
    items = [
        _dedup_item("REQ-1.1", "T-3", "Hệ thống phải tuân thủ tiêu chuẩn PCI-DSS đối với dữ liệu thẻ.",
                    title="Tuân thủ PCI-DSS", source_rowids=[1]),
        _dedup_item("REQ-4.1", "T-4", "The system must comply with PCI-DSS for cardholder data.",
                    title="PCI-DSS compliance", source_rowids=[2]),
    ]

    survivors, remap, stats = normalizer._dedup(items, "en")

    assert llm.calls and llm.calls[0]["schema_name"] == "requirement_dedup"
    assert len(survivors) == 1 and stats["dedup_llm_merged"] == 1
    assert survivors[0].statement == "The system must comply with PCI-DSS for cardholder data."
    assert survivors[0].title == "PCI-DSS compliance"
    assert survivors[0].source_rowids == [1, 2]
    assert survivors[0].related_thread_ids == ["T-4"]


def test_dedup_llm_rejects_scope_divergent_group():
    llm = _DedupLLM([{"ids": [0, 1], "reason": "claims same encryption"}])
    normalizer = RequirementNormalizer(llm_client=llm)
    items = [
        _dedup_item("REQ-1.1", "T-4", "The system shall encrypt all personal data at rest with AES-256."),
        _dedup_item("REQ-5.1", "T-5", "The system shall encrypt offline booking records with AES-256."),
    ]

    survivors, remap, stats = normalizer._dedup(items, "en")

    assert len(survivors) == 2 and not remap
    assert stats["dedup_llm_merged"] == 0 and stats["dedup_llm_skipped"] is False


def test_dedup_llm_failure_keeps_lexical_result():
    normalizer = RequirementNormalizer(llm_client=_DedupLLM(fail=True))
    items = [
        _dedup_item("REQ-1.1", "T-3", "Hệ thống phải tuân thủ PCI-DSS đối với dữ liệu thẻ."),
        _dedup_item("REQ-4.1", "T-4", "The system must comply with PCI-DSS for cardholder data."),
    ]

    survivors, remap, stats = normalizer._dedup(items, "en")

    assert len(survivors) == 2 and not remap
    assert stats["dedup_llm_merged"] == 0 and stats["dedup_llm_skipped"] is True


def test_dedup_remaps_open_items_and_thread_item_ids():
    remap = {"REQ-2.1": "REQ-1.1"}
    open_item = OpenItem(id="OI-1", kind="TBD", text="threshold", item_id="REQ-2.1")

    assert _remap_open_items([open_item], remap)[0].item_id == "REQ-1.1"
    assert _remap_ids(["REQ-2.1", "REQ-1.1", "REQ-2.1"], remap) == ["REQ-1.1"]


def test_normalizer_reports_total_llm_failure():
    proposal = Utterance(1, 0, "Customer", "Customer", "propose_requirement", "Book courts hourly", post_id=1)
    thread = RequirementThread(post_id=1, proposal=proposal, replies=[])
    llm = MagicMock()
    llm.chat_json_with_retry.side_effect = ConnectionError("provider unavailable")
    with pytest.raises(RuntimeError, match="all LLM calls failed"):
        _normalize_with_patches(RequirementNormalizer(llm_client=llm), thread, proposal)
