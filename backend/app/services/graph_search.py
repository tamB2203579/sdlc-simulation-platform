"""Graph retrieval over a Zep graph: hybrid search, one-hop expansion, insight forge and panorama search."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import logging
from typing import Any, Dict, List, Optional, Sequence

from app.utils.llm_client import LLMClient
from app.utils.zep_client import (
    call_zep_read_with_retry,
    fetch_all_edges,
    fetch_all_nodes,
    normalize_zep_search_limit,
    normalize_zep_search_query,
)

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
MAX_CONTEXT_CHARS = 1000

# Insight forge: edge endpoints are read as entities up to a cap, each with a few of its facts.
MAX_INSIGHT_ENTITIES = 20
MAX_ENTITY_FACTS = 5
MAX_NODE_WORKERS = 4

# Panorama reads the whole graph; the cap keeps a very large graph from stalling a tool call.
MAX_PANORAMA_ITEMS = 2000
GENERIC_LABELS = ("Entity", "Node")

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


@dataclass
class InsightForgeResult:
    """Insight search result plus the entities behind its edges and the relation chains between them."""

    sub_queries: List[str] = field(default_factory=list)
    facts: List[str] = field(default_factory=list)
    entities: List[Dict[str, Any]] = field(default_factory=list)
    edges: List[Dict[str, Any]] = field(default_factory=list)
    relationship_chains: List[str] = field(default_factory=list)
    degraded: bool = False
    truncated: bool = False


@dataclass
class PanoramaResult:
    """Whole-graph view ranked by the query: current facts, historical facts and matching entities."""

    active_facts: List[Dict[str, Any]] = field(default_factory=list)
    historical_facts: List[Dict[str, Any]] = field(default_factory=list)
    entities: List[Dict[str, Any]] = field(default_factory=list)
    entity_types: Dict[str, int] = field(default_factory=dict)
    total_nodes: int = 0
    total_edges: int = 0
    active_count: int = 0
    historical_count: int = 0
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
    """Search edges then nodes (a limit of 0 skips that scope); errors that outlast the retries are raised."""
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
    """Edges incident to each seed node, deduplicated and capped; one Zep read per seed."""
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


def add_neighbors(zep_client: Any, result: GraphSearchResult, *, operation: str = "graph neighborhood") -> Dict[str, Any]:
    """Append the edges one hop around the result's entities and edge endpoints; returns what was added."""
    seeds = [entity["uuid"] for entity in result.entities]
    for edge in result.edges:
        seeds.extend((edge["source_node_uuid"], edge["target_node_uuid"]))
    expansion = expand_neighbors(zep_client, seeds, parallel=True, operation=operation)
    keys = {edge["uuid"] or edge["fact"] for edge in result.edges}
    added = 0
    for edge in expansion.edges:
        key = edge["uuid"] or edge["fact"]
        if key in keys or (edge["fact"] and edge["fact"] in result.facts):
            continue
        keys.add(key)
        result.edges.append(edge)
        if edge["fact"]:
            result.facts.append(edge["fact"])
        added += 1
    return {"seed_nodes": len(expansion.seed_uuids), "edges_added": added, "truncated": expansion.truncated}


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


def _generate_sub_queries(llm_client: LLMClient, query: str, context: str = "") -> List[str]:
    background = " ".join(context.split())[:MAX_CONTEXT_CHARS]
    prompt = f"Project background: {background}\n\nQuestion: {query}" if background else query
    response = llm_client.chat_json_with_retry(
        [
            {
                "role": "system",
                "content": (
                    "Decompose the user question into up to 3 short search queries for a knowledge "
                    "graph of the project's entities and the relationships between them. Each query "
                    "must isolate a distinct dimension of the question, such as who or what is "
                    "involved, the rules and constraints, the data, or the processes. Pick only the "
                    "dimensions the question touches; fewer good queries beat padded ones. "
                    "Preserve exact entity names and domain terms verbatim. Never repeat or "
                    "merely paraphrase the original question or another query. The project "
                    "background, when given, is only domain context for disambiguation: do not "
                    "take search terms from it or write queries about the background itself."
                ),
            },
            {"role": "user", "content": prompt},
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
    context: str = "",
    operation: str = "graph insight search",
) -> InsightSearchResult:
    """Search the question plus up to three LLM sub-queries in parallel and merge; only a failing main query raises."""
    degraded = False
    sub_queries: List[str] = []
    try:
        sub_queries = _generate_sub_queries(llm_client or LLMClient(), query, context)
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


def _entity_type(labels: Sequence[str]) -> str:
    return next((label for label in labels if label not in GENERIC_LABELS), "")


def _node_detail(zep_client: Any, node_uuid: str, operation: str) -> Optional[Dict[str, Any]]:
    node = call_zep_read_with_retry(
        lambda: zep_client.graph.node.get(uuid_=node_uuid),
        operation_name=f"{operation} ({node_uuid})",
    )
    return _entity(node) if node is not None and getattr(node, "name", None) else None


def insight_forge(
    zep_client: Any,
    graph_id: str,
    query: str,
    edge_limit: int,
    node_limit: int,
    *,
    reranker: str = "rrf",
    llm_client: Optional[LLMClient] = None,
    context: str = "",
    max_entities: int = MAX_INSIGHT_ENTITIES,
    operation: str = "graph insight forge",
) -> InsightForgeResult:
    """Insight search plus the endpoint entities tied to their facts; an unreadable endpoint marks the result degraded."""
    insight = insight_search(
        zep_client,
        graph_id,
        query,
        edge_limit,
        node_limit,
        reranker=reranker,
        llm_client=llm_client,
        context=context,
        operation=operation,
    )
    result = insight.result
    degraded = insight.degraded
    truncated = insight.truncated

    entities = list(result.entities)
    known = {entity["uuid"] for entity in entities if entity["uuid"]}
    endpoints = list(
        dict.fromkeys(
            uuid
            for edge in result.edges
            for uuid in (edge["source_node_uuid"], edge["target_node_uuid"])
            if uuid and uuid not in known
        )
    )
    room = max(max_entities - len(entities), 0)
    if len(endpoints) > room:
        truncated = True
        endpoints = endpoints[:room]

    if endpoints:
        with ThreadPoolExecutor(max_workers=min(len(endpoints), MAX_NODE_WORKERS)) as pool:
            jobs = [pool.submit(_node_detail, zep_client, uuid, operation) for uuid in endpoints]
            for uuid, job in zip(endpoints, jobs):
                try:
                    entity = job.result()
                except Exception as error:
                    logger.warning("Entity %s could not be read: %s", uuid, error)
                    degraded = True
                    continue
                if entity is not None:
                    entities.append(entity)

    names = {entity["uuid"]: entity["name"] for entity in entities if entity["uuid"]}

    insights: List[Dict[str, Any]] = []
    for entity in entities:
        uuid = entity["uuid"]
        name = entity["name"].casefold()
        related = [
            edge["fact"]
            for edge in result.edges
            if edge["fact"] and uuid and uuid in (edge["source_node_uuid"], edge["target_node_uuid"])
        ]
        related.extend(fact for fact in result.facts if name and name in fact.casefold())
        insights.append(
            {
                **entity,
                "type": _entity_type(entity["labels"]),
                "related_facts": list(dict.fromkeys(related))[:MAX_ENTITY_FACTS],
            }
        )

    chains: List[str] = []
    for edge in result.edges:
        source = names.get(edge["source_node_uuid"])
        target = names.get(edge["target_node_uuid"])
        if not source or not target:
            continue
        chain = f"{source} --[{edge['name'] or edge['fact_type'] or 'RELATED'}]--> {target}"
        if chain not in chains:
            chains.append(chain)

    return InsightForgeResult(
        sub_queries=insight.sub_queries,
        facts=result.facts,
        entities=insights,
        edges=result.edges,
        relationship_chains=chains,
        degraded=degraded,
        truncated=truncated,
    )


def _relevance(text: str, phrase: str, keywords: Sequence[str]) -> int:
    """Keyword overlap score: the whole query counts 100, each query word 10."""
    lowered = text.casefold()
    score = 100 if phrase in lowered else 0
    return score + 10 * sum(1 for keyword in keywords if keyword in lowered)


def panorama_search(
    zep_client: Any,
    graph_id: str,
    query: str,
    *,
    include_expired: bool = True,
    limit: int = 50,
    max_items: int = MAX_PANORAMA_ITEMS,
) -> PanoramaResult:
    """Read the whole graph, split current from historical facts and rank both; truncated past max_items."""
    phrase = normalize_zep_search_query(query).casefold()
    keywords = [word for word in phrase.replace(",", " ").replace("，", " ").split() if len(word) > 1]

    with ThreadPoolExecutor(max_workers=2) as pool:
        nodes_future = pool.submit(fetch_all_nodes, zep_client, graph_id, max_items=max_items)
        edges_future = pool.submit(fetch_all_edges, zep_client, graph_id, max_items=max_items)
        nodes = nodes_future.result()
        edges = edges_future.result()

    entities = [_entity(node) for node in nodes if getattr(node, "name", None)]
    names = {entity["uuid"]: entity["name"] for entity in entities if entity["uuid"]}

    entity_types: Dict[str, int] = {}
    for entity in entities:
        entity_type = _entity_type(entity["labels"])
        if entity_type:
            entity_types[entity_type] = entity_types.get(entity_type, 0) + 1

    active: List[tuple[int, Dict[str, Any]]] = []
    historical: List[tuple[int, Dict[str, Any]]] = []
    seen_facts: set[str] = set()
    for raw in edges:
        edge = _edge(raw)
        fact = edge["fact"]
        if not fact or fact in seen_facts:
            continue
        seen_facts.add(fact)
        item = {
            "fact": fact,
            "name": edge["name"],
            "from": names.get(edge["source_node_uuid"], ""),
            "to": names.get(edge["target_node_uuid"], ""),
            "valid_at": edge["valid_at"],
            "invalid_at": edge["invalid_at"],
            "expired_at": edge["expired_at"],
        }
        score = _relevance(" ".join((fact, item["name"], item["from"], item["to"])), phrase, keywords)
        (historical if edge["expired_at"] or edge["invalid_at"] else active).append((score, item))

    ranked_entities = [
        (_relevance(f"{entity['name']} {entity['summary']}", phrase, keywords), entity) for entity in entities
    ]
    matching = [entity for score, entity in sorted(ranked_entities, key=lambda pair: -pair[0]) if score > 0]

    def top(pairs: List[tuple[int, Dict[str, Any]]]) -> List[Dict[str, Any]]:
        return [item for _, item in sorted(pairs, key=lambda pair: -pair[0])[:limit]]

    return PanoramaResult(
        active_facts=top(active),
        historical_facts=top(historical) if include_expired else [],
        entities=matching[:limit],
        entity_types=entity_types,
        total_nodes=len(nodes),
        total_edges=len(edges),
        active_count=len(active),
        historical_count=len(historical),
        truncated=len(nodes) >= max_items or len(edges) >= max_items,
    )
