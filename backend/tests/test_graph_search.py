"""Unit tests for graph retrieval: hybrid search, one-hop expansion, insight forge and panorama.

Zep is faked at the SDK boundary, so every test asserts both the parameters sent to
graph.search / graph.node.get_edges / graph.node.get and the result shape built from the SDK objects.
"""

from types import SimpleNamespace

import pytest

from app.services.graph_search import (
    MAX_MERGED_EDGES,
    MAX_MERGED_ENTITIES,
    MAX_NEIGHBOR_EDGES,
    MAX_NEIGHBOR_SEEDS,
    SEARCH_RERANKERS,
    add_neighbors,
    expand_neighbors,
    hybrid_search,
    insight_forge,
    insight_search,
    panorama_search,
)


# ---- Zep fakes and object builders ----

def _edge(
    uuid,
    fact,
    *,
    name="RELATED",
    source="source-node",
    target="target-node",
    episodes=None,
    expired_at=None,
    valid_at=None,
    invalid_at=None,
    attributes=None,
):
    return SimpleNamespace(
        uuid_=uuid,
        name=name,
        fact=fact,
        fact_type=name,
        source_node_uuid=source,
        target_node_uuid=target,
        attributes=attributes if attributes is not None else {},
        valid_at=valid_at,
        invalid_at=invalid_at,
        expired_at=expired_at,
        episodes=episodes if episodes is not None else [],
    )


def _node(uuid, name, *, summary="", labels=None, attributes=None):
    return SimpleNamespace(
        uuid_=uuid,
        name=name,
        summary=summary,
        labels=labels if labels is not None else ["Entity"],
        attributes=attributes if attributes is not None else {},
    )


class _SearchResponse:
    def __init__(self, edges=None, nodes=None):
        self.edges = edges
        self.nodes = nodes


class _FakeNodeApi:
    def __init__(self):
        self.calls = []
        self.by_node = {}
        self.error = None
        self.details = {}
        self.detail_calls = []
        self.detail_errors = set()

    def get_edges(self, node_uuid):
        self.calls.append(node_uuid)
        if self.error is not None:
            raise self.error
        return self.by_node.get(node_uuid, [])

    def get(self, *, uuid_):
        self.detail_calls.append(uuid_)
        if uuid_ in self.detail_errors:
            raise RuntimeError(f"node {uuid_} unavailable")
        return self.details.get(uuid_)


class _FakeGraphApi:
    """Returns (edges, nodes) from ``responder(query, scope)`` and records every call."""

    def __init__(self):
        self.calls = []
        self.responder = lambda query, scope: (None, None)
        self.error = None
        self.node = _FakeNodeApi()

    def search(self, *, graph_id, query, scope, limit, reranker):
        self.calls.append(
            {
                "graph_id": graph_id,
                "query": query,
                "scope": scope,
                "limit": limit,
                "reranker": reranker,
            }
        )
        if self.error is not None:
            raise self.error
        edges, nodes = self.responder(query, scope)
        return _SearchResponse(edges=edges, nodes=nodes)


class _FakeZep:
    def __init__(self):
        self.graph = _FakeGraphApi()


@pytest.fixture()
def zep():
    return _FakeZep()


def _basic_responder(query, scope):
    if scope == "edges":
        return [_edge("edge-1", "Refund policy constrains the refund flow")], None
    return None, [_node("node-1", "Refund policy")]


# ---- hybrid_search ----

def test_hybrid_search_maps_edges_and_entities_with_temporal_fields(zep):
    zep.graph.responder = lambda query, scope: (
        (
            [
                _edge(
                    "edge-1",
                    "Refunds settle within seven days",
                    name="CONSTRAINS",
                    source="node-1",
                    target="node-2",
                    episodes=["episode-1"],
                    attributes={"reason": "compliance"},
                ),
                _edge(
                    "edge-2",
                    "Refunds settle within seven days",
                    name="USES",
                    source="node-2",
                    target="node-3",
                ),
                _edge(
                    "edge-3",
                    "Refunds expire after a year",
                    name="EXPIRES",
                    source="node-2",
                    target="node-3",
                    episodes="episode-3",
                    valid_at="2025-01-01T00:00:00Z",
                    invalid_at="2026-01-01T00:00:00Z",
                    expired_at="2026-01-01T00:00:00Z",
                ),
            ],
            None,
        )
        if scope == "edges"
        else (
            None,
            [
                _node(
                    "node-1",
                    "Refund policy",
                    summary="Refunds settle within seven days",
                    labels=["Entity", "SecurityConstraint"],
                    attributes={"rule": "seven days"},
                ),
                _node(
                    "node-2",
                    "Refund flow",
                    summary="Customer requests a refund",
                    labels=["Entity", "WorkflowProcess"],
                ),
                _node("node-3", "", summary="ignored because it has no name"),
            ],
        )
    )

    result = hybrid_search(zep, "graph-1", "refund", 10, 5)

    assert [call["scope"] for call in zep.graph.calls] == ["edges", "nodes"]
    assert all(call["graph_id"] == "graph-1" for call in zep.graph.calls)
    assert all(call["query"] == "refund" for call in zep.graph.calls)
    assert [call["limit"] for call in zep.graph.calls] == [10, 5]
    assert {call["reranker"] for call in zep.graph.calls} == {"rrf"}

    assert result.facts == [
        "Refunds settle within seven days",
        "Refunds expire after a year",
    ]
    assert [entity["name"] for entity in result.entities] == ["Refund policy", "Refund flow"]
    assert result.entities[0]["uuid"] == "node-1"
    assert result.entities[0]["labels"] == ["Entity", "SecurityConstraint"]
    assert result.entities[0]["attributes"] == {"rule": "seven days"}
    assert [edge["uuid"] for edge in result.edges] == ["edge-1", "edge-2", "edge-3"]
    assert result.edges[0]["episodes"] == ["episode-1"]
    assert result.edges[2]["active"] is False
    assert result.edges[2]["expired_at"] == "2026-01-01T00:00:00Z"
    assert result.edges[2]["episodes"] == ["episode-3"]


def test_hybrid_search_accepts_the_alternate_sdk_field_names(zep):
    edge = SimpleNamespace(
        uuid="edge-fallback",
        name="FALLBACK",
        fact="Fallback edge",
        source_node_uuid="node-1",
        target_node_uuid="node-2",
        episode_ids="episode-fallback",
    )
    node = SimpleNamespace(
        uuid="node-fallback",
        name="Fallback node",
        summary="",
        labels=None,
        attributes=None,
    )
    zep.graph.responder = lambda query, scope: ([edge], None) if scope == "edges" else (None, [node])

    result = hybrid_search(zep, "graph", "query", 3, 2)

    assert result.facts == ["Fallback edge"]
    assert result.edges[0]["uuid"] == "edge-fallback"
    assert result.edges[0]["fact_type"] == "FALLBACK"
    assert result.edges[0]["active"] is True
    assert result.edges[0]["episodes"] == ["episode-fallback"]
    assert result.entities[0]["uuid"] == "node-fallback"
    assert result.entities[0]["labels"] == []
    assert result.entities[0]["attributes"] == {}


def test_hybrid_search_skips_the_edge_scope_when_edge_limit_is_zero(zep):
    zep.graph.responder = lambda query, scope: (
        None,
        [_node("node-1", "Tennis court")],
    )

    result = hybrid_search(zep, "graph", "tennis court", edge_limit=0, node_limit=3)

    assert [call["scope"] for call in zep.graph.calls] == ["nodes"]
    assert result.facts == []
    assert result.edges == []
    assert [entity["uuid"] for entity in result.entities] == ["node-1"]


def test_hybrid_search_normalizes_the_query_and_clamps_limits(zep):
    hybrid_search(zep, "graph", "  " + "x" * 500 + "  ", 99, 75)

    assert [call["query"] for call in zep.graph.calls] == ["x" * 400, "x" * 400]
    assert [call["limit"] for call in zep.graph.calls] == [50, 50]


def test_hybrid_search_parallel_mode_queries_both_scopes(zep):
    result = hybrid_search(zep, "graph", "query", 3, 2, parallel=True)

    assert {call["scope"] for call in zep.graph.calls} == {"edges", "nodes"}
    assert result.facts == [] and result.entities == [] and result.edges == []


def test_hybrid_search_passes_the_reranker_to_both_scopes(zep):
    hybrid_search(zep, "graph", "query", 3, 2, reranker="cross_encoder")

    assert [call["reranker"] for call in zep.graph.calls] == [
        "cross_encoder",
        "cross_encoder",
    ]


def test_hybrid_search_rejects_an_unknown_reranker(zep):
    assert SEARCH_RERANKERS == ("rrf", "cross_encoder")

    with pytest.raises(ValueError):
        hybrid_search(zep, "graph", "query", 3, 2, reranker="mmr")

    assert zep.graph.calls == []


def test_hybrid_search_rejects_an_empty_query(zep):
    with pytest.raises(ValueError):
        hybrid_search(zep, "graph", "   ", 3, 2)

    assert zep.graph.calls == []


def test_hybrid_search_propagates_read_errors(zep):
    zep.graph.error = RuntimeError("zep is down")

    with pytest.raises(RuntimeError):
        hybrid_search(zep, "graph", "query", 3, 2)

    assert [call["scope"] for call in zep.graph.calls] == ["edges"]


# ---- expand_neighbors ----

def test_expand_neighbors_dedupes_and_tags_each_edge_with_its_seed(zep):
    zep.graph.node.by_node = {
        "node-a": [_edge("e1", "A relates to B"), _edge("e2", "A requires C")],
        "node-b": [_edge("e2", "A requires C"), _edge("e3", "B blocks D")],
    }

    result = expand_neighbors(zep, ["node-a", "node-b", "node-a"])

    assert result.seed_uuids == ["node-a", "node-b"]
    assert [edge["fact"] for edge in result.edges] == [
        "A relates to B",
        "A requires C",
        "B blocks D",
    ]
    assert [edge["seed_uuid"] for edge in result.edges] == ["node-a", "node-a", "node-b"]
    assert all(edge["hop"] == 1 for edge in result.edges)
    assert result.truncated is False


def test_expand_neighbors_dedupes_by_fact_across_seeds(zep):
    zep.graph.node.by_node = {
        "node-a": [_edge("e1", "Same fact")],
        "node-b": [_edge("e2", "Same fact")],
    }

    result = expand_neighbors(zep, ["node-a", "node-b"])

    assert [edge["uuid"] for edge in result.edges] == ["e1"]


def test_expand_neighbors_stops_at_the_edge_cap_and_reports_truncation(zep):
    zep.graph.node.by_node = {
        "node-a": [_edge(f"e{index}", f"fact {index}") for index in range(1, 4)],
        "node-b": [_edge("e9", "never kept")],
    }

    result = expand_neighbors(zep, ["node-a", "node-b"], max_edges=2)

    assert [edge["fact"] for edge in result.edges] == ["fact 1", "fact 2"]
    assert result.truncated is True
    assert zep.graph.node.calls == ["node-a", "node-b"]


def test_expand_neighbors_reads_only_the_seed_cap(zep):
    result = expand_neighbors(zep, ["node-a", "node-b", "node-c"], max_seeds=2)

    assert result.seed_uuids == ["node-a", "node-b"]
    assert zep.graph.node.calls == ["node-a", "node-b"]
    assert result.edges == []
    assert result.truncated is False


def test_expand_neighbors_caps_at_the_default_limits(zep):
    seeds = [f"node-{index}" for index in range(MAX_NEIGHBOR_SEEDS + 1)]
    zep.graph.node.by_node = {
        seed: [
            _edge(f"{seed}-edge-{index}", f"{seed} fact {index}")
            for index in range(MAX_NEIGHBOR_EDGES)
        ]
        for seed in seeds
    }

    result = expand_neighbors(zep, seeds)

    assert result.seed_uuids == seeds[:MAX_NEIGHBOR_SEEDS]
    assert len(result.edges) == MAX_NEIGHBOR_EDGES
    assert result.truncated is True


def test_expand_neighbors_without_seeds_reads_nothing(zep):
    result = expand_neighbors(zep, ["", ""])

    assert result.seed_uuids == []
    assert result.edges == []
    assert zep.graph.node.calls == []


def test_expand_neighbors_runs_seeds_in_parallel(zep):
    zep.graph.node.by_node = {
        "node-a": [_edge("e1", "A fact")],
        "node-b": [_edge("e2", "B fact")],
    }

    result = expand_neighbors(zep, ["node-a", "node-b"], parallel=True)

    assert set(zep.graph.node.calls) == {"node-a", "node-b"}
    assert [edge["uuid"] for edge in result.edges] == ["e1", "e2"]


def test_expand_neighbors_propagates_node_errors(zep):
    zep.graph.node.error = RuntimeError("node read failed")

    with pytest.raises(RuntimeError):
        expand_neighbors(zep, ["node-a"])

    assert zep.graph.node.calls == ["node-a"]


def test_add_neighbors_appends_only_new_edges_around_the_result(zep):
    zep.graph.responder = _basic_responder
    result = hybrid_search(zep, "graph", "refund", 5, 5)
    zep.graph.node.by_node = {
        "node-1": [_edge("edge-1", "Refund policy constrains the refund flow"), _edge("e2", "Refund needs a receipt")],
        "source-node": [_edge("e3", "Refund needs a receipt")],
    }

    meta = add_neighbors(zep, result)

    assert [edge["uuid"] for edge in result.edges] == ["edge-1", "e2"]
    assert result.facts[-1] == "Refund needs a receipt"
    assert result.edges[-1]["seed_uuid"] == "node-1"
    assert meta == {"seed_nodes": 3, "edges_added": 1, "truncated": False}


# ---- insight_search ----

class _SubQueryLLM:
    def __init__(self, queries):
        self.queries = queries

    def chat_json_with_retry(self, *args, **kwargs):
        return {"queries": self.queries}


class _FailingLLM:
    def chat_json_with_retry(self, *args, **kwargs):
        raise RuntimeError("model unavailable")


def _per_query_responder(query, scope):
    if scope == "edges":
        return [
            _edge("shared-edge", "Shared fact"),
            _edge(f"{query}-edge", f"Fact for {query}"),
        ], None
    return None, [_node(f"{query}-node", f"Entity {query}")]


def test_insight_search_merges_the_question_and_cleaned_sub_queries(zep):
    zep.graph.responder = _per_query_responder
    llm = _SubQueryLLM(["  sub   one  ", "main", "", "SUB ONE", "sub two", "sub three"])

    result = insight_search(
        zep, "graph", "main", 5, 4, reranker="cross_encoder", llm_client=llm
    )

    assert result.sub_queries == ["sub one", "sub two", "sub three"]
    assert [entity["name"] for entity in result.result.entities] == [
        "Entity main",
        "Entity sub one",
        "Entity sub two",
        "Entity sub three",
    ]
    assert [edge["uuid"] for edge in result.result.edges] == [
        "shared-edge",
        "main-edge",
        "sub one-edge",
        "sub two-edge",
        "sub three-edge",
    ]
    assert result.result.facts == [
        "Shared fact",
        "Fact for main",
        "Fact for sub one",
        "Fact for sub two",
        "Fact for sub three",
    ]
    assert result.degraded is False
    assert result.truncated is False

    assert {call["query"] for call in zep.graph.calls} == {
        "main",
        "sub one",
        "sub two",
        "sub three",
    }
    assert len(zep.graph.calls) == 8
    assert {call["reranker"] for call in zep.graph.calls} == {"cross_encoder"}
    assert {call["limit"] for call in zep.graph.calls if call["scope"] == "edges"} == {5}
    assert {call["limit"] for call in zep.graph.calls if call["scope"] == "nodes"} == {4}


def test_insight_search_falls_back_when_generation_fails(zep):
    zep.graph.responder = _basic_responder

    result = insight_search(
        zep, "graph", "refund", 5, 4, llm_client=_FailingLLM()
    )

    assert result.sub_queries == []
    assert result.degraded is True
    assert result.truncated is False
    assert [entity["name"] for entity in result.result.entities] == ["Refund policy"]
    assert [call["query"] for call in zep.graph.calls] == ["refund", "refund"]


def test_insight_search_ignores_unusable_generated_queries(zep):
    zep.graph.responder = _basic_responder
    llm = _SubQueryLLM([1, "", "refund", "   ", "refund flow"])

    result = insight_search(
        zep, "graph", "refund", 5, 4, llm_client=llm
    )

    assert result.sub_queries == ["refund flow"]
    assert result.degraded is False
    assert len(zep.graph.calls) == 4


def test_insight_search_degrades_when_a_sub_query_fails(zep):
    def responder(query, scope):
        if query == "sub one":
            raise RuntimeError("sub query failed")
        return _per_query_responder(query, scope)

    zep.graph.responder = responder

    result = insight_search(
        zep, "graph", "main", 5, 4, llm_client=_SubQueryLLM(["sub one", "sub two"])
    )

    assert result.sub_queries == ["sub one", "sub two"]
    assert result.degraded is True
    assert [entity["name"] for entity in result.result.entities] == [
        "Entity main",
        "Entity sub two",
    ]
    assert [edge["uuid"] for edge in result.result.edges] == [
        "shared-edge",
        "main-edge",
        "sub two-edge",
    ]


def test_insight_search_raises_when_the_question_fails(zep):
    def responder(query, scope):
        if query == "main":
            raise RuntimeError("main query failed")
        return _per_query_responder(query, scope)

    zep.graph.responder = responder

    with pytest.raises(RuntimeError):
        insight_search(
            zep, "graph", "main", 5, 4, llm_client=_SubQueryLLM(["sub"])
        )


def test_insight_search_caps_the_merged_output(zep):
    def many(query, scope):
        if scope == "edges":
            return [
                _edge(f"{query}-edge-{index}", f"{query} fact {index}")
                for index in range(50)
            ], None
        return None, [
            _node(f"{query}-node-{index}", f"{query} entity {index}")
            for index in range(30)
        ]

    zep.graph.responder = many

    result = insight_search(
        zep, "graph", "main", 5, 4, llm_client=_SubQueryLLM(["sub"])
    )

    assert len(result.result.entities) == MAX_MERGED_ENTITIES
    assert len(result.result.edges) == MAX_MERGED_EDGES
    assert result.truncated is True
    assert result.sub_queries == ["sub"]


# ---- Composition ----

def test_hybrid_search_then_expand_neighbors_adds_the_one_hop_edges(zep):
    zep.graph.responder = lambda query, scope: (
        ([_edge("edge-1", "Refund policy constrains the refund flow", source="node-1", target="node-2")], None)
        if scope == "edges"
        else (None, [_node("node-1", "Refund policy")])
    )
    zep.graph.node.by_node = {
        "node-1": [_edge("edge-2", "Refund policy requires manager approval", source="node-1", target="node-3")],
    }

    base = hybrid_search(zep, "graph", "refund", 10, 5)
    seeds = [entity["uuid"] for entity in base.entities]
    for edge in base.edges:
        seeds.extend((edge["source_node_uuid"], edge["target_node_uuid"]))
    expansion = expand_neighbors(zep, seeds)

    base_uuids = {edge["uuid"] for edge in base.edges}
    added = [edge for edge in expansion.edges if edge["uuid"] not in base_uuids]

    assert expansion.seed_uuids == ["node-1", "node-2"]
    assert [edge["uuid"] for edge in added] == ["edge-2"]
    assert added[0]["seed_uuid"] == "node-1" and added[0]["hop"] == 1


# ---- insight_forge ----

class _RecordingLLM(_SubQueryLLM):
    def __init__(self, queries):
        super().__init__(queries)
        self.messages = []

    def chat_json_with_retry(self, messages, *args, **kwargs):
        self.messages.append(messages)
        return {"queries": self.queries}


def _forge_responder(query, scope):
    if scope == "edges":
        return [
            _edge("edge-1", "Customer approves the refund proposal", name="APPROVES", source="node-1", target="node-2"),
            _edge("edge-2", "Refund policy limits refunds to 30 days", name="LIMITS", source="node-3", target="node-2"),
        ], None
    return None, [_node("node-1", "Customer", summary="Pays for orders", labels=["Entity", "Stakeholder"])]


def test_insight_search_passes_the_context_to_sub_query_generation(zep):
    zep.graph.responder = _basic_responder
    llm = _RecordingLLM(["refund window"])

    insight_search(zep, "graph", "refund", 5, 4, llm_client=llm, context="  A shop  selling shoes ")

    assert llm.messages[0][1]["content"] == "Project background: A shop selling shoes\n\nQuestion: refund"


def test_insight_search_without_context_sends_only_the_question(zep):
    zep.graph.responder = _basic_responder
    llm = _RecordingLLM(["refund window"])

    insight_search(zep, "graph", "refund", 5, 4, llm_client=llm)

    assert llm.messages[0][1]["content"] == "refund"


def test_insight_forge_reads_endpoint_entities_and_builds_facts_and_chains(zep):
    zep.graph.responder = _forge_responder
    zep.graph.node.details = {
        "node-2": _node("node-2", "Refund proposal", labels=["Entity", "Requirement"]),
        "node-3": _node("node-3", "Refund policy", labels=["Entity", "BusinessRule"]),
    }

    result = insight_forge(zep, "graph", "refund approval", 5, 4, llm_client=_SubQueryLLM([]))

    assert sorted(zep.graph.node.detail_calls) == ["node-2", "node-3"]
    assert [entity["name"] for entity in result.entities] == ["Customer", "Refund proposal", "Refund policy"]
    by_name = {entity["name"]: entity for entity in result.entities}
    assert by_name["Customer"]["type"] == "Stakeholder"
    assert by_name["Customer"]["related_facts"] == ["Customer approves the refund proposal"]
    assert by_name["Refund proposal"]["related_facts"] == [
        "Customer approves the refund proposal",
        "Refund policy limits refunds to 30 days",
    ]
    assert result.relationship_chains == [
        "Customer --[APPROVES]--> Refund proposal",
        "Refund policy --[LIMITS]--> Refund proposal",
    ]
    assert result.facts == ["Customer approves the refund proposal", "Refund policy limits refunds to 30 days"]
    assert result.degraded is False
    assert result.truncated is False


def test_insight_forge_caps_endpoint_reads_and_flags_truncation(zep):
    zep.graph.responder = _forge_responder
    zep.graph.node.details = {"node-2": _node("node-2", "Refund proposal")}

    result = insight_forge(zep, "graph", "refund", 5, 4, llm_client=_SubQueryLLM([]), max_entities=2)

    assert zep.graph.node.detail_calls == ["node-2"]
    assert [entity["name"] for entity in result.entities] == ["Customer", "Refund proposal"]
    assert result.relationship_chains == ["Customer --[APPROVES]--> Refund proposal"]
    assert result.truncated is True


def test_insight_forge_skips_an_unreadable_endpoint_and_flags_degraded(zep):
    zep.graph.responder = _forge_responder
    zep.graph.node.details = {"node-2": _node("node-2", "Refund proposal")}
    zep.graph.node.detail_errors = {"node-3"}

    result = insight_forge(zep, "graph", "refund", 5, 4, llm_client=_SubQueryLLM([]))

    assert [entity["name"] for entity in result.entities] == ["Customer", "Refund proposal"]
    assert result.degraded is True


def test_insight_forge_raises_when_the_question_fails(zep):
    zep.graph.error = RuntimeError("zep down")

    with pytest.raises(RuntimeError):
        insight_forge(zep, "graph", "refund", 5, 4, llm_client=_SubQueryLLM([]))


# ---- panorama_search ----

@pytest.fixture()
def full_graph(monkeypatch):
    """Serves fixed node and edge lists in place of the paged full-graph reads."""
    graph = {"nodes": [], "edges": [], "max_items": []}

    def nodes(client, graph_id, max_items=None):
        graph["max_items"].append(max_items)
        return graph["nodes"][:max_items]

    def edges(client, graph_id, max_items=None):
        graph["max_items"].append(max_items)
        return graph["edges"][:max_items]

    monkeypatch.setattr("app.services.graph_search.fetch_all_nodes", nodes)
    monkeypatch.setattr("app.services.graph_search.fetch_all_edges", edges)
    return graph


def test_panorama_splits_current_and_historical_facts_ranked_by_the_query(zep, full_graph):
    full_graph["nodes"] = [
        _node("node-1", "Customer", summary="Places orders", labels=["Entity", "Stakeholder"]),
        _node("node-2", "Refund policy", summary="Rules for refunds", labels=["Entity", "BusinessRule"]),
        _node("node-3", "Warehouse", labels=["Entity"]),
    ]
    full_graph["edges"] = [
        _edge("edge-1", "Warehouse ships parcels daily", name="SHIPS", source="node-3", target="node-1"),
        _edge("edge-2", "Customer may request a refund", name="REQUESTS", source="node-1", target="node-2"),
        _edge("edge-3", "Customer may request a refund", name="REQUESTS", source="node-1", target="node-2"),
        _edge(
            "edge-4",
            "Refunds were allowed for 14 days",
            name="LIMITS",
            source="node-2",
            target="node-1",
            valid_at="2026-01-01",
            invalid_at="2026-03-01",
        ),
        _edge("edge-5", "", source="node-1", target="node-2"),
    ]

    result = panorama_search(zep, "graph", "refund policy")

    assert [fact["fact"] for fact in result.active_facts] == [
        "Customer may request a refund",
        "Warehouse ships parcels daily",
    ]
    assert result.active_facts[0]["from"] == "Customer" and result.active_facts[0]["to"] == "Refund policy"
    assert [fact["fact"] for fact in result.historical_facts] == ["Refunds were allowed for 14 days"]
    assert result.historical_facts[0]["invalid_at"] == "2026-03-01"
    assert [entity["name"] for entity in result.entities] == ["Refund policy"]
    assert result.entity_types == {"Stakeholder": 1, "BusinessRule": 1}
    assert (result.total_nodes, result.total_edges) == (3, 5)
    assert (result.active_count, result.historical_count) == (2, 1)
    assert result.truncated is False


def test_panorama_drops_history_when_expired_facts_are_excluded(zep, full_graph):
    full_graph["edges"] = [
        _edge("edge-1", "Refund window is 30 days"),
        _edge("edge-2", "Refund window was 14 days", expired_at="2026-02-01"),
    ]

    result = panorama_search(zep, "graph", "refund", include_expired=False)

    assert [fact["fact"] for fact in result.active_facts] == ["Refund window is 30 days"]
    assert result.historical_facts == []
    assert result.historical_count == 1


def test_panorama_limits_each_list_and_flags_a_capped_read(zep, full_graph):
    full_graph["edges"] = [_edge(f"edge-{index}", f"Fact {index}") for index in range(5)]

    result = panorama_search(zep, "graph", "fact", limit=2, max_items=4)

    assert full_graph["max_items"] == [4, 4]
    assert len(result.active_facts) == 2
    assert result.active_count == 4
    assert result.truncated is True


def test_panorama_rejects_an_empty_query(zep, full_graph):
    with pytest.raises(ValueError):
        panorama_search(zep, "graph", "   ")
