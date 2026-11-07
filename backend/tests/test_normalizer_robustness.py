"""Tests for how normalization handles malformed LLM output and failing graph searches."""

import threading
from unittest.mock import MagicMock, patch

import pytest

from app.services.meeting.srs import SrsAction
from app.services.meeting.transcript import RequirementThread, Utterance
from app.services.requirements import RequirementNormalizer
from app.services.requirements.normalizer import _list_field


class _ItemsLLM:
    model = "fake"

    def __init__(self, items):
        self.items = items

    def chat_json_with_retry(self, **kwargs):
        return {"items": self.items}


def _proposal():
    return Utterance(rowid=1, agent_id=0, speaker="Lan", role="Customer", action=SrsAction.PROPOSE_REQUIREMENT.value, content="Need X", post_id=1)


def _thread():
    return RequirementThread(post_id=1, proposal=_proposal(), replies=[])


# ---- Malformed LLM output ----

@pytest.mark.parametrize("value, expected", [([1], [1]), ([], []), (None, []), ("text", []), (5, []), ({"a": 1}, [])])
def test_only_lists_count_as_list_fields(value, expected):
    assert _list_field({"field": value}, "field") == expected


def test_a_missing_list_field_is_empty():
    assert _list_field({}, "field") == []


@pytest.mark.parametrize("items", [["not an object"], [1, None], "text", None, {"statement": "S"}])
def test_output_with_no_usable_item_falls_back_to_the_proposal(items):
    summary, canonical, _, stats = RequirementNormalizer(_ItemsLLM(items))._normalize_thread(_thread())

    assert summary.normalization == "fallback" and stats["fallbacks"] == 1
    assert canonical[0].statement == "Need X"


def test_an_item_with_source_rows_of_the_wrong_type_falls_back():
    items = [{"statement": "S", "source_rowids": 5}]

    summary, canonical, _, _ = RequirementNormalizer(_ItemsLLM(items))._normalize_thread(_thread())

    assert summary.normalization == "fallback" and canonical[0].statement == "Need X"


def test_junk_beside_a_good_item_is_ignored():
    items = ["junk", {"statement": "S", "source_rowids": [1]}, 7]

    _, canonical, _, stats = RequirementNormalizer(_ItemsLLM(items))._normalize_thread(_thread())

    assert stats["fallbacks"] == 0
    assert [item.statement for item in canonical] == ["S"]


@pytest.mark.parametrize("field", ["constraints", "actors", "acceptance_criteria", "main_flow", "data_entities"])
def test_a_list_field_of_the_wrong_type_becomes_empty(field):
    items = [{"statement": "S", "source_rowids": [1], field: "not a list"}]

    _, canonical, _, stats = RequirementNormalizer(_ItemsLLM(items))._normalize_thread(_thread())

    assert stats["fallbacks"] == 0
    assert getattr(canonical[0], field) == []


# ---- Graph linking ----

def _llm_with(statements):
    llm = MagicMock()
    llm.model = "test-model"
    llm.chat_json_with_retry.return_value = {
        "items": [{"kind": "functional", "statement": statement, "source_rowids": [1]} for statement in statements]
    }
    return llm


def _normalize(statements, search):
    normalizer = RequirementNormalizer(llm_client=_llm_with(statements), zep_client=MagicMock(), graph_id="agora_graph")
    target = "app.services.requirements.normalizer"
    with patch(f"{target}.SimulationManager.get_simulation", return_value=MagicMock(project_id="p1", graph_id="agora_graph")), \
         patch(f"{target}.ProjectManager.get_project", return_value=MagicMock(files=[], simulation_requirement="Req", analysis_summary="Summary")), \
         patch(f"{target}.SimulationManager.get_agents", return_value=[]), \
         patch(f"{target}.fetch_utterances", return_value=[_proposal()]), \
         patch(f"{target}.build_threads", return_value=[_thread()]), \
         patch(f"{target}.hybrid_search", side_effect=search):
        return normalizer.normalize("sim_1234567890ab")


def _found(name):
    return MagicMock(entities=[{"uuid": f"uuid-{name}", "name": name, "summary": ""}])


STATEMENTS = ["Customers book a tennis court", "Staff confirm every payment"]


def test_one_failed_search_is_counted_and_keeps_the_other_links():
    def search(client, graph_id, statement, **kwargs):
        if "tennis" in statement:
            raise RuntimeError("Zep is down")
        return _found("payment")

    result = _normalize(STATEMENTS, search)

    links = {item.statement: item.graph_node_ids for item in result.items}
    assert links == {STATEMENTS[0]: [], STATEMENTS[1]: ["uuid-payment"]}
    assert result.stats["graph_link_failures"] == 1


def test_no_failure_is_counted_as_zero():
    result = _normalize(STATEMENTS, lambda client, graph_id, statement, **kwargs: _found("tennis" if "tennis" in statement else "payment"))

    assert result.stats["graph_link_failures"] == 0


def test_the_glossary_follows_item_order_whichever_search_ends_first():
    second_done = threading.Event()

    def search(client, graph_id, statement, **kwargs):
        if "tennis" in statement:
            assert second_done.wait(timeout=5)
            return _found("tennis")
        second_done.set()
        return _found("payment")

    result = _normalize(STATEMENTS, search)

    assert [entry["name"] for entry in result.project.glossary] == ["tennis", "payment"]


def test_entities_the_statement_does_not_mention_are_not_linked():
    result = _normalize(STATEMENTS[:1], lambda client, graph_id, statement, **kwargs: _found("spaceship"))

    assert result.items[0].graph_node_ids == []
    assert result.project.glossary == []


class _LinkingLLM:
    """Extracts the given statements, then answers graph-link confirmations with ``links``."""

    model = "test-model"

    def __init__(self, statements, links):
        self.statements = statements
        self.links = links
        self.link_prompts = []

    def chat_json_with_retry(self, messages, json_schema=None, schema_name="", **kwargs):
        if schema_name == "requirement_graph_links":
            self.link_prompts.append(messages[-1]["content"])
            return {"links": self.links}
        return {"items": [{"kind": "functional", "statement": s, "source_rowids": [1]} for s in self.statements]}


def _normalize_with(llm, search):
    normalizer = RequirementNormalizer(llm_client=llm, zep_client=MagicMock(), graph_id="agora_graph")
    target = "app.services.requirements.normalizer"
    with patch(f"{target}.SimulationManager.get_simulation", return_value=MagicMock(project_id="p1", graph_id="agora_graph")), \
         patch(f"{target}.ProjectManager.get_project", return_value=MagicMock(files=[], simulation_requirement="Req", analysis_summary="Summary")), \
         patch(f"{target}.SimulationManager.get_agents", return_value=[]), \
         patch(f"{target}.fetch_utterances", return_value=[_proposal()]), \
         patch(f"{target}.build_threads", return_value=[_thread()]), \
         patch(f"{target}.hybrid_search", side_effect=search):
        return normalizer.normalize("sim_1234567890ab")


def _entities(*names):
    return MagicMock(entities=[{"uuid": f"uuid-{n}", "name": n, "summary": ""} for n in names])


def test_the_llm_links_entities_named_in_another_language():
    """'court' and 'no-shows' share no word with the Vietnamese statement, yet the LLM confirms them."""
    llm = _LinkingLLM(["Hệ thống giải phóng sân khi người chơi không check-in"], [{"requirement": 0, "entities": [1, 0]}])
    result = _normalize_with(llm, lambda *a, **k: _entities("court", "no-shows", "spaceship"))

    assert result.items[0].graph_node_ids == ["uuid-no-shows", "uuid-court"]
    assert "1. no-shows" in llm.link_prompts[0]
    assert result.stats["graph_link_fallbacks"] == 0


def test_link_answers_are_bounded_to_listed_candidates_and_the_cap():
    names = [f"e{i}" for i in range(8)]
    llm = _LinkingLLM(["Customers book a court"], [{"requirement": 0, "entities": [7, 7, 9, -1, 0, 1, 2, 3, 4]}])
    result = _normalize_with(llm, lambda *a, **k: _entities(*names))

    assert result.items[0].graph_node_ids == ["uuid-e7", "uuid-e0", "uuid-e1", "uuid-e2", "uuid-e3"]


def test_a_failed_confirmation_falls_back_to_the_name_check():
    llm = _LinkingLLM(["Customers book a tennis court"], "not a list")
    result = _normalize_with(llm, lambda *a, **k: _entities("tennis", "spaceship"))

    assert result.items[0].graph_node_ids == ["uuid-tennis"]
    assert result.stats["graph_link_fallbacks"] == 1


def test_reference_nodes_are_never_link_candidates():
    """Nodes that only name a requirement or a meeting post say nothing about the requirement's domain."""
    llm = _LinkingLLM(["Customers book a court"], [{"requirement": 0, "entities": [0, 1]}])
    result = _normalize_with(llm, lambda *a, **k: _entities("FR-004", "Yêu cầu #5", "court", "Requirement 12"))

    assert result.items[0].graph_node_ids == ["uuid-court"]
    assert "FR-004" not in llm.link_prompts[0] and "Yêu cầu #5" not in llm.link_prompts[0]
