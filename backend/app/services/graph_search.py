"""Hybrid search of a Zep graph: edges and nodes for one query, returned as facts and entities."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, List

from app.utils.zep_client import call_zep_read_with_retry, normalize_zep_search_limit, normalize_zep_search_query


@dataclass
class GraphSearchResult:
    """Facts of the matching edges, without repeats, and the matching entities."""

    facts: List[str] = field(default_factory=list)
    entities: List[Dict[str, Any]] = field(default_factory=list)


def _entity(node: Any) -> Dict[str, Any]:
    return {
        "uuid": str(getattr(node, "uuid_", None) or getattr(node, "uuid", None) or ""),
        "name": str(getattr(node, "name", "") or "").strip(),
        "summary": str(getattr(node, "summary", "") or "").strip(),
        "labels": list(getattr(node, "labels", None) or []),
        "attributes": dict(getattr(node, "attributes", None) or {}),
    }


def hybrid_search(
    zep_client: Any,
    graph_id: str,
    query: str,
    edge_limit: int,
    node_limit: int,
    *,
    parallel: bool = False,
    operation: str = "graph search",
) -> GraphSearchResult:
    """Search edges then nodes with the rrf reranker; read errors that outlast the retries are raised.

    A limit of 0 skips that scope: edge_limit=0 searches nodes only, for callers that need entities alone.
    """
    query = normalize_zep_search_query(query)

    def search(scope: str, limit: int) -> Any:
        return call_zep_read_with_retry(
            lambda: zep_client.graph.search(
                graph_id=graph_id,
                query=query,
                scope=scope,
                limit=normalize_zep_search_limit(limit),
                reranker="rrf",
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
    for edge in getattr(edges, "edges", None) or []:
        fact = str(getattr(edge, "fact", "") or "").strip()
        if fact and fact not in facts:
            facts.append(fact)
    entities = [_entity(node) for node in getattr(nodes, "nodes", None) or [] if getattr(node, "name", None)]
    return GraphSearchResult(facts, entities)
