"""Tests for GraphBuilderService's recovery paths when Zep answers slowly, ambiguously or with errors."""

import time
from types import SimpleNamespace

import pytest

from app.config import Config
from app.models.project_model import ProjectManager
from app.services import graph_builder
from app.services.graph_builder import (
    BatchSubmission,
    GraphBuilderService,
    PersistedBatch,
    clear_graph_cache,
    load_project_graph,
)
from app.services.text_processor import chunk_text


def _page(items, next_cursor=None, attr="items"):
    page = SimpleNamespace(next_cursor=next_cursor)
    setattr(page, attr, items)
    return page


def _item(index, *, episode=None, status="succeeded", source=None, error=None):
    item = SimpleNamespace(
        sequence_index=index,
        status=status,
        episode_uuid=episode if episode is not None else f"ep_{index}",
    )
    item.source_uuid = f"ep_{index}" if source is None else source
    if error is not None:
        item.error = error
    return item


class _FakeBatch:
    """Batch API double; every method can be overridden per test."""

    def __init__(self, *, create=None, add=None, process=None, get=None, list_items=None, list_=None):
        self.created = []
        self.processed = []
        self._create = create or (lambda metadata=None: SimpleNamespace(batch_id="batch_1", metadata=metadata))
        self._add = add or (lambda batch_id=None, items=None: [_item(i) for i in range(len(items or []))])
        self._process = process or (lambda batch_id=None: self.processed.append(batch_id))
        self._get = get or (
            lambda batch_id=None: SimpleNamespace(
                status="succeeded",
                progress=SimpleNamespace(percent_complete=100, succeeded_items=1),
            )
        )
        self._list_items = list_items or (lambda batch_id=None, limit=100, cursor=None: _page([]))
        self._list = list_ or (lambda limit=100, cursor=None: _page([], attr="batches"))

    def create(self, metadata=None):
        return self._create(metadata=metadata)

    def add(self, batch_id=None, items=None):
        return self._add(batch_id=batch_id, items=items)

    def process(self, batch_id=None):
        return self._process(batch_id=batch_id)

    def get(self, batch_id=None):
        return self._get(batch_id=batch_id)

    def list_items(self, batch_id=None, limit=100, cursor=None):
        return self._list_items(batch_id=batch_id, limit=limit, cursor=cursor)

    def list(self, limit=100, cursor=None):
        return self._list(limit=limit, cursor=cursor)


class _GraphApi:
    def __init__(self, *, create=None, get=None, set_ontology=None, delete=None):
        self.created = []
        self.deleted = []
        self.ontology = None
        self._create = create or (lambda **kwargs: self.created.append(kwargs))
        self._get = get or (lambda graph_id: SimpleNamespace(graph_id=graph_id))
        self._delete = delete or (lambda graph_id: self.deleted.append(graph_id))

    def create(self, **kwargs):
        return self._create(**kwargs)

    def get(self, graph_id):
        return self._get(graph_id)

    def set_ontology(self, **kwargs):
        self.ontology = kwargs

    def delete(self, graph_id):
        return self._delete(graph_id)


def _builder(monkeypatch, *, batch=None, graph=None):
    client = SimpleNamespace(batch=batch or _FakeBatch(), graph=graph or _GraphApi())
    monkeypatch.setattr(graph_builder, "get_zep_client", lambda api_key: client)
    return GraphBuilderService(api_key="test_key")


@pytest.fixture(autouse=True)
def no_real_zep_waiting(monkeypatch):
    """Reconciliation reads go straight through and backoff sleeps return at once."""
    monkeypatch.setattr(
        graph_builder, "call_zep_read_with_retry", lambda operation, operation_name=None: operation()
    )
    monkeypatch.setattr(graph_builder.time, "sleep", lambda seconds: None)


def test_a_builder_without_an_api_key_is_refused(monkeypatch):
    monkeypatch.setattr(Config, "ZEP_API_KEY", "")

    with pytest.raises(ValueError, match="ZEP_API_KEY is not configured"):
        GraphBuilderService()


def test_a_retryable_create_that_lost_its_reply_is_confirmed_by_reading_the_graph_back(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    graph = _GraphApi(create=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("timeout")))
    announced = []

    graph_id = _builder(monkeypatch, graph=graph).create_graph(
        "G", graph_id="agora_fixed", graph_id_callback=announced.append
    )

    assert graph_id == "agora_fixed"
    assert announced == ["agora_fixed"]


def test_a_graph_that_appears_after_two_missing_reads_is_still_accepted(monkeypatch):
    class _Missing(Exception):
        pass

    reads = []

    def get(graph_id):
        reads.append(graph_id)
        if len(reads) < 3:
            raise _Missing("not found yet")
        return SimpleNamespace(graph_id=graph_id)

    monkeypatch.setattr(graph_builder, "NotFoundError", _Missing)
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    graph = _GraphApi(create=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("timeout")), get=get)

    graph_id = _builder(monkeypatch, graph=graph).create_graph("G")

    assert graph_id.startswith("agora_")
    assert reads == [graph_id, graph_id, graph_id]


def test_a_create_whose_reconciliation_never_finds_the_graph_raises_the_create_error(monkeypatch):
    class _Missing(Exception):
        pass

    monkeypatch.setattr(graph_builder, "NotFoundError", _Missing)
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    graph = _GraphApi(
        create=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("timeout")),
        get=lambda graph_id: (_ for _ in ()).throw(_Missing("never created")),
    )

    with pytest.raises(RuntimeError, match="timeout"):
        _builder(monkeypatch, graph=graph).create_graph("G", graph_id="agora_fixed")


def test_a_read_error_while_reconciling_a_create_keeps_the_create_error(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    graph = _GraphApi(
        create=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("create timeout")),
        get=lambda graph_id: (_ for _ in ()).throw(RuntimeError("read failed")),
    )

    with pytest.raises(RuntimeError, match="create timeout"):
        _builder(monkeypatch, graph=graph).create_graph("G", graph_id="agora_fixed")


def test_a_non_retryable_create_error_is_not_reconciled(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: False)
    reads = []
    graph = _GraphApi(
        create=lambda **kwargs: (_ for _ in ()).throw(RuntimeError("bad request")),
        get=lambda graph_id: reads.append(graph_id),
    )

    with pytest.raises(RuntimeError, match="bad request"):
        _builder(monkeypatch, graph=graph).create_graph("G")
    assert reads == []


def _matching_batch(operation_id, graph_id="agora_g", batch_id="batch_found"):
    return SimpleNamespace(
        batch_id=batch_id,
        metadata={"agora_operation_id": operation_id, "graph_id": graph_id},
    )


def test_a_lost_batch_create_is_confirmed_from_the_matching_batch(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    seen = {}

    def create(metadata=None):
        seen["operation_id"] = metadata["agora_operation_id"]
        raise RuntimeError("timeout")

    def list_pages(limit=100, cursor=None):
        return _page([_matching_batch(seen["operation_id"])], attr="batches")

    batch = _FakeBatch(create=create, list_=list_pages)

    submission = _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])

    assert submission.batch_id == "batch_found"


def test_two_batches_matching_one_operation_are_refused(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    seen = {}

    def create(metadata=None):
        seen["operation_id"] = metadata["agora_operation_id"]
        raise RuntimeError("timeout")

    batch = _FakeBatch(
        create=create,
        list_=lambda limit=100, cursor=None: _page(
            [_matching_batch(seen["operation_id"]), _matching_batch(seen["operation_id"], batch_id="batch_2")],
            attr="batches",
        ),
    )

    with pytest.raises(RuntimeError, match="refusing ambiguity"):
        _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])


def test_a_batch_create_that_cannot_be_confirmed_is_refused(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    batch = _FakeBatch(create=lambda metadata=None: (_ for _ in ()).throw(RuntimeError("timeout")))

    with pytest.raises(RuntimeError, match="unconfirmed and no matching operation"):
        _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])


def test_a_non_retryable_batch_create_error_is_refused(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: False)
    batch = _FakeBatch(create=lambda metadata=None: (_ for _ in ()).throw(ValueError("bad metadata")))

    with pytest.raises(ValueError, match="bad metadata"):
        _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])


def test_a_batch_create_without_an_id_is_refused(monkeypatch):
    batch = _FakeBatch(create=lambda metadata=None: SimpleNamespace(batch_id=None, metadata=metadata))

    with pytest.raises(RuntimeError, match="returned no batch_id"):
        _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])


def test_submitting_chunks_without_a_graph_is_refused(monkeypatch):
    with pytest.raises(ValueError, match="graph_id is required"):
        _builder(monkeypatch).add_text_batches("", ["one chunk"])


def test_batches_report_the_operation_before_and_after_the_batch_exists(monkeypatch):
    announced = []

    _builder(monkeypatch).add_text_batches(
        "agora_g", ["one chunk"], batch_created_callback=lambda batch_id, operation_id: announced.append(batch_id)
    )

    assert announced == [None, "batch_1"]


def test_each_submitted_batch_reports_its_progress(monkeypatch):
    progress = []

    _builder(monkeypatch).add_text_batches(
        "agora_g", ["one", "two"], batch_size=1, progress_callback=lambda message, ratio: progress.append(ratio)
    )

    assert progress == [0.5, 1.0]


def test_an_unconfirmed_item_submission_is_refused_and_reported(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: True)
    batch = _FakeBatch(add=lambda batch_id=None, items=None: (_ for _ in ()).throw(RuntimeError("lost")) )
    builder = _builder(monkeypatch, batch=batch)
    monkeypatch.setattr(builder, "_recover_submitted_items", lambda *args: None)
    progress = []

    with pytest.raises(RuntimeError, match="item submission is unconfirmed"):
        builder.add_text_batches("agora_g", ["one chunk"], progress_callback=lambda message, ratio: progress.append(message))

    assert any("submission failed" in message for message in progress)


def test_a_non_retryable_item_submission_error_is_refused(monkeypatch):
    monkeypatch.setattr(graph_builder, "is_retryable_zep_error", lambda error: False)
    batch = _FakeBatch(add=lambda batch_id=None, items=None: (_ for _ in ()).throw(ValueError("invalid item")))

    with pytest.raises(RuntimeError, match="item submission failed"):
        _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])


def test_a_short_acknowledgement_without_recoverable_items_is_refused(monkeypatch):
    batch = _FakeBatch(add=lambda batch_id=None, items=None: [])
    builder = _builder(monkeypatch, batch=batch)
    monkeypatch.setattr(builder, "_recover_submitted_items", lambda *args: None)

    with pytest.raises(RuntimeError, match="acknowledged 0 of 1 items"):
        builder.add_text_batches("agora_g", ["one chunk"])


def test_a_short_acknowledgement_is_repaired_from_the_recovered_items(monkeypatch):
    batch = _FakeBatch(add=lambda batch_id=None, items=None: [])
    builder = _builder(monkeypatch, batch=batch)
    monkeypatch.setattr(builder, "_recover_submitted_items", lambda *args: [_item(0)])

    submission = builder.add_text_batches("agora_g", ["one chunk"])

    assert submission.episode_uuids == ["ep_0"]


def test_a_batch_that_never_left_draft_is_refused(monkeypatch):
    batch = _FakeBatch(
        process=lambda batch_id=None: (_ for _ in ()).throw(RuntimeError("timeout")),
        get=lambda batch_id=None: SimpleNamespace(status="draft"),
    )

    with pytest.raises(RuntimeError, match="processing is unconfirmed"):
        _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])


def test_a_batch_already_processing_when_the_call_failed_is_accepted(monkeypatch):
    batch = _FakeBatch(
        process=lambda batch_id=None: (_ for _ in ()).throw(RuntimeError("timeout")),
        get=lambda batch_id=None: SimpleNamespace(status="succeeded"),
    )

    submission = _builder(monkeypatch, batch=batch).add_text_batches("agora_g", ["one chunk"])

    assert submission.batch_id == "batch_1"


def test_recovered_items_must_cover_the_whole_expected_sequence():
    builder = object.__new__(GraphBuilderService)
    builder._list_batch_items = lambda batch_id: [_item(0), _item(1)]

    assert [item.sequence_index for item in builder._recover_submitted_items("batch_1", 0, 2)] == [0, 1]
    assert [item.sequence_index for item in builder._recover_submitted_items("batch_1", 1, 2)] == [1]
    assert builder._recover_submitted_items("batch_1", 0, 3) is None


def test_reconciling_items_retries_until_zep_lists_them_all(monkeypatch):
    builder = object.__new__(GraphBuilderService)
    pages = [[], [_item(0)], [_item(0), _item(1)]]
    builder._list_batch_items = lambda batch_id: pages.pop(0)

    recovered = builder._reconcile_batch_item_count("batch_1", 2)

    assert [item.sequence_index for item in recovered] == [0, 1]
    assert pages == []


def test_a_batch_listing_that_does_not_advance_is_refused():
    pages = iter([
        _page([], next_cursor=1, attr="batches"),
        _page([], next_cursor=1, attr="batches"),
    ])

    with pytest.raises(RuntimeError, match="cursor did not advance"):
        GraphBuilderService._list_all_pages(lambda cursor: next(pages), items_attr="batches", operation_name="list batches")


def test_a_batch_listing_rejects_more_than_fifty_thousand_chunks():
    with pytest.raises(ValueError, match="more than 50,000 items"):
        GraphBuilderService.validate_batch_chunks(["x"] * 50_001)


def test_waiting_for_a_batch_times_out(monkeypatch):
    batch = _FakeBatch(get=lambda batch_id=None: SimpleNamespace(status="processing", progress=None))
    builder = _builder(monkeypatch, batch=batch)
    submission = BatchSubmission(batch_id="batch_1", operation_id="op", episode_uuids=[], item_count=1)

    with pytest.raises(TimeoutError, match="did not finish"):
        builder._wait_for_batch(submission, timeout=0.001)


def test_waiting_reports_progress_then_completion(monkeypatch):
    batch = _FakeBatch(
        get=lambda batch_id=None: SimpleNamespace(
            status="succeeded", progress=SimpleNamespace(percent_complete=50, succeeded_items=1)
        ),
        list_items=lambda batch_id=None, limit=100, cursor=None: _page([_item(0)]),
    )
    builder = _builder(monkeypatch, batch=batch)
    submission = BatchSubmission(batch_id="batch_1", operation_id="op", episode_uuids=[], item_count=1)
    progress = []

    episodes = builder._wait_for_batch(submission, progress_callback=lambda message, ratio: progress.append(ratio))

    assert episodes == ["ep_0"]
    assert progress == [0.5, 1.0]


def test_a_failed_batch_names_its_failed_items(monkeypatch):
    batch = _FakeBatch(
        get=lambda batch_id=None: SimpleNamespace(status="failed", progress=None),
        list_items=lambda batch_id=None, limit=100, cursor=None: _page(
            [_item(0, status="failed", error="ontology rejected")]
        ),
    )
    builder = _builder(monkeypatch, batch=batch)
    submission = BatchSubmission(batch_id="batch_1", operation_id="op", episode_uuids=[], item_count=1)

    with pytest.raises(RuntimeError, match="ended as failed; failed_items=1; first_error=ontology rejected"):
        builder._wait_for_batch(submission)


def test_a_batch_with_fewer_items_than_submitted_is_refused(monkeypatch):
    batch = _FakeBatch(list_items=lambda batch_id=None, limit=100, cursor=None: _page([_item(0)]))
    builder = _builder(monkeypatch, batch=batch)
    submission = BatchSubmission(batch_id="batch_1", operation_id="op", episode_uuids=[], item_count=2)

    with pytest.raises(RuntimeError, match="contains 1 items, expected 2"):
        builder._wait_for_batch(submission)


def test_an_item_without_an_episode_is_refused(monkeypatch):
    def items(batch_id=None, limit=100, cursor=None):
        item = _item(0)
        item.episode_uuid = None
        return _page([item])

    batch = _FakeBatch(list_items=items)
    builder = _builder(monkeypatch, batch=batch)
    submission = BatchSubmission(batch_id="batch_1", operation_id="op", episode_uuids=[], item_count=1)

    with pytest.raises(RuntimeError, match="incomplete item"):
        builder._wait_for_batch(submission)


def test_an_item_whose_episode_does_not_match_its_source_is_refused(monkeypatch):
    batch = _FakeBatch(
        list_items=lambda batch_id=None, limit=100, cursor=None: _page([_item(0, source="ep_other")])
    )
    builder = _builder(monkeypatch, batch=batch)
    submission = BatchSubmission(batch_id="batch_1", operation_id="op", episode_uuids=[], item_count=1)

    with pytest.raises(RuntimeError, match="mismatched episode UUIDs"):
        builder._wait_for_batch(submission)


def test_a_resumed_build_waits_for_the_persisted_batch_instead_of_creating_a_graph(monkeypatch):
    text = "The system shall authenticate users."
    chunks = [chunk.text for chunk in chunk_text(text, chunk_size=1000, chunk_overlap=0)]
    batch = _FakeBatch(list_items=lambda batch_id=None, limit=100, cursor=None: _page([_item(0)]))
    graph = _GraphApi()
    builder = _builder(monkeypatch, batch=batch, graph=graph)
    monkeypatch.setattr(graph_builder, "fetch_all_nodes", lambda client, graph_id: [])
    monkeypatch.setattr(graph_builder, "fetch_all_edges", lambda client, graph_id: [])
    operation_id = builder.build_operation_id("agora_resumed", chunks)

    result = builder.build_graph(
        text,
        {"entity_types": [], "edge_types": []},
        graph_name="G",
        chunk_size=1000,
        chunk_overlap=0,
        resume=PersistedBatch(graph_id="agora_resumed", batch_id="batch_1", operation_id=operation_id),
    )

    assert result.batch_id == "batch_1" and result.graph_id == "agora_resumed"
    assert result.chunk_count == len(chunks)
    assert graph.created == [] and batch.created == []


def test_a_fresh_build_creates_the_graph_registers_the_ontology_and_waits(monkeypatch):
    batch = _FakeBatch(list_items=lambda batch_id=None, limit=100, cursor=None: _page([_item(0)]))
    graph = _GraphApi()
    builder = _builder(monkeypatch, batch=batch, graph=graph)
    monkeypatch.setattr(graph_builder, "fetch_all_nodes", lambda client, graph_id: [])
    monkeypatch.setattr(graph_builder, "fetch_all_edges", lambda client, graph_id: [])
    progress = []

    result = builder.build_graph(
        "The system shall authenticate users.",
        {"entity_types": [{"name": "Requirement"}], "edge_types": []},
        graph_name="G",
        chunk_size=1000,
        chunk_overlap=0,
        progress_callback=lambda message, percent: progress.append(percent),
    )

    assert len(graph.created) == 1 and graph.ontology is not None
    assert batch.processed == ["batch_1"]
    assert result.batch_id == "batch_1" and result.chunk_count == 1
    assert progress[0] == 5 and progress[-1] == 95


def test_a_batch_summary_is_read_through_the_retrying_helper(monkeypatch):
    batch = _FakeBatch(get=lambda batch_id=None: SimpleNamespace(status="succeeded"))

    assert _builder(monkeypatch, batch=batch).get_batch_summary("batch_1").status == "succeeded"


def test_a_resumed_build_whose_input_changed_is_refused(monkeypatch):
    stale = PersistedBatch(graph_id="agora_g", batch_id="batch_1", operation_id="stale")

    with pytest.raises(RuntimeError, match="does not match the current graph input"):
        _builder(monkeypatch).build_graph(
            "The system shall authenticate users.",
            {"entity_types": [], "edge_types": []},
            graph_name="G",
            chunk_size=1000,
            chunk_overlap=0,
            resume=stale,
        )


def test_graph_data_wraps_a_single_episode_identifier(monkeypatch):
    monkeypatch.setattr(graph_builder, "fetch_all_nodes", lambda client, graph_id: [])
    monkeypatch.setattr(
        graph_builder,
        "fetch_all_edges",
        lambda client, graph_id: [
            SimpleNamespace(
                uuid_="edge_1",
                name="RELATES",
                fact="Requirement relates to data",
                source_node_uuid="node_1",
                target_node_uuid="node_2",
                episodes="ep_1",
                attributes={},
            )
        ],
    )

    graph = _builder(monkeypatch).get_graph_data("agora_g")

    assert graph["edges"][0]["episodes"] == ["ep_1"]
    assert graph["edges"][0]["source_node_name"] == ""


def test_deleting_a_graph_reaches_zep(monkeypatch):
    graph = _GraphApi()

    _builder(monkeypatch, graph=graph).delete_graph("agora_g")

    assert graph.deleted == ["agora_g"]


def test_a_reserved_attribute_name_is_prefixed_for_zep(monkeypatch):
    graph = _GraphApi()
    builder = _builder(monkeypatch, graph=graph)
    monkeypatch.setattr(
        graph_builder,
        "normalize_ontology_attributes",
        lambda attributes: [{"name": "uuid", "description": "identity"}],
    )

    builder.set_ontology("agora_g", {"entity_types": [{"name": "Requirement"}], "edge_types": []})

    assert "entity_uuid" in graph.ontology["entities"]["Requirement"].__annotations__


def test_a_graph_read_moments_ago_is_served_from_the_cache(monkeypatch):
    clear_graph_cache()
    project = SimpleNamespace(project_id="proj_00000000000c", graph_id="agora_cached")
    reads = []
    monkeypatch.setattr(ProjectManager, "get_graph", lambda project_id: {})
    monkeypatch.setattr(ProjectManager, "save_graph", lambda project_id, graph: None)
    source = SimpleNamespace(
        get_graph_data=lambda graph_id: reads.append(graph_id) or {"nodes": [{"uuid": "n0"}], "edges": []}
    )

    first, _ = load_project_graph(project, source)
    second, live = load_project_graph(project, source)

    assert second == first and live is True
    assert reads == ["agora_cached"]


def test_a_graph_that_cannot_be_saved_is_still_served(monkeypatch):
    clear_graph_cache()
    project = SimpleNamespace(project_id="proj_00000000000a", graph_id="agora_g")
    latest = {"nodes": [{"uuid": "n0"}], "edges": []}
    monkeypatch.setattr(ProjectManager, "get_graph", lambda project_id: {"nodes": [], "edges": []})
    monkeypatch.setattr(
        ProjectManager, "save_graph", lambda project_id, graph: (_ for _ in ()).throw(OSError("disk full"))
    )

    graph, live = load_project_graph(project, SimpleNamespace(get_graph_data=lambda graph_id: latest))

    assert (graph, live) == (latest, True)
