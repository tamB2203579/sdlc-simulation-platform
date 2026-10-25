"""Tests for GraphBuilderService, GraphExtractor, and the graph build API."""

import time
from types import SimpleNamespace

import pytest

from app import create_app
from app.config import Config
from app.models.project_model import ProjectManager, ProjectStatus
from app.services.graph_builder import BatchSubmission, GraphBuilderService, load_project_graph
from app.services.graph_extractor import GraphExtractor


_ONTOLOGY = {
    "entity_types": [
        {
            "name": "FunctionalRequirement",
            "description": "Specific software capability",
            "attributes": [
                {"name": "priority", "type": "text", "description": "Business priority level"},
                {"name": "uuid", "type": "text", "description": "Reserved attribute name"},
            ],
        },
        {
            "name": "DataEntity",
            "description": "Core domain data model",
            "attributes": [
                {"name": "storage_location", "type": "text", "description": "Database location"},
            ],
        },
    ],
    "edge_types": [
        {
            "name": "DEPENDS_ON",
            "description": "Requirement depends on entity",
            "source_targets": [{"source": "FunctionalRequirement", "target": "DataEntity"}],
            "attributes": [
                {"name": "details", "type": "text", "description": "Additional details"},
            ],
        }
    ],
    "analysis_summary": "x",
}


class _FakeLLM:
    """Stand-in LLM returning a fixed extraction, no network."""

    def __init__(self, payload):
        self.payload = payload

    def chat_json(self, messages, temperature=0.2, max_tokens=None):
        return dict(self.payload)


def test_extract_dedupes_entities_and_drops_off_ontology_edges():
    payload = {
        "entities": [
            {
                "name": "Login",
                "type": "FunctionalRequirement",
                "attributes": {"priority": "High"},
            },
            {"name": "login", "type": "FunctionalRequirement"},  # dup by norm
            {"name": "User", "type": "DataEntity"},
        ],
        "relationships": [
            {"source": "Login", "target": "User", "type": "DEPENDS_ON", "fact": "a"},
            {"source": "Login", "target": "User", "type": "NOT_A_TYPE", "fact": "b"},
        ],
    }
    extractor = GraphExtractor(llm_client=_FakeLLM(payload))
    graph = extractor.extract(["some source text"], _ONTOLOGY)

    assert len(graph["nodes"]) == 2  # Login + User (login deduped)
    assert len(graph["edges"]) == 1  # NOT_A_TYPE dropped
    assert graph["edges"][0]["type"] == "DEPENDS_ON"
    login_node = next(n for n in graph["nodes"] if n["label"].lower() == "login")
    assert login_node["attributes"] == {"priority": "High"}
    labels = {n["label"].lower() for n in graph["nodes"]}
    assert labels == {"login", "user"}


def test_extract_requires_entity_types():
    with pytest.raises(ValueError):
        GraphExtractor(llm_client=_FakeLLM({})).extract(["t"], {"entity_types": []})


def test_validate_batch_chunks():
    with pytest.raises(ValueError, match="At least one text chunk"):
        GraphBuilderService.validate_batch_chunks([])

    with pytest.raises(ValueError, match="batch_size must be between 1 and 350"):
        GraphBuilderService.validate_batch_chunks(["chunk"], batch_size=351)

    with pytest.raises(ValueError, match="exceeds 10,000 characters"):
        GraphBuilderService.validate_batch_chunks(["x" * 10_001])

    # Valid chunks pass without error
    GraphBuilderService.validate_batch_chunks(["hello", "world"], batch_size=350)


def test_graph_builder_service_unit(monkeypatch):
    """Test GraphBuilderService methods against a fake Zep client."""
    created_graphs = []
    ontologies_set = []
    batches_processed = []

    class FakeGraphApi:
        def create(self, **kwargs):
            created_graphs.append(kwargs)

        def set_ontology(self, **kwargs):
            ontologies_set.append(kwargs)

        def delete(self, **kwargs):
            pass

    class FakeBatchApi:
        def create(self, metadata=None):
            return SimpleNamespace(batch_id="batch_123", metadata=metadata)

        def add(self, batch_id=None, items=None):
            return [
                SimpleNamespace(
                    episode_uuid=f"ep_{idx}",
                    sequence_index=idx,
                    status="succeeded",
                )
                for idx in range(len(items or []))
            ]

        def process(self, batch_id=None):
            batches_processed.append(batch_id)

        def get(self, batch_id=None):
            return SimpleNamespace(
                status="succeeded",
                progress=SimpleNamespace(percent_complete=100, succeeded_items=2),
            )

        def list_items(self, batch_id=None, limit=100, cursor=None):
            return SimpleNamespace(
                items=[
                    SimpleNamespace(
                        sequence_index=0,
                        status="succeeded",
                        episode_uuid="ep_0",
                        source_uuid="ep_0",
                    ),
                    SimpleNamespace(
                        sequence_index=1,
                        status="succeeded",
                        episode_uuid="ep_1",
                        source_uuid="ep_1",
                    ),
                ],
                next_cursor=None,
            )

    fake_client = SimpleNamespace(graph=FakeGraphApi(), batch=FakeBatchApi())
    monkeypatch.setattr(
        "app.services.graph_builder.get_zep_client", lambda api_key=None: fake_client
    )
    monkeypatch.setattr(
        "app.services.graph_builder.fetch_all_nodes",
        lambda client, graph_id: [
            SimpleNamespace(
                uuid_="node_1",
                name="Real-Time Booking",
                labels=["Entity", "FunctionalRequirement"],
                summary="Allows players to reserve courts in real time.",
                attributes={"priority": "High", "complexity": "Medium"},
                created_at="2026-10-16T18:00:00Z",
            ),
            SimpleNamespace(
                uuid_="node_2",
                name="Reservation",
                labels=["Entity", "DataEntity"],
                summary="Persistent court reservation record.",
                attributes={"storage_location": "PostgreSQL"},
                created_at="2026-10-16T18:00:00Z",
            ),
        ],
    )
    monkeypatch.setattr(
        "app.services.graph_builder.fetch_all_edges",
        lambda client, graph_id: [
            SimpleNamespace(
                uuid_="edge_1",
                name="DEPENDS_ON",
                fact="Real-Time Booking depends on Reservation.",
                fact_type="DEPENDS_ON",
                source_node_uuid="node_1",
                target_node_uuid="node_2",
                attributes={"details": "Core booking dependency"},
                created_at="2026-10-16T18:00:00Z",
                valid_at=None,
                invalid_at=None,
                expired_at=None,
                episodes=["ep_0"],
            )
        ],
    )

    builder = GraphBuilderService(api_key="test_zep_key")
    graph_id = builder.create_graph("Test Graph")
    assert graph_id.startswith("agora_")
    assert len(created_graphs) == 1

    builder.set_ontology(graph_id, _ONTOLOGY)
    assert len(ontologies_set) == 1
    entities_cls = ontologies_set[0]["entities"]["FunctionalRequirement"]
    assert "priority" in entities_cls.__annotations__
    assert "uuid" not in entities_cls.__annotations__  # reserved name filtered out

    submission = builder.add_text_batches(graph_id, ["chunk 1", "chunk 2"])
    assert submission.batch_id == "batch_123"
    assert batches_processed == ["batch_123"]

    episodes = builder._wait_for_batch(submission)
    assert episodes == ["ep_0", "ep_1"]

    graph_data = builder.get_graph_data(graph_id)
    assert graph_data["node_count"] == 2
    assert graph_data["edge_count"] == 1
    assert graph_data["nodes"][0]["attributes"] == {
        "priority": "High",
        "complexity": "Medium",
    }
    assert graph_data["nodes"][0]["type"] == "FunctionalRequirement"
    assert graph_data["edges"][0]["attributes"] == {"details": "Core booking dependency"}


class _FakeGraphBuilderService(GraphBuilderService):
    """Instant, deterministic GraphBuilderService stub for API endpoint tests."""

    def __init__(self, api_key=None):
        self.api_key = api_key

    def create_graph(self, name, *, graph_id=None, graph_id_callback=None):
        gid = graph_id or "agora_test_graph_01"
        if graph_id_callback:
            graph_id_callback(gid)
        return gid

    def set_ontology(self, graph_id, ontology):
        pass

    def add_text_batches(
        self,
        graph_id,
        chunks,
        batch_size=350,
        progress_callback=None,
        batch_created_callback=None,
    ):
        op_id = self.build_operation_id(graph_id, chunks)
        if batch_created_callback:
            batch_created_callback("batch_test_01", op_id)
        if progress_callback:
            progress_callback("Submitting batch...", 1.0)
        return BatchSubmission(
            batch_id="batch_test_01",
            operation_id=op_id,
            episode_uuids=["ep_1"],
            item_count=len(chunks),
        )

    def _wait_for_batch(self, submission, progress_callback=None, timeout=None):
        if progress_callback:
            progress_callback("Processed", 1.0)
        return ["ep_1"]

    def get_graph_data(self, graph_id):
        return {
            "graph_id": graph_id,
            "nodes": [
                {
                    "uuid": "n0",
                    "id": "n0",
                    "name": "Login",
                    "label": "Login",
                    "type": "FunctionalRequirement",
                    "labels": ["Entity", "FunctionalRequirement"],
                    "summary": "User authentication capability",
                    "attributes": {"priority": "High"},
                    "created_at": "2026-10-16T18:00:00Z",
                },
                {
                    "uuid": "n1",
                    "id": "n1",
                    "name": "User",
                    "label": "User",
                    "type": "DataEntity",
                    "labels": ["Entity", "DataEntity"],
                    "summary": "User account model",
                    "attributes": {"storage_location": "PostgreSQL"},
                    "created_at": "2026-10-16T18:00:00Z",
                },
            ],
            "edges": [
                {
                    "uuid": "e0",
                    "id": "e0",
                    "name": "DEPENDS_ON",
                    "type": "DEPENDS_ON",
                    "fact": "Login depends on User",
                    "fact_type": "DEPENDS_ON",
                    "source_node_uuid": "n0",
                    "target_node_uuid": "n1",
                    "source": "n0",
                    "target": "n1",
                    "source_node_name": "Login",
                    "target_node_name": "User",
                    "attributes": {"details": "Auth requires user record"},
                    "created_at": "2026-10-16T18:00:00Z",
                    "valid_at": None,
                    "invalid_at": None,
                    "expired_at": None,
                    "episodes": ["ep_1"],
                },
            ],
            "node_count": 2,
            "edge_count": 1,
        }


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(Config, "ZEP_API_KEY", "test_zep_key")
    monkeypatch.setattr("app.api.graph_routes.GraphBuilderService", _FakeGraphBuilderService)

    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def _make_project_with_ontology():
    project = ProjectManager.create_project(name="Build Test")
    project.ontology = _ONTOLOGY
    project.status = ProjectStatus.ONTOLOGY_GENERATED
    ProjectManager.save_project(project)
    ProjectManager.save_extracted_text(project.project_id, "The system shall authenticate users.")
    return project.project_id


def test_build_then_fetch_graph(client):
    pid = _make_project_with_ontology()

    started = client.post("/api/graph/build", json={"project_id": pid})
    assert started.status_code == 202
    task_id = started.get_json()["data"]["task_id"]

    status = {}
    for _ in range(50):
        status = client.get(f"/api/graph/build/status/{task_id}").get_json()["data"]
        if status["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert status["status"] == "completed", status
    assert status["result"]["node_count"] == 2
    assert status["result"]["edge_count"] == 1
    assert status["result"]["graph_id"] == "agora_test_graph_01"

    data = client.get(f"/api/graph/data/{pid}")
    assert data.status_code == 200
    body = data.get_json()["data"]
    assert body["node_count"] == 2
    assert body["edge_count"] == 1
    assert body["nodes"][0]["attributes"] == {"priority": "High"}
    assert body["edges"][0]["type"] == "DEPENDS_ON"

    # Project status + counts persisted.
    project = ProjectManager.get_project(pid)
    assert project.status == ProjectStatus.GRAPH_COMPLETED
    assert project.graph_node_count == 2
    assert project.graph_id == "agora_test_graph_01"


def test_build_requires_ontology(client):
    project = ProjectManager.create_project(name="No Ontology")
    resp = client.post("/api/graph/build", json={"project_id": project.project_id})
    assert resp.status_code == 400
    assert resp.get_json()["success"] is False


def test_graph_data_404_before_build(client):
    pid = _make_project_with_ontology()
    assert client.get(f"/api/graph/data/{pid}").status_code == 404


def test_build_status_404_for_unknown_task(client):
    assert client.get("/api/graph/build/status/nope").status_code == 404


class _GraphSource:
    def __init__(self, graph=None, error=None):
        self.graph, self.error = graph, error

    def get_graph_data(self, graph_id):
        if self.error:
            raise self.error
        return self.graph


@pytest.fixture()
def built_project(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    project = ProjectManager.create_project(name="Live Graph")
    project.graph_id = "agora_live_graph"
    ProjectManager.save_project(project)
    ProjectManager.save_graph(project.project_id, {"nodes": [{"uuid": "n0"}], "edges": []})
    return project


def test_load_project_graph_reads_zep_and_refreshes_the_saved_copy(built_project):
    """Knowledge added on Zep after the build is served live and replaces the saved copy."""
    latest = {"nodes": [{"uuid": "n0"}, {"uuid": "n1"}], "edges": [{"uuid": "e0"}]}

    graph, live = load_project_graph(built_project, _GraphSource(latest))

    assert live is True and graph == latest
    assert ProjectManager.get_graph(built_project.project_id) == latest


def test_load_project_graph_falls_back_to_the_saved_copy(built_project):
    """When Zep cannot be read (or is not configured) the copy saved at build time is served."""
    saved = ProjectManager.get_graph(built_project.project_id)

    assert load_project_graph(built_project, _GraphSource(error=RuntimeError("404 not found"))) == (saved, False)
    assert load_project_graph(built_project, None) == (saved, False)
