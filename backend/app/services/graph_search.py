"""Graph retrieval over a Zep graph: hybrid search, one-hop expansion and multi-query insight mode."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import logging
from typing import Any, Dict, List, Optional, Sequence

from app.utils.llm_client import LLMClient
from app.utils.zep_client import call_zep_read_with_retry, normalize_zep_search_limit, normalize_zep_search_query

logger = logging.getLogger(__name__)

# One hop is enough to connect a fact to its rules; deeper walks become the whole graph.
MAX_NEIGHBOR_SEEDS = 5
MAX_NEIGHBOR_EDGES = 20
MAX_NEIGHBOR_WORKERS = 4

# rrf is fast; cross_encoder reorders the candidates with a model and costs more.
SEARCH_RERANKERS = ("rrf", "cross_encoder")

# Insight mode: a few short sub-queries, merged under caps so the prompt stays small.
MAX_SUB_QUERIES = 3
MAX_SUB_QUERY_CHARS = 200
MAX_MERGED_ENTITIES = 20
MAX_MERGED_EDGES = 40
MAX_QUERY_WORKERS = 3

QUERY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["queries"],
    "properties": {
        "queries": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                f"At most {MAX_SUB_QUERIES} short knowledge-graph search queries, "
                "each covering a different aspect of the question."
            ),
        },
    },
}


@dataclass
class GraphSearchResult:
    """Facts of the matching edges, without repeats, the matching entities and the edge details."""

    facts: List[str] = field(default_factory=list)
    entities: List[Dict[str, Any]] = field(default_factory=list)
    edges: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class NeighborhoodResult:
    """One-hop edges around the seed nodes, each tagged with the seed it was reached from."""

    edges: List[Dict[str, Any]] = field(default_factory=list)
    seed_uuids: List[str] = field(default_factory=list)
    truncated: bool = False


@dataclass
class InsightSearchResult:
    """The merged search result plus what the sub-query generation actually did."""

    result: GraphSearchResult
    sub_queries: List[str] = field(default_factory=list)
    degraded: bool = False
    truncated: bool = False


def _timestamp(value: Any) -> Any:
    return str(value) if value else None


def _episodes(edge: Any) -> List[str]:
    episodes = getattr(edge, "episodes", None) or getattr(edge, "episode_ids", None)
    if not episodes:
        return []
    if not isinstance(episodes, list):
        return [str(episodes)]
    return [str(episode) for episode in episodes]


def _entity(node: Any) -> Dict[str, Any]:
    return {
        "uuid": str(getattr(node, "uuid_", None) or getattr(node, "uuid", None) or ""),
        "name": str(getattr(node, "name", "") or "").strip(),
        "summary": str(getattr(node, "summary", "") or "").strip(),
        "labels": list(getattr(node, "labels", None) or []),
        "attributes": dict(getattr(node, "attributes", None) or {}),
    }


def _edge(edge: Any) -> Dict[str, Any]:
    name = str(getattr(edge, "name", "") or "").strip()
    expired_at = getattr(edge, "expired_at", None)
    return {
        "uuid": str(getattr(edge, "uuid_", None) or getattr(edge, "uuid", None) or ""),
        "name": name,
        "fact": str(getattr(edge, "fact", "") or "").strip(),
        "fact_type": str(getattr(edge, "fact_type", "") or name),
        "source_node_uuid": str(getattr(edge, "source_node_uuid", "") or ""),
        "target_node_uuid": str(getattr(edge, "target_node_uuid", "") or ""),
        "attributes": dict(getattr(edge, "attributes", None) or {}),
        "valid_at": _timestamp(getattr(edge, "valid_at", None)),
        "invalid_at": _timestamp(getattr(edge, "invalid_at", None)),
        "expired_at": _timestamp(expired_at),
        "active": not expired_at,
        "episodes": _episodes(edge),
    }


def hybrid_search(
    zep_client: Any,
    graph_id: str,
    query: str,
    edge_limit: int,
    node_limit: int,
    *,
    reranker: str = "rrf",
    parallel: bool = False,
    operation: str = "graph search",
) -> GraphSearchResult:
    """Search edges then nodes; read errors that outlast the retries are raised.

    A limit of 0 skips that scope: edge_limit=0 searches nodes only, for callers that need entities alone.
    """
    if reranker not in SEARCH_RERANKERS:
        raise ValueError(f"reranker must be one of: {', '.join(SEARCH_RERANKERS)}")
    query = normalize_zep_search_query(query)

    def search(scope: str, limit: int) -> Any:
        return call_zep_read_with_retry(
            lambda: zep_client.graph.search(
                graph_id=graph_id,
                query=query,
                scope=scope,
                limit=normalize_zep_search_limit(limit),
                reranker=reranker,
            ),
            operation_name=f"{operation} ({scope})",
        )

    if parallel:
        # Zep has no combined search, so both scopes run at once
        with ThreadPoolExecutor(max_workers=2) as pool:
            edge_future = pool.submit(search, "edges", edge_limit) if edge_limit > 0 else None
            node_future = pool.submit(search, "nodes", node_limit)
            edges = edge_future.result() if edge_future is not None else None
            nodes = node_future.result()
    else:
        edges = search("edges", edge_limit) if edge_limit > 0 else None
        nodes = search("nodes", node_limit)

    facts: List[str] = []
    edges_data: List[Dict[str, Any]] = []
    seen_edges: set[str] = set()
    for edge in getattr(edges, "edges", None) or []:
        fact = str(getattr(edge, "fact", "") or "").strip()
        if fact and fact not in facts:
            facts.append(fact)
        edge_data = _edge(edge)
        edge_key = edge_data["uuid"] or edge_data["fact"]
        if edge_key and edge_key not in seen_edges:
            seen_edges.add(edge_key)
            edges_data.append(edge_data)
    entities = [_entity(node) for node in getattr(nodes, "nodes", None) or [] if getattr(node, "name", None)]
    return GraphSearchResult(facts, entities, edges_data)


def _node_edges(zep_client: Any, node_uuid: str, operation: str) -> List[Any]:
    return call_zep_read_with_retry(
        lambda: zep_client.graph.node.get_edges(node_uuid),
        operation_name=f"{operation} ({node_uuid})",
    )


def expand_neighbors(
    zep_client: Any,
    seed_uuids: Sequence[str],
    *,
    max_seeds: int = MAX_NEIGHBOR_SEEDS,
    max_edges: int = MAX_NEIGHBOR_EDGES,
    parallel: bool = False,
    operation: str = "graph neighborhood",
) -> NeighborhoodResult:
    """Collect the edges incident to each seed node, deduplicated and capped.

    Zep exposes this per node, so every seed is one read; node uuids are graph-wide
    unique, hence no graph_id is needed here. Errors that outlast the retries are raised.
    """
    seeds = list(dict.fromkeys(uuid for uuid in seed_uuids if uuid))[:max_seeds]
    if not seeds:
        return NeighborhoodResult()

    if parallel and len(seeds) > 1:
        with ThreadPoolExecutor(max_workers=min(len(seeds), MAX_NEIGHBOR_WORKERS)) as pool:
            adjacent = list(pool.map(lambda seed: _node_edges(zep_client, seed, operation), seeds))
    else:
        adjacent = [_node_edges(zep_client, seed, operation) for seed in seeds]

    edges: List[Dict[str, Any]] = []
    seen_keys: set[str] = set()
    seen_facts: set[str] = set()
    truncated = False
    for seed, node_edges in zip(seeds, adjacent):
        for edge in node_edges or []:
            edge_data = _edge(edge)
            edge_key = edge_data["uuid"] or edge_data["fact"]
            fact = edge_data["fact"]
            if not edge_key or edge_key in seen_keys or (fact and fact in seen_facts):
                continue
            if len(edges) >= max_edges:
                truncated = True
                break
            seen_keys.add(edge_key)
            if fact:
                seen_facts.add(fact)
            edge_data["seed_uuid"] = seed
            edge_data["hop"] = 1
            edges.append(edge_data)
        if truncated:
            break
    return NeighborhoodResult(edges=edges, seed_uuids=seeds, truncated=truncated)


def _clean_queries(raw: Any, original: str) -> List[str]:
    """Usable sub-queries: whitespace-collapsed, deduplicated against each other and the original."""
    if not isinstance(raw, list):
        return []
    seen = {" ".join(original.split()).casefold()}
    queries: List[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        candidate = " ".join(item.split())[:MAX_SUB_QUERY_CHARS]
        key = candidate.casefold()
        if not candidate or key in seen:
            continue
        seen.add(key)
        queries.append(candidate)
        if len(queries) >= MAX_SUB_QUERIES:
            break
    return queries


def _generate_sub_queries(llm_client: LLMClient, query: str) -> List[str]:
    response = llm_client.chat_json_with_retry(
        [
            {
                "role": "system",
                "content": (
                    "Turn one user question into short search queries for a knowledge graph of "
                    "business entities, requirements and constraints. Each query must target a "
                    "different aspect (actors, rules, data, processes). Keep names and domain "
                    "terms as written, and never repeat the original question."
                ),
            },
            {"role": "user", "content": query},
        ],
        json_schema=QUERY_SCHEMA,
        schema_name="graph_sub_queries",
        temperature=0.3,
        max_tokens=512,
    )
    return _clean_queries(response.get("queries"), query)


def _merge(results: List[GraphSearchResult]) -> tuple[GraphSearchResult, bool]:
    """Merge in query order, without repeating an entity or an edge, up to the output caps."""
    merged = GraphSearchResult()
    entity_keys: set[str] = set()
    edge_keys: set[str] = set()
    edge_facts: set[str] = set()
    facts: set[str] = set()
    truncated = False
    for result in results:
        for fact in result.facts:
            if fact and fact not in facts:
                facts.add(fact)
                merged.facts.append(fact)
        for entity in result.entities:
            key = entity.get("uuid") or entity.get("name")
            if not key or key in entity_keys:
                continue
            if len(merged.entities) >= MAX_MERGED_ENTITIES:
                truncated = True
                continue
            entity_keys.add(key)
            merged.entities.append(entity)
        for edge in result.edges:
            key = edge.get("uuid") or edge.get("fact")
            fact = edge.get("fact") or ""
            if not key or key in edge_keys or (fact and fact in edge_facts):
                continue
            if len(merged.edges) >= MAX_MERGED_EDGES:
                truncated = True
                continue
            edge_keys.add(key)
            if fact:
                edge_facts.add(fact)
                if fact not in facts:
                    facts.add(fact)
                    merged.facts.append(fact)
            merged.edges.append(edge)
    return merged, truncated


def insight_search(
    zep_client: Any,
    graph_id: str,
    query: str,
    edge_limit: int,
    node_limit: int,
    *,
    reranker: str = "rrf",
    llm_client: Optional[LLMClient] = None,
    operation: str = "graph insight search",
) -> InsightSearchResult:
    """Search the question plus up to three LLM-generated sub-queries, then merge.

    Sub-query generation or a failing sub-query degrades to what did work; a failing
    main query is raised. Each query runs in its own thread, so at most three Zep
    searches are in flight at once.
    """
    degraded = False
    sub_queries: List[str] = []
    try:
        sub_queries = _generate_sub_queries(llm_client or LLMClient(), query)
    except Exception as error:
        logger.warning("Sub-query generation failed, searching only the original query: %s", error)
        degraded = True

    def search(candidate: str, parallel: bool) -> GraphSearchResult:
        return hybrid_search(
            zep_client,
            graph_id,
            candidate,
            edge_limit,
            node_limit,
            reranker=reranker,
            parallel=parallel,
            operation=operation,
        )

    if not sub_queries:
        return InsightSearchResult(search(query, True), [], degraded)

    results: List[GraphSearchResult] = []
    with ThreadPoolExecutor(max_workers=min(len(sub_queries) + 1, MAX_QUERY_WORKERS)) as pool:
        jobs = [(query, pool.submit(search, query, False))]
        jobs.extend((candidate, pool.submit(search, candidate, False)) for candidate in sub_queries)
        for candidate, job in jobs:
            try:
                results.append(job.result())
            except Exception as error:
                if candidate == query:
                    raise
                logger.warning("Sub-query %r failed: %s", candidate, error)
                degraded = True

    merged, truncated = _merge(results)
    return InsightSearchResult(merged, sub_queries, degraded, truncated)
