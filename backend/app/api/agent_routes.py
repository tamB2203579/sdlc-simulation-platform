"""Agent tool API routes: knowledge-graph queries and meeting transcript lookups.

Both endpoints return the project's usual ``{success, data}`` envelope. They are
stateless reads meant to be registered as tools by an external AI agent.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from flask import Blueprint, jsonify, request

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager
from app.services.graph_search import (
    SEARCH_RERANKERS,
    expand_neighbors,
    hybrid_search,
    insight_search,
)
from app.services.meeting.run_state import RunStore
from app.services.meeting.srs import SRS_ACTION_VALUES
from app.services.meeting.transcript import Utterance, lookup_utterances
from app.services.simulation_config_generator import normalize_role, role_group
from app.utils.logger import get_logger
from app.utils.zep_client import get_zep_client

logger = get_logger(__name__)

agent_bp = Blueprint("agent", __name__, url_prefix="/api/agent")

DEFAULT_EDGE_LIMIT = 15
DEFAULT_NODE_LIMIT = 10
MAX_EDGE_LIMIT = 50
MAX_NODE_LIMIT = 50

SEARCH_MODES = ("hybrid", "insight")

DEFAULT_TRANSCRIPT_LIMIT = 50
MAX_TRANSCRIPT_LIMIT = 500

# Edge names/types and entity labels that mark a knowledge-graph item as a rule or constraint.
CONSTRAINT_EDGE_MARKERS = (
    "CONSTRAIN",
    "GOVERN",
    "REQUIRE",
    "MUST",
    "PROHIBIT",
    "LIMIT",
    "RESTRICT",
    "COMPLY",
    "VALIDATE",
)
CONSTRAINT_LABEL_MARKERS = (
    "constraint",
    "businessrule",
    "policy",
    "regulation",
    "compliance",
    "standard",
    "governance",
)


def _failure(message: str, status: int):
    """A failed agent tool call."""
    return jsonify({"success": False, "error": message}), status


def _json_body() -> Optional[Dict[str, Any]]:
    """The request body when it is a JSON object, else None."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _bounded_int(data: Dict[str, Any], field: str, default: int, maximum: int, *, minimum: int = 1) -> int:
    """An optional integer body field inside [minimum, maximum]."""
    value = data.get(field)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    if value < minimum or value > maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    return value


def _optional_bounded_int(data: Dict[str, Any], field: str, maximum: int, *, minimum: int = 0) -> Optional[int]:
    """An absent-or-None integer body field inside [minimum, maximum], else None."""
    if data.get(field) is None:
        return None
    return _bounded_int(data, field, minimum, maximum, minimum=minimum)


def _choice(data: Dict[str, Any], field: str, default: str, allowed: tuple[str, ...]) -> str:
    """An optional string body field restricted to ``allowed``."""
    value = data.get(field)
    if value is None:
        return default
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{field} must be one of: {', '.join(allowed)}")
    return value


def _boolean(data: Dict[str, Any], field: str, default: bool = False) -> bool:
    """An optional boolean body field."""
    value = data.get(field)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean")
    return value


def _string_list(data: Dict[str, Any], field: str) -> List[str]:
    """An optional list-of-strings body field, trimmed and without blanks."""
    value = data.get(field)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be a list of strings")
    return [item.strip() for item in value if item and item.strip()]


def _resolve_graph_id(data: Dict[str, Any]) -> str:
    """graph_id from the body, falling back to the simulation's or project's graph."""
    graph_id = str(data.get("graph_id") or "").strip()
    if graph_id:
        return graph_id

    simulation_id = str(data.get("simulation_id") or "").strip()
    if simulation_id:
        state = SimulationManager.get_simulation(simulation_id)
        if state is None:
            raise LookupError(f"Simulation {simulation_id} not found")
        if not state.graph_id:
            raise LookupError(f"Simulation {simulation_id} has no knowledge graph")
        return state.graph_id

    project_id = str(data.get("project_id") or "").strip()
    if project_id:
        project = ProjectManager.get_project(project_id)
        if project is None:
            raise LookupError(f"Project {project_id} not found")
        if not project.graph_id:
            raise LookupError(f"Project {project_id} has no knowledge graph")
        return project.graph_id

    raise ValueError("graph_id is required")


def _is_constraint_edge(edge: Dict[str, Any]) -> bool:
    """True when the edge's name or fact type is a rule/constraint relation."""
    marker = f"{edge.get('fact_type', '')} {edge.get('name', '')}".upper()
    return any(candidate in marker for candidate in CONSTRAINT_EDGE_MARKERS)


def _is_constraint_entity(entity: Dict[str, Any]) -> bool:
    """True when one of the entity's labels is a rule/constraint type."""
    labels = [str(label).casefold() for label in entity.get("labels") or []]
    return any(marker in label for label in labels for marker in CONSTRAINT_LABEL_MARKERS)


def _utterance_payload(utterance: Utterance) -> Dict[str, Any]:
    """One utterance plus its canonical role group."""
    payload = utterance.to_dict()
    payload["role_group"] = role_group(normalize_role(utterance.role))
    return payload


@agent_bp.post("/tools/query_knowledge_graph")
def query_knowledge_graph():
    """Hybrid search of a Zep graph's entities, edges and rule/constraint items.

    Body:
        graph_id: required unless simulation_id or project_id is given
        query: required natural-language search string
        edge_limit: optional 0-50, defaults to 15 (0 skips the edge search)
        node_limit: optional 1-50, defaults to 10
        mode: optional "hybrid" (default) or "insight"; insight splits a complex question
            into up to three LLM-generated sub-queries and merges the results
        reranker: optional "rrf" (default) or "cross_encoder"
        include_neighbors: optional boolean, defaults to false; adds the edges one hop
            around the top entities and the seed edge endpoints
    """
    data = _json_body()
    if data is None:
        return _failure("A JSON object body is required.", 400)

    try:
        graph_id = _resolve_graph_id(data)
        query = str(data.get("query") or "").strip()
        if not query:
            raise ValueError("query is required")
        edge_limit = _bounded_int(data, "edge_limit", DEFAULT_EDGE_LIMIT, MAX_EDGE_LIMIT, minimum=0)
        node_limit = _bounded_int(data, "node_limit", DEFAULT_NODE_LIMIT, MAX_NODE_LIMIT)
        mode = _choice(data, "mode", "hybrid", SEARCH_MODES)
        reranker = _choice(data, "reranker", "rrf", SEARCH_RERANKERS)
        include_neighbors = _boolean(data, "include_neighbors", False)
    except ValueError as error:
        return _failure(str(error), 400)
    except LookupError as error:
        return _failure(str(error), 404)

    if not Config.ZEP_API_KEY:
        return _failure("ZEP_API_KEY is not configured", 500)

    neighbors = {
        "requested": include_neighbors,
        "seed_nodes": 0,
        "edges_added": 0,
        "truncated": False,
    }
    try:
        client = get_zep_client(Config.ZEP_API_KEY)
        if mode == "insight":
            insight = insight_search(
                client,
                graph_id,
                query,
                edge_limit,
                node_limit,
                reranker=reranker,
                operation="agent graph insight",
            )
            result = insight.result
            insight_meta = {
                "sub_queries": insight.sub_queries,
                "degraded": insight.degraded,
                "truncated": insight.truncated,
            }
        else:
            result = hybrid_search(
                client,
                graph_id,
                query,
                edge_limit,
                node_limit,
                reranker=reranker,
                parallel=True,
                operation="agent knowledge graph query",
            )
            insight_meta = {"sub_queries": [], "degraded": False, "truncated": False}
        if include_neighbors:
            seeds = [entity["uuid"] for entity in result.entities]
            for edge in result.edges:
                seeds.extend((edge["source_node_uuid"], edge["target_node_uuid"]))
            expansion = expand_neighbors(
                client, seeds, parallel=True, operation="agent graph neighborhood"
            )
            existing_keys = {edge["uuid"] or edge["fact"] for edge in result.edges}
            existing_facts = {edge["fact"] for edge in result.edges if edge["fact"]}
            added = 0
            for edge in expansion.edges:
                key = edge["uuid"] or edge["fact"]
                if (
                    not key
                    or key in existing_keys
                    or (edge["fact"] and edge["fact"] in existing_facts)
                ):
                    continue
                existing_keys.add(key)
                if edge["fact"]:
                    existing_facts.add(edge["fact"])
                result.edges.append(edge)
                added += 1
            neighbors = {
                "requested": True,
                "seed_nodes": len(expansion.seed_uuids),
                "edges_added": added,
                "truncated": expansion.truncated,
            }
    except ValueError as error:
        return _failure(str(error), 400)
    except Exception as error:
        if getattr(error, "status_code", None) == 404:
            return _failure(f"Knowledge graph {graph_id} not found", 404)
        logger.exception("Knowledge graph query failed for graph %s", graph_id)
        return _failure("Knowledge graph query failed", 502)

    constraint_entities = [entity for entity in result.entities if _is_constraint_entity(entity)]
    constraint_edges = [edge for edge in result.edges if _is_constraint_edge(edge)]

    return jsonify({
        "success": True,
        "data": {
            "graph_id": graph_id,
            "query": query,
            "mode": mode,
            "insight": insight_meta,
            "entities": result.entities,
            "edges": result.edges,
            "neighbors": neighbors,
            "constraints": {
                "entities": constraint_entities,
                "edges": constraint_edges,
            },
            "counts": {
                "entities": len(result.entities),
                "edges": len(result.edges),
                "constraint_entities": len(constraint_entities),
                "constraint_edges": len(constraint_edges),
            },
        },
    })


@agent_bp.post("/tools/lookup_meeting_transcript")
def lookup_meeting_transcript():
    """Verbatim meeting statements and their evidence, read from the run's meeting.db.

    Body:
        simulation_id: required
        roles: optional role labels/aliases (Customer, BA, Domain Expert)
        actions: optional meeting actions, e.g. assert_constraint
        query: optional case-insensitive substring over statement/evidence/requirement
        post_id: optional requirement thread
        after_rowid / until_rowid: optional trace rowid bounds
        limit: optional 1-500, defaults to 50
        offset: optional, defaults to 0
    """
    data = _json_body()
    if data is None:
        return _failure("A JSON object body is required.", 400)

    simulation_id = str(data.get("simulation_id") or "").strip()
    if not simulation_id:
        return _failure("simulation_id is required", 400)
    if (
        not SimulationManager.is_valid_simulation_id(simulation_id)
        or SimulationManager.get_simulation(simulation_id) is None
    ):
        return _failure(f"Simulation {simulation_id} not found", 404)

    try:
        roles = _string_list(data, "roles")
        actions = _string_list(data, "actions")
        post_id = _optional_bounded_int(data, "post_id", 2**31 - 1, minimum=1)
        after_rowid = _bounded_int(data, "after_rowid", 0, 2**62, minimum=0)
        until_rowid = _optional_bounded_int(data, "until_rowid", 2**62)
        limit = _bounded_int(data, "limit", DEFAULT_TRANSCRIPT_LIMIT, MAX_TRANSCRIPT_LIMIT)
        offset = _bounded_int(data, "offset", 0, 2**31 - 1, minimum=0)
    except ValueError as error:
        return _failure(str(error), 400)

    unknown_actions = [action for action in actions if action not in SRS_ACTION_VALUES]
    if unknown_actions:
        return _failure(f"Unknown action(s): {', '.join(unknown_actions)}", 400)
    unknown_roles = [role for role in roles if role_group(normalize_role(role)) is None]
    if unknown_roles:
        return _failure(
            f"Unknown role(s): {', '.join(unknown_roles)}. Use Customer, BA or Domain Expert.",
            400,
        )

    query = data.get("query")
    if query is not None and not isinstance(query, str):
        return _failure("query must be a string", 400)

    store = RunStore(SimulationManager.sim_dir(simulation_id))
    if not os.path.exists(store.db_path):
        return _failure(f"Meeting transcript not found for simulation {simulation_id}", 404)

    utterances, total = lookup_utterances(
        store.db_path,
        roles=roles,
        actions=actions,
        post_id=post_id,
        query=query,
        after_rowid=after_rowid,
        until_rowid=until_rowid,
        limit=limit,
        offset=offset,
    )

    return jsonify({
        "success": True,
        "data": {
            "simulation_id": simulation_id,
            "filters": {
                "roles": roles or None,
                "actions": actions or None,
                "post_id": post_id,
                "query": query,
                "after_rowid": after_rowid,
                "until_rowid": until_rowid,
            },
            "total": total,
            "returned": len(utterances),
            "limit": limit,
            "offset": offset,
            "utterances": [_utterance_payload(utterance) for utterance in utterances],
        },
    })
