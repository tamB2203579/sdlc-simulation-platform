"""Knowledge graph construction service backed by Zep Cloud."""

from __future__ import annotations

import hashlib
import math
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from zep_cloud import BatchAddItem, EntityEdgeSourceTarget, NotFoundError

from app.config import Config
from app.models.project_model import Project, ProjectManager
from app.services.text_processor import chunk_text
from app.utils.logger import get_logger
from app.utils.ontology import (
    MAX_ONTOLOGY_TYPES,
    RESERVED_ONTOLOGY_ATTRIBUTE_NAMES,
    normalize_ontology_attributes,
    normalize_ontology_source_targets,
)
from app.utils.zep_client import (
    ZEP_INGESTION_WAIT_TIMEOUT_SECONDS,
    call_zep_read_with_retry,
    fetch_all_edges,
    fetch_all_nodes,
    get_zep_client,
    is_retryable_zep_error,
)

logger = get_logger(__name__)

# Progress percentages reported to the caller while building a graph.
ProgressFn = Callable[[str, int], None]


@dataclass(frozen=True)
class BatchSubmission:
    """Identity tracking for a Zep Batch API ingestion operation."""

    batch_id: str
    operation_id: str
    episode_uuids: List[str]
    item_count: int


@dataclass(frozen=True)
class PersistedBatch:
    """A previously submitted Zep batch that a rebuild can resume waiting on."""

    graph_id: str
    batch_id: str
    operation_id: str


# Every open workspace polls the graph, so polls within this window share one read from Zep.
GRAPH_CACHE_SECONDS = 30.0
_graph_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_graph_cache_lock = threading.Lock()


@dataclass(frozen=True)
class GraphBuildResult:
    """Outcome of a full graph build: the graph, its data and the batch used."""

    graph_id: str
    graph_data: Dict[str, Any]
    chunk_count: int
    batch_id: str


class GraphBuilderService:
    """Service for building and managing knowledge graphs in Zep Cloud."""

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or Config.ZEP_API_KEY
        if not self.api_key:
            raise ValueError("ZEP_API_KEY is not configured")

        self.client = get_zep_client(self.api_key)

    def build_graph(
        self,
        text: str,
        ontology: Dict[str, Any],
        *,
        graph_name: str,
        chunk_size: int,
        chunk_overlap: int,
        batch_size: int = 350,
        resume: Optional[PersistedBatch] = None,
        progress_callback: Optional[ProgressFn] = None,
        graph_id_callback: Optional[Callable[[str], None]] = None,
        batch_created_callback: Optional[Callable[[str | None, str], None]] = None,
    ) -> GraphBuildResult:
        """Chunk text, ingest it into a Zep graph and return it; with resume, wait on the persisted batch instead."""

        def report(message: str, progress: int) -> None:
            if progress_callback:
                progress_callback(message, progress)

        report("Splitting document into chunks...", 5)
        chunks = [
            c.text
            for c in chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        ]
        self.validate_batch_chunks(chunks, batch_size=batch_size)

        if resume is not None:
            graph_id = resume.graph_id
            operation_id = self.build_operation_id(graph_id, chunks)
            if operation_id != resume.operation_id:
                raise RuntimeError(
                    "Persisted Zep batch does not match the current graph input"
                )
            submission = BatchSubmission(
                batch_id=resume.batch_id,
                operation_id=operation_id,
                episode_uuids=[],
                item_count=len(chunks),
            )
        else:
            report("Creating Zep knowledge graph...", 10)
            graph_id = self.create_graph(name=graph_name, graph_id_callback=graph_id_callback)

            report("Registering ontology schema on Zep...", 15)
            self.set_ontology(graph_id, ontology)

            report(f"Submitting {len(chunks)} chunk(s) to Zep batch API...", 15)
            submission = self.add_text_batches(
                graph_id,
                chunks,
                batch_size=batch_size,
                progress_callback=lambda msg, ratio: report(msg, 15 + int(ratio * 40)),
                batch_created_callback=batch_created_callback,
            )

        report("Waiting for Zep to process episodes and extract entities...", 55)
        self._wait_for_batch(
            submission,
            lambda msg, ratio: report(msg, 55 + int(ratio * 35)),
        )

        report("Fetching extracted graph data from Zep...", 95)
        return GraphBuildResult(
            graph_id=graph_id,
            graph_data=self.get_graph_data(graph_id),
            chunk_count=len(chunks),
            batch_id=submission.batch_id,
        )

    def append_text(
        self,
        graph_id: str,
        text: str,
        *,
        chunk_size: int,
        chunk_overlap: int,
        batch_size: int = 350,
        progress_callback: Optional[ProgressFn] = None,
    ) -> GraphBuildResult:
        """Chunk additional text and ingest it into an existing Zep graph."""
        def report(message: str, progress: int) -> None:
            if progress_callback:
                progress_callback(message, progress)

        report("Splitting document into chunks...", 5)
        chunks = [
            c.text
            for c in chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        ]
        self.validate_batch_chunks(chunks, batch_size=batch_size)
        report(f"Submitting {len(chunks)} chunk(s) to Zep batch API...", 15)
        submission = self.add_text_batches(
            graph_id,
            chunks,
            batch_size=batch_size,
            progress_callback=lambda msg, ratio: report(msg, 15 + int(ratio * 40)),
        )
        report("Waiting for Zep to process episodes and extract entities...", 55)
        self._wait_for_batch(
            submission,
            lambda msg, ratio: report(msg, 55 + int(ratio * 35)),
        )
        report("Fetching updated graph data from Zep...", 95)
        invalidate_graph_cache(graph_id)
        return GraphBuildResult(
            graph_id=graph_id,
            graph_data=self.get_graph_data(graph_id),
            chunk_count=len(chunks),
            batch_id=submission.batch_id,
        )

    def create_graph(
        self,
        name: str,
        *,
        graph_id: str | None = None,
        graph_id_callback: Optional[Callable[[str], None]] = None,
    ) -> str:
        """Create a graph with a durable ID and reconcile lost replies."""
        graph_id = graph_id or f"agora_{uuid.uuid4().hex[:16]}"
        if graph_id_callback:
            graph_id_callback(graph_id)

        try:
            self.client.graph.create(
                graph_id=graph_id,
                name=name,
                description="Agora Simulation Graph",
            )
        except Exception as error:
            if not is_retryable_zep_error(error):
                raise
            reconciliation_error = None
            for attempt in range(3):
                try:
                    call_zep_read_with_retry(
                        lambda: self.client.graph.get(graph_id),
                        operation_name=f"reconcile graph create {graph_id}",
                    )
                    reconciliation_error = None
                    break
                except NotFoundError as not_found:
                    reconciliation_error = not_found
                    if attempt < 2:
                        time.sleep(attempt + 1)
                except Exception as read_error:
                    reconciliation_error = read_error
                    break
            if reconciliation_error is not None:
                raise error from reconciliation_error

        return graph_id

    @staticmethod
    def build_operation_id(graph_id: str, chunks: List[str]) -> str:
        """Generate deterministic operation ID from graph ID and chunks."""
        payload_hash = hashlib.sha256("\0".join(chunks).encode("utf-8")).hexdigest()
        return hashlib.sha256(
            f"{graph_id}:{payload_hash}".encode("utf-8")
        ).hexdigest()

    def _find_batch_by_operation_id(
        self,
        graph_id: str,
        operation_id: str,
        *,
        max_attempts: int = 3,
    ) -> Any | None:
        """Find batch by operation ID when create response was ambiguous."""

        def is_match(batch: Any) -> bool:
            metadata = getattr(batch, "metadata", None) or {}
            return (
                metadata.get("agora_operation_id") == operation_id
                and metadata.get("graph_id") == graph_id
            )

        for attempt in range(1, max_attempts + 1):
            batches = self._list_all_pages(
                lambda cursor: self.client.batch.list(limit=100, cursor=cursor),
                items_attr="batches",
                operation_name=f"reconcile batch create {operation_id}",
            )
            matches = [batch for batch in batches if is_match(batch)]

            if len(matches) > 1:
                raise RuntimeError(
                    f"Multiple Zep batches match operation {operation_id}; refusing ambiguity"
                )
            if matches:
                return matches[0]
            if attempt < max_attempts:
                time.sleep(attempt)
        return None

    def set_ontology(self, graph_id: str, ontology: Dict[str, Any]) -> None:
        """Register entity and edge models on a Zep graph."""
        import warnings
        from typing import Optional as _Optional

        from pydantic import Field
        from zep_cloud.external_clients.ontology import EdgeModel, EntityModel, EntityText

        # Suppress Pydantic v2 warnings on dynamically created models
        warnings.filterwarnings("ignore", category=UserWarning, module="pydantic")

        def safe_attr_name(attr_name: str) -> str:
            """Prefix reserved attribute names for Zep."""
            if attr_name.lower() in RESERVED_ONTOLOGY_ATTRIBUTE_NAMES:
                return f"entity_{attr_name}"
            return attr_name

        def model_attrs(description: str, attributes: Any, value_type: Any) -> Dict[str, Any]:
            """Class namespace with one optional Pydantic field per ontology attribute."""
            attrs: Dict[str, Any] = {"__doc__": description}
            annotations: Dict[str, Any] = {}
            for normalized in normalize_ontology_attributes(attributes):
                attr_name = safe_attr_name(normalized["name"])
                attrs[attr_name] = Field(description=normalized["description"], default=None)
                annotations[attr_name] = _Optional[value_type]
            attrs["__annotations__"] = annotations
            return attrs

        entity_types: Dict[str, Any] = {}
        for entity_def in ontology.get("entity_types", [])[:MAX_ONTOLOGY_TYPES]:
            name = entity_def["name"]
            description = entity_def.get("description", f"A {name} entity.")
            attrs = model_attrs(description, entity_def.get("attributes", []), EntityText)

            entity_class = type(name, (EntityModel,), attrs)
            entity_class.__doc__ = description
            entity_types[name] = entity_class

        edge_definitions: Dict[str, Any] = {}
        for edge_def in ontology.get("edge_types", [])[:MAX_ONTOLOGY_TYPES]:
            name = edge_def["name"]
            description = edge_def.get("description", f"A {name} relationship.")
            attrs = model_attrs(description, edge_def.get("attributes", []), str)

            class_name = "".join(word.capitalize() for word in name.split("_"))
            edge_class = type(class_name, (EdgeModel,), attrs)
            edge_class.__doc__ = description

            source_targets = []
            for st in normalize_ontology_source_targets(
                edge_def.get("source_targets", [])
            ):
                source_targets.append(
                    EntityEdgeSourceTarget(
                        source=st.get("source", "Entity"),
                        target=st.get("target", "Entity"),
                    )
                )

            if source_targets:
                edge_definitions[name] = (edge_class, source_targets)

        if entity_types or edge_definitions:
            self.client.graph.set_ontology(
                graph_ids=[graph_id],
                entities=entity_types,
                edges=edge_definitions if edge_definitions else None,
            )

    def add_text_batches(
        self,
        graph_id: str,
        chunks: List[str],
        batch_size: int = 350,
        progress_callback: Optional[Callable] = None,
        batch_created_callback: Optional[Callable[[str | None, str], None]] = None,
    ) -> BatchSubmission:
        """Submit text chunks via Zep Batch API without retrying mutating calls."""
        if not graph_id:
            raise ValueError("graph_id is required")
        self.validate_batch_chunks(chunks, batch_size=batch_size)

        total_chunks = len(chunks)
        operation_id = self.build_operation_id(graph_id, chunks)
        if batch_created_callback:
            batch_created_callback(None, operation_id)

        try:
            batch = self.client.batch.create(
                metadata={
                    "agora_operation_id": operation_id,
                    "graph_id": graph_id,
                    "chunk_count": total_chunks,
                }
            )
        except Exception as error:
            if not is_retryable_zep_error(error):
                raise
            batch = self._find_batch_by_operation_id(graph_id, operation_id)
            if batch is None:
                raise RuntimeError(
                    "Zep batch creation is unconfirmed and no matching operation was found"
                ) from error
        batch_id = getattr(batch, "batch_id", None)
        if not batch_id:
            raise RuntimeError("Zep Batch API returned no batch_id")
        if batch_created_callback:
            batch_created_callback(batch_id, operation_id)

        episode_uuids: List[str] = []
        for i in range(0, total_chunks, batch_size):
            batch_chunks = chunks[i : i + batch_size]
            batch_num = i // batch_size + 1
            total_batches = (total_chunks + batch_size - 1) // batch_size

            if progress_callback:
                progress = (i + len(batch_chunks)) / total_chunks
                progress_callback(
                    f"Submitting batch {batch_num}/{total_batches} ({len(batch_chunks)} chunks)...",
                    progress,
                )

            items = [
                BatchAddItem(
                    type="graph_episode",
                    graph_id=graph_id,
                    data=chunk,
                    data_type="text",
                    source_description="Agora source document chunk",
                    metadata={
                        "agora_operation_id": operation_id,
                        "chunk_index": i + offset,
                        "chunk_sha256": hashlib.sha256(
                            chunk.encode("utf-8")
                        ).hexdigest(),
                    },
                )
                for offset, chunk in enumerate(batch_chunks)
            ]

            expected_item_count = i + len(items)
            try:
                item_details = self.client.batch.add(
                    batch_id=batch_id,
                    items=items,
                )
            except Exception as e:
                if progress_callback:
                    progress_callback(
                        f"Batch {batch_num} submission failed: {str(e)}", 0
                    )
                if not is_retryable_zep_error(e):
                    raise RuntimeError(
                        f"Zep batch {batch_id} item submission failed"
                    ) from e
                item_details = self._recover_submitted_items(
                    batch_id, i, expected_item_count
                )
                if item_details is None:
                    raise RuntimeError(
                        f"Zep batch {batch_id} item submission is unconfirmed; "
                        "the draft was not processed or replayed"
                    ) from e

            if len(item_details or []) != len(items):
                acknowledged = len(item_details or [])
                item_details = self._recover_submitted_items(
                    batch_id, i, expected_item_count
                )
                if item_details is None:
                    raise RuntimeError(
                        f"Zep batch {batch_id} acknowledged {acknowledged} "
                        f"of {len(items)} items"
                    )
            for item in item_details:
                episode_uuid = getattr(item, "episode_uuid", None)
                if episode_uuid:
                    episode_uuids.append(episode_uuid)

        try:
            self.client.batch.process(batch_id=batch_id)
        except Exception as error:
            summary = call_zep_read_with_retry(
                lambda: self.client.batch.get(batch_id=batch_id),
                operation_name=f"reconcile batch {batch_id}",
            )
            if getattr(summary, "status", None) in {None, "draft"}:
                raise RuntimeError(
                    f"Zep batch {batch_id} processing is unconfirmed"
                ) from error

        return BatchSubmission(
            batch_id=batch_id,
            operation_id=operation_id,
            episode_uuids=episode_uuids,
            item_count=total_chunks,
        )

    @staticmethod
    def validate_batch_chunks(chunks: List[str], *, batch_size: int = 350) -> None:
        """Validate chunks against Zep Batch API limits."""
        if not chunks:
            raise ValueError("At least one text chunk is required")
        if not 1 <= batch_size <= 350:
            raise ValueError("batch_size must be between 1 and 350")
        if len(chunks) > 50_000:
            raise ValueError("A Zep batch cannot contain more than 50,000 items")
        oversized = [index for index, chunk in enumerate(chunks) if len(chunk) > 10_000]
        if oversized:
            raise ValueError(
                f"Zep batch item exceeds 10,000 characters at chunk {oversized[0]}"
            )

    @staticmethod
    def _list_all_pages(
        fetch_page: Callable[[int | None], Any],
        *,
        items_attr: str,
        operation_name: str,
    ) -> List[Any]:
        """Collect every item of a cursor-paginated Zep batch listing."""
        items: List[Any] = []
        cursor: int | None = None
        seen_cursors: set[int] = set()
        while True:
            page = call_zep_read_with_retry(
                lambda: fetch_page(cursor),
                operation_name=operation_name,
            )
            items.extend(getattr(page, items_attr, None) or [])
            next_cursor = getattr(page, "next_cursor", None)
            if next_cursor is None:
                return items
            if next_cursor == cursor or next_cursor in seen_cursors:
                raise RuntimeError(f"Zep {operation_name}: cursor did not advance")
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    def _list_batch_items(self, batch_id: str) -> List[Any]:
        """Fetch all items for a batch across paginated responses."""
        return self._list_all_pages(
            lambda cursor: self.client.batch.list_items(
                batch_id=batch_id,
                limit=100,
                cursor=cursor,
            ),
            items_attr="items",
            operation_name=f"list batch items {batch_id}",
        )

    def _recover_submitted_items(
        self,
        batch_id: str,
        start: int,
        expected_item_count: int,
    ) -> Optional[List[Any]]:
        """Items from start up to the expected count if Zep holds exactly that sequence, else None."""
        recovered_items = self._reconcile_batch_item_count(batch_id, expected_item_count)
        recovered_indexes = {
            getattr(item, "sequence_index", None) for item in recovered_items
        }
        if (
            len(recovered_items) == expected_item_count
            and recovered_indexes == set(range(expected_item_count))
        ):
            return recovered_items[start:expected_item_count]
        return None

    def _reconcile_batch_item_count(
        self,
        batch_id: str,
        expected_item_count: int,
        *,
        max_attempts: int = 3,
    ) -> List[Any]:
        """Reconcile items after an unconfirmed add response."""
        items: List[Any] = []
        for attempt in range(1, max_attempts + 1):
            items = self._list_batch_items(batch_id)
            if len(items) >= expected_item_count:
                return items
            if attempt < max_attempts:
                time.sleep(attempt)
        return items

    def get_batch_summary(self, batch_id: str) -> Any:
        """Fetch batch summary from Zep API."""
        return call_zep_read_with_retry(
            lambda: self.client.batch.get(batch_id=batch_id),
            operation_name=f"get batch {batch_id}",
        )

    def _wait_for_batch(
        self,
        submission: BatchSubmission,
        progress_callback: Optional[Callable] = None,
        timeout: int | None = None,
    ) -> List[str]:
        """Poll batch status until terminal state and return episode UUIDs."""
        timeout = timeout or ZEP_INGESTION_WAIT_TIMEOUT_SECONDS
        start_time = time.time()
        terminal_states = {"succeeded", "partial", "failed", "invalid", "canceled"}

        while True:
            if time.time() - start_time > timeout:
                raise TimeoutError(
                    f"Zep batch {submission.batch_id} did not finish within {timeout}s"
                )

            summary = call_zep_read_with_retry(
                lambda: self.client.batch.get(batch_id=submission.batch_id),
                operation_name=f"poll batch {submission.batch_id}",
            )
            status = getattr(summary, "status", None)
            progress = getattr(summary, "progress", None)
            percent = float(getattr(progress, "percent_complete", 0) or 0) / 100
            if progress_callback:
                completed = int(getattr(progress, "succeeded_items", 0) or 0)
                elapsed = int(time.time() - start_time)
                progress_callback(
                    f"Extracting entities & relations ({completed}/{submission.item_count} completed)" if completed > 0 else f"Extracting entities & relations from {submission.item_count} chunks with ontology",
                    min(max(percent, 0.0), 0.95) if percent > 0 else min(0.88 * (1.0 - math.exp(-elapsed / 25.0)), 0.88),
                )

            if status in terminal_states:
                break
            time.sleep(3)

        items = self._list_batch_items(submission.batch_id)
        if status != "succeeded":
            failed_items = [
                item
                for item in items
                if getattr(item, "status", None) not in {"succeeded", "skipped"}
            ]
            first_error = (
                getattr(failed_items[0], "error", None) if failed_items else None
            )
            raise RuntimeError(
                f"Zep batch {submission.batch_id} ended as {status}; "
                f"failed_items={len(failed_items)}; first_error={first_error}"
            )
        if len(items) != submission.item_count:
            raise RuntimeError(
                f"Zep batch {submission.batch_id} contains {len(items)} items, "
                f"expected {submission.item_count}"
            )

        ordered_items = sorted(
            items,
            key=lambda item: getattr(item, "sequence_index", 0) or 0,
        )
        episode_uuids: List[str] = []
        for item in ordered_items:
            item_status = getattr(item, "status", None)
            episode_uuid = getattr(item, "episode_uuid", None)
            source_uuid = getattr(item, "source_uuid", None)
            if item_status != "succeeded" or not episode_uuid:
                raise RuntimeError(
                    f"Zep batch {submission.batch_id} returned an incomplete item"
                )
            if source_uuid and source_uuid != episode_uuid:
                raise RuntimeError(
                    f"Zep batch {submission.batch_id} returned mismatched episode UUIDs"
                )
            episode_uuids.append(episode_uuid)

        if progress_callback:
            progress_callback(
                f"Zep processing complete ({len(episode_uuids)}/{submission.item_count} episodes).",
                1.0,
            )
        return episode_uuids

    def get_graph_data(self, graph_id: str) -> Dict[str, Any]:
        """Fetch full graph nodes and edges with attributes and metadata."""
        # Nodes and edges page through Zep independently; fetching them side by side halves the wait.
        with ThreadPoolExecutor(max_workers=2) as pool:
            nodes_future = pool.submit(fetch_all_nodes, self.client, graph_id)
            edges_future = pool.submit(fetch_all_edges, self.client, graph_id)
            nodes, edges = nodes_future.result(), edges_future.result()

        node_map = {}
        for node in nodes:
            node_map[node.uuid_] = node.name or ""

        nodes_data = []
        for node in nodes:
            created_at = getattr(node, "created_at", None)
            if created_at:
                created_at = str(created_at)

            labels = list(node.labels or [])
            primary_type = next(
                (lbl for lbl in labels if lbl not in ("Entity", "Node")),
                labels[0] if labels else "Entity",
            )

            nodes_data.append(
                {
                    "uuid": node.uuid_,
                    "id": node.uuid_,
                    "name": node.name,
                    "label": node.name or "",
                    "type": primary_type,
                    "labels": labels,
                    "summary": node.summary or "",
                    "attributes": node.attributes or {},
                    "created_at": created_at,
                }
            )

        edges_data = []
        for edge in edges:
            created_at = getattr(edge, "created_at", None)
            valid_at = getattr(edge, "valid_at", None)
            invalid_at = getattr(edge, "invalid_at", None)
            expired_at = getattr(edge, "expired_at", None)

            episodes = getattr(edge, "episodes", None) or getattr(
                edge, "episode_ids", None
            )
            if episodes and not isinstance(episodes, list):
                episodes = [str(episodes)]
            elif episodes:
                episodes = [str(e) for e in episodes]

            fact_type = getattr(edge, "fact_type", None) or edge.name or ""

            edges_data.append(
                {
                    "uuid": edge.uuid_,
                    "id": edge.uuid_,
                    "name": edge.name or "",
                    "type": edge.name or fact_type,
                    "fact": edge.fact or "",
                    "fact_type": fact_type,
                    "source_node_uuid": edge.source_node_uuid,
                    "target_node_uuid": edge.target_node_uuid,
                    "source": edge.source_node_uuid,
                    "target": edge.target_node_uuid,
                    "source_node_name": node_map.get(edge.source_node_uuid, ""),
                    "target_node_name": node_map.get(edge.target_node_uuid, ""),
                    "attributes": edge.attributes or {},
                    "created_at": str(created_at) if created_at else None,
                    "valid_at": str(valid_at) if valid_at else None,
                    "invalid_at": str(invalid_at) if invalid_at else None,
                    "expired_at": str(expired_at) if expired_at else None,
                    "episodes": episodes or [],
                }
            )

        return {
            "graph_id": graph_id,
            "nodes": nodes_data,
            "edges": edges_data,
            "node_count": len(nodes_data),
            "edge_count": len(edges_data),
        }

    def delete_graph(self, graph_id: str) -> None:
        """Delete graph from Zep Cloud."""
        self.client.graph.delete(graph_id=graph_id)


def clear_graph_cache() -> None:
    """Forget every cached graph."""
    with _graph_cache_lock:
        _graph_cache.clear()


def invalidate_graph_cache(graph_id: str) -> None:
    """Drop one graph from the short read cache."""
    with _graph_cache_lock:
        _graph_cache.pop(graph_id, None)


def _save_graph_if_changed(project_id: str, graph: Dict[str, Any]) -> None:
    """Keep the local copy current without rewriting it when nothing changed."""
    try:
        if ProjectManager.get_graph(project_id) != graph:
            ProjectManager.save_graph(project_id, graph)
    except OSError as exc:
        logger.warning("Could not save the graph of project %s: %s", project_id, exc)


def load_project_graph(project: Project, builder: Optional["GraphBuilderService"], fresh: bool = False) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Latest graph of a project and whether it is live: from Zep or a short cache unless fresh is set, else the saved copy."""
    if builder is not None and project.graph_id:
        now = time.monotonic()
        with _graph_cache_lock:
            cached = _graph_cache.get(project.graph_id)
        if cached is not None and not fresh and now - cached[0] < GRAPH_CACHE_SECONDS:
            return cached[1], True
        try:
            graph = builder.get_graph_data(project.graph_id)
        except Exception as exc:
            logger.warning("Could not read graph %s from Zep, serving the saved copy: %s", project.graph_id, exc)
        else:
            with _graph_cache_lock:
                _graph_cache[project.graph_id] = (now, graph)
            _save_graph_if_changed(project.project_id, graph)
            return graph, True
    return ProjectManager.get_graph(project.project_id), False
