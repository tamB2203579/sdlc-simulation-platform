"""Agent tool API routes: stateless knowledge-graph and meeting-transcript reads for an external AI agent."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from flask import Blueprint, jsonify, request

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager
from app.services.graph_search import add_neighbors, hybrid_search, insight_forge, panorama_search
from app.services.meeting.run_state import RunStore
from app.services.meeting.srs import SRS_ACTION_VALUES
from app.services.meeting.transcript import Utterance, lookup_utterances
from app.services.persona_generator import get_base_personas
from app.services.simulation_config_generator import normalize_role, role_group
from app.services.simulation_continuation import simulation_brief, simulation_graph_id
from app.utils.logger import get_logger
from app.utils.zep_client import get_zep_client

logger = get_logger(__name__)

agent_bp = Blueprint("agent", __name__, url_prefix="/api/agent")

DEFAULT_QUICK_LIMIT = 10
DEFAULT_EDGE_LIMIT = 15
DEFAULT_NODE_LIMIT = 10
MAX_EDGE_LIMIT = 50
DEFAULT_PANORAMA_LIMIT = 50
MAX_PANORAMA_LIMIT = 100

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
    """The simulation's or project's own graph; a bare graph_id is refused, since it could name any graph on the account."""
    simulation_id = str(data.get("simulation_id") or "").strip()
    if simulation_id:
        state = SimulationManager.get_simulation(simulation_id)
        if state is None:
            raise LookupError(f"Simulation {simulation_id} not found")
        graph_id = simulation_graph_id(state)
        if not graph_id:
            raise LookupError(f"Simulation {simulation_id} has no knowledge graph")
        return graph_id

    project_id = str(data.get("project_id") or "").strip()
    if project_id:
        project = ProjectManager.get_project(project_id)
        if project is None:
            raise LookupError(f"Project {project_id} not found")
        if not project.graph_id:
            raise LookupError(f"Project {project_id} has no knowledge graph")
        return project.graph_id

    raise ValueError("simulation_id or project_id is required")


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


def _graph_request(data: Dict[str, Any]) -> tuple[str, str]:
    """The graph to search and the trimmed query of a graph tool request."""
    graph_id = _resolve_graph_id(data)
    query = str(data.get("query") or "").strip()
    if not query:
        raise ValueError("query is required")
    return graph_id, query


def _project_background(data: Dict[str, Any]) -> str:
    """The project's simulation requirement, used to steer sub-query generation."""
    simulation_id = str(data.get("simulation_id") or "").strip()
    state = SimulationManager.get_simulation(simulation_id) if simulation_id else None
    project_id = str(data.get("project_id") or "").strip() or (state.project_id if state is not None else "")
    project = ProjectManager.get_project(project_id) if project_id else None
    return simulation_brief(state, project) if state is not None or project is not None else ""


def _graph_failure(error: Exception, graph_id: str, operation: str):
    """The failure response for an error raised while reading a graph."""
    if isinstance(error, ValueError):
        return _failure(str(error), 400)
    if getattr(error, "status_code", None) == 404:
        return _failure(f"Knowledge graph {graph_id} not found", 404)
    logger.exception("%s failed for graph %s", operation, graph_id)
    return _failure(f"{operation} failed", 502)


def _constraints(entities: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "entities": [entity for entity in entities if _is_constraint_entity(entity)],
        "edges": [edge for edge in edges if _is_constraint_edge(edge)],
    }


@agent_bp.post("/tools/quick_search")
def quick_search():
    """One hybrid search of a Zep graph's edges and entities, for a single specific fact.

    Body:
        graph_id: required unless simulation_id or project_id is given
        query: required natural-language search string
        limit: optional 1-50 edges, defaults to 10
        include_neighbors: optional boolean, defaults to false; adds the edges one hop
            around the matched entities and edge endpoints
    """
    data = _json_body()
    if data is None:
        return _failure("A JSON object body is required.", 400)

    try:
        graph_id, query = _graph_request(data)
        limit = _bounded_int(data, "limit", DEFAULT_QUICK_LIMIT, MAX_EDGE_LIMIT)
        include_neighbors = _boolean(data, "include_neighbors", False)
    except ValueError as error:
        return _failure(str(error), 400)
    except LookupError as error:
        return _failure(str(error), 404)

    if not Config.ZEP_API_KEY:
        return _failure("ZEP_API_KEY is not configured", 500)

    try:
        client = get_zep_client(Config.ZEP_API_KEY)
        result = hybrid_search(
            client,
            graph_id,
            query,
            limit,
            DEFAULT_NODE_LIMIT,
            reranker="cross_encoder",
            parallel=True,
            operation="agent quick search",
        )
        neighbors = add_neighbors(client, result, operation="agent graph neighborhood") if include_neighbors else None
    except Exception as error:
        return _graph_failure(error, graph_id, "Quick search")

    return jsonify({
        "success": True,
        "data": {
            "graph_id": graph_id,
            "query": query,
            "facts": result.facts,
            "entities": result.entities,
            "edges": result.edges,
            "neighbors": neighbors,
            "constraints": _constraints(result.entities, result.edges),
        },
    })


@agent_bp.post("/tools/insight_forge")
def insight_forge_search():
    """Deep search: LLM sub-queries, merged results, endpoint entities with their facts and relation chains.

    Body:
        graph_id: required unless simulation_id or project_id is given
        query: required natural-language question
        report_context: optional text about what the answer is for; it and the project's
            simulation requirement steer sub-query generation
    """
    data = _json_body()
    if data is None:
        return _failure("A JSON object body is required.", 400)

    try:
        graph_id, query = _graph_request(data)
        report_context = data.get("report_context")
        if report_context is not None and not isinstance(report_context, str):
            raise ValueError("report_context must be a string")
    except ValueError as error:
        return _failure(str(error), 400)
    except LookupError as error:
        return _failure(str(error), 404)

    if not Config.ZEP_API_KEY:
        return _failure("ZEP_API_KEY is not configured", 500)

    context = "\n".join(part for part in (_project_background(data), report_context or "") if part.strip())
    try:
        result = insight_forge(
            get_zep_client(Config.ZEP_API_KEY),
            graph_id,
            query,
            DEFAULT_EDGE_LIMIT,
            DEFAULT_NODE_LIMIT,
            reranker="cross_encoder",
            context=context,
            operation="agent insight forge",
        )
    except Exception as error:
        return _graph_failure(error, graph_id, "Insight forge")

    return jsonify({
        "success": True,
        "data": {
            "graph_id": graph_id,
            "query": query,
            "sub_queries": result.sub_queries,
            "degraded": result.degraded,
            "truncated": result.truncated,
            "facts": result.facts,
            "entities": result.entities,
            "edges": result.edges,
            "relationship_chains": result.relationship_chains,
            "constraints": _constraints(result.entities, result.edges),
        },
    })


@agent_bp.post("/tools/panorama_search")
def panorama():
    """Whole-graph view: current and historical facts plus matching entities, ranked by the query.

    Body:
        graph_id: required unless simulation_id or project_id is given
        query: required; ranks the facts and entities, it does not filter them
        include_expired: optional boolean, defaults to true
        limit: optional 1-100 facts per list, defaults to 50
    """
    data = _json_body()
    if data is None:
        return _failure("A JSON object body is required.", 400)

    try:
        graph_id, query = _graph_request(data)
        include_expired = _boolean(data, "include_expired", True)
        limit = _bounded_int(data, "limit", DEFAULT_PANORAMA_LIMIT, MAX_PANORAMA_LIMIT)
    except ValueError as error:
        return _failure(str(error), 400)
    except LookupError as error:
        return _failure(str(error), 404)

    if not Config.ZEP_API_KEY:
        return _failure("ZEP_API_KEY is not configured", 500)

    try:
        result = panorama_search(
            get_zep_client(Config.ZEP_API_KEY),
            graph_id,
            query,
            include_expired=include_expired,
            limit=limit,
        )
    except Exception as error:
        return _graph_failure(error, graph_id, "Panorama search")

    return jsonify({
        "success": True,
        "data": {
            "graph_id": graph_id,
            "query": query,
            "active_facts": result.active_facts,
            "historical_facts": result.historical_facts,
            "entities": result.entities,
            "entity_types": result.entity_types,
            "counts": {
                "nodes": result.total_nodes,
                "edges": result.total_edges,
                "active_facts": result.active_count,
                "historical_facts": result.historical_count,
            },
            "truncated": result.truncated,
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
            f"Unknown role(s): {', '.join(unknown_roles)}. "
            f"Use one of: {', '.join(persona.role for persona in get_base_personas())}.",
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
