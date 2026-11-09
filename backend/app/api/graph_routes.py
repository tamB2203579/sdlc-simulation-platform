"""Graph API routes: project ingestion + ontology generation + Zep graph build."""

from contextlib import nullcontext
import os
import re
import threading
import traceback

from flask import Blueprint, jsonify, request
from zep_cloud import NotFoundError

from app.config import Config
from app.models.project_model import DEFAULT_PROJECT_NAME, ProjectManager, ProjectStatus, project_name_from
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.document_parser import parse_document
from app.services.document_parser.errors import CorruptedFileError, DocumentParserError, EmptyDocumentError
from app.services.graph_builder import GraphBuilderService, PersistedBatch, load_project_graph
from app.services.ontology_generator import OntologyGenerator
from app.services.simulation_runner import SimulationRunner
from app.models.task_model import TaskStatus, task_manager
from app.services.text_processor import clean_text
from app.utils.llm_client import LLMResponseError
from app.utils.locks import KeyedLocks
from app.utils.logger import get_logger
from app.utils.request_body import json_object_body
from app.utils.zep_client import graph_lifecycle_lock

logger = get_logger(__name__)

graph_bp = Blueprint("graph", __name__, url_prefix="/api/graph")

# Serializes build claims and completion writes per project within this process.
_build_locks: KeyedLocks[threading.Lock] = KeyedLocks(threading.Lock)


class GraphInUseError(RuntimeError):
    """Raised when attempting to delete a Zep graph that a running meeting uses."""


def _project_has_active_build(project) -> bool:
    return (
        project.status == ProjectStatus.GRAPH_BUILDING
        and task_manager.is_active(project.graph_build_task_id)
    )


def _clear_project_graph_reference(project) -> None:
    project.graph_id = None
    project.graph_build_task_id = None
    project.zep_batch_id = None
    project.zep_batch_operation_id = None
    project.graph_node_count = 0
    project.graph_edge_count = 0
    project.error = None


def _delete_cloud_graph_if_present(graph_id: str | None) -> None:
    """Delete a referenced Zep Cloud graph without retrying the mutation."""
    if not graph_id or not Config.ZEP_API_KEY:
        return
    with graph_lifecycle_lock(graph_id):
        try:
            GraphBuilderService(api_key=Config.ZEP_API_KEY).delete_graph(graph_id)
        except NotFoundError:
            logger.info("Zep Cloud graph already absent: %s", graph_id)


def _ensure_no_running_meeting(project) -> None:
    """Raise GraphInUseError while a meeting of the project, or any meeting on its graph, is running, since it reads and writes the graph."""
    for sim in SimulationManager.list_simulations(limit=None):
        uses_graph = sim.project_id == project.project_id or (project.graph_id and sim.graph_id == project.graph_id)
        if not uses_graph or sim.status != SimulationStatus.RUNNING:
            continue
        SimulationRunner.reconcile(sim.simulation_id)
        current = SimulationManager.get_simulation(sim.simulation_id)
        if current is not None and current.status == SimulationStatus.RUNNING:
            raise GraphInUseError(f"Simulation {sim.simulation_id} is using this graph; stop the meeting first")


def _reused_build_response(project, message: str):
    """202 response pointing the caller at the project's existing build task."""
    return jsonify({
        "success": True,
        "data": {
            "project_id": project.project_id,
            "task_id": project.graph_build_task_id,
            "graph_id": project.graph_id,
            "reused": True,
            "message": message,
        },
    }), 202


def _skip_reason(error: DocumentParserError) -> str:
    """Why an upload was skipped, in words safe to send to the client: parser messages can hold server paths."""
    if isinstance(error, EmptyDocumentError):
        return "The file has no extractable text."
    if isinstance(error, CorruptedFileError):
        return "The file is corrupted or encrypted."
    return "Unsupported file type."


def _discard_upload(path: str) -> None:
    """Remove a skipped upload; one that is still locked goes away with its project."""
    try:
        os.remove(path)
    except OSError as error:
        logger.warning("Could not remove skipped upload %s: %s", path, error)


def allowed_file(filename: str) -> bool:
    """True if the filename's extension is in the configured whitelist."""
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in Config.ALLOWED_EXTENSION


@graph_bp.route("/ontology/generate", methods=["POST"])
def generate_ontology():
    """Upload documents and generate an ontology schema for a new project.

    Request (multipart/form-data):
        files: one or more uploaded documents (PDF/MD/TXT/DOCX)
        simulation_requirement: simulation objective description (required)
        project_name: project name (optional)
        additional_context: extra domain notes (optional)

    Returns:
        {
            "success": true,
            "data": {
                "project_id": "proj_xxxx",
                "project_name": "...",
                "ontology": {"entity_types": [...], "edge_types": [...]},
                "analysis_summary": "...",
                "files": [...],
                "total_text_length": 12345
            }
        }
    """
    project = None
    try:
        logger.info("=== Ontology generation started ===")

        simulation_requirement = (request.form.get("simulation_requirement", "") or "").strip()
        project_name = (request.form.get("project_name") or "").strip()
        additional_context = request.form.get("additional_context", "")

        if not simulation_requirement:
            return jsonify({
                "success": False,
                "error": "A simulation requirement is required.",
            }), 400

        uploaded_files = request.files.getlist("files")
        if not uploaded_files or all(not f.filename for f in uploaded_files):
            return jsonify({
                "success": False,
                "error": "At least one document file is required.",
            }), 400

        # Create the project and record the simulation brief.
        project = ProjectManager.create_project(name=project_name or DEFAULT_PROJECT_NAME)
        project.simulation_requirement = simulation_requirement
        logger.info("Created project: %s", project.project_id)

        document_texts: list[str] = []
        skipped_files: list[dict[str, str]] = []
        all_text = ""

        for file in uploaded_files:
            if not file or not file.filename:
                continue
            if not allowed_file(file.filename):
                skipped_files.append({"filename": file.filename, "reason": "Unsupported file type."})
                continue

            file_info = ProjectManager.save_file_to_project(project.project_id, file, file.filename)
            text = ""
            reason = "No usable text after cleaning."
            try:
                text = clean_text(parse_document(file_info["path"]).text)
            except DocumentParserError as parse_error:
                logger.warning("Skipping upload %s: %s", file.filename, parse_error)
                reason = _skip_reason(parse_error)
            if not text:
                _discard_upload(file_info["path"])
                skipped_files.append({"filename": file.filename, "reason": reason})
                continue

            project.files.append({
                "filename": file_info["original_filename"],
                "size": file_info["size"],
            })
            document_texts.append(text)
            all_text += f"\n\n=== {file_info['original_filename']} ===\n{text}"

        if not document_texts:
            ProjectManager.delete_project(project.project_id)
            reasons = "; ".join(f"{item['filename']}: {item['reason']}" for item in skipped_files)
            return jsonify({
                "success": False,
                "error": f"No supported documents could be processed. {reasons}".strip(),
                "data": {"skipped_files": skipped_files},
            }), 400

        project.total_text_length = len(all_text)
        ProjectManager.save_extracted_text(project.project_id, all_text)
        logger.info("Text extraction complete: %d characters", len(all_text))

        logger.info("Calling LLM to generate ontology definition...")
        generator = OntologyGenerator()
        ontology = generator.generate(
            document_text=document_texts,
            simulation_requirement=simulation_requirement,
            additional_context=additional_context if additional_context else None,
        )

        entity_count = len(ontology.get("entity_types", []))
        edge_count = len(ontology.get("edge_types", []))
        logger.info(
            "Ontology generated: %d entity type(s), %d edge type(s)",
            entity_count,
            edge_count,
        )

        project.ontology = {
            "entity_types": ontology.get("entity_types", []),
            "edge_types": ontology.get("edge_types", []),
        }
        project.analysis_summary = ontology.get("analysis_summary", "")
        # A name the user typed wins; otherwise the one the model read from the documents.
        project.name = project_name_from(
            project_name or ontology.get("project_name"), [f["filename"] for f in project.files]
        )
        project.status = ProjectStatus.ONTOLOGY_GENERATED
        ProjectManager.save_project(project)
        logger.info("=== Ontology generation complete === project: %s", project.project_id)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project.project_id,
                "name": project.name,
                "project_name": project.name,
                "status": project.status.value,
                "ontology": project.ontology,
                "analysis_summary": project.analysis_summary,
                "files": project.files,
                "skipped_files": skipped_files,
                "total_text_length": project.total_text_length,
            },
        })

    except Exception as error:
        provider_status = getattr(error, "status_code", None)
        request_id = getattr(error, "request_id", None)

        if isinstance(error, LLMResponseError):
            public_error = str(error)
            response_status = 502
            logger.exception("LLM returned an unusable ontology response")
        elif isinstance(provider_status, int):
            public_error = f"LLM provider request failed (HTTP {provider_status})"
            if request_id:
                safe_request_id = re.sub(
                    r"[^a-zA-Z0-9._:-]", "", str(request_id)
                )[:128]
                if safe_request_id:
                    public_error += f" (request_id: {safe_request_id})"
            response_status = 502
            logger.error(
                "Ontology provider request failed: type=%s status=%s request_id=%s",
                type(error).__name__,
                provider_status,
                request_id or "unknown",
            )
        else:
            public_error = "Ontology generation failed; check the server logs"
            response_status = 500
            logger.exception("Unexpected ontology generation failure")

        response_data = None
        if project is not None:
            project.status = ProjectStatus.FAILED
            project.error = public_error
            try:
                ProjectManager.save_project(project)
            except Exception:
                logger.exception(
                    "Failed to persist ontology failure for project %s",
                    project.project_id,
                )
            response_data = {"project_id": project.project_id}

        payload = {"success": False, "error": public_error}
        if response_data is not None:
            payload["data"] = response_data
        return jsonify(payload), response_status


@graph_bp.post("/build")
def build_graph():
    """Serialize build claims for the same project within this process."""
    data = json_object_body()
    project_id = str(data.get("project_id") or "").strip()
    if not ProjectManager.is_valid_project_id(project_id):
        return _build_graph_impl(data)
    with _build_locks.get(project_id):
        return _build_graph_impl(data)


def _build_graph_impl(data: dict):
    """Start a background Zep knowledge-graph build for a project."""
    try:
        logger.info("=== Starting knowledge graph build ===")

        if not Config.ZEP_API_KEY:
            return jsonify({
                "success": False,
                "error": "ZEP_API_KEY is not configured",
            }), 500

        project_id = str(data.get("project_id") or "").strip()
        if not project_id:
            return jsonify({"success": False, "error": "project_id is required"}), 400

        project = ProjectManager.get_project(project_id)
        if project is None:
            return jsonify({"success": False, "error": "Project not found"}), 404

        force = data.get("force", False)
        if not isinstance(force, bool):
            return jsonify({
                "success": False,
                "error": "force must be a JSON boolean",
            }), 400

        if project.status == ProjectStatus.CREATED or not project.ontology or not project.ontology.get("entity_types"):
            return jsonify({
                "success": False,
                "error": "Generate the ontology before building the graph.",
            }), 400

        resume = None
        if project.status == ProjectStatus.GRAPH_BUILDING:
            if _project_has_active_build(project):
                return _reused_build_response(project, "Graph build is already in progress.")

            if (
                not force
                and project.graph_id
                and project.zep_batch_id
                and project.zep_batch_operation_id
            ):
                builder = GraphBuilderService(api_key=Config.ZEP_API_KEY)
                batch_summary = builder.get_batch_summary(project.zep_batch_id)
                if getattr(batch_summary, "status", None) in {
                    "queued",
                    "processing",
                    "succeeded",
                }:
                    resume = PersistedBatch(
                        graph_id=project.graph_id,
                        batch_id=project.zep_batch_id,
                        operation_id=project.zep_batch_operation_id,
                    )

            if resume is None:
                project.status = ProjectStatus.FAILED
                project.error = (
                    "Graph build task is no longer present; the persisted Zep "
                    "batch cannot be resumed automatically"
                )
                ProjectManager.save_project(project)
                if not force:
                    return jsonify({
                        "success": False,
                        "error": project.error,
                        "task_id": project.graph_build_task_id,
                        "recoverable": True,
                    }), 409

        if (
            project.status == ProjectStatus.GRAPH_COMPLETED
            and not force
            and project.graph_id
        ):
            return _reused_build_response(project, "Graph build already completed.")

        graph_name = data.get("graph_name", project.name or "Agora Graph")
        chunk_size = data.get("chunk_size", project.chunk_size or Config.DEFAULT_CHUNK_SIZE)
        chunk_overlap = data.get("chunk_overlap", project.chunk_overlap or Config.DEFAULT_CHUNK_OVERLAP)
        if not isinstance(chunk_size, int) or chunk_size <= 0:
            return jsonify({"success": False, "error": "chunk_size must be a positive integer"}), 400
        if (
            not isinstance(chunk_overlap, int)
            or chunk_overlap < 0
            or chunk_overlap >= chunk_size
        ):
            return jsonify({
                "success": False,
                "error": "chunk_overlap must satisfy 0 <= chunk_overlap < chunk_size",
            }), 400

        project.chunk_size = chunk_size
        project.chunk_overlap = chunk_overlap

        text = ProjectManager.get_extracted_text(project_id)
        if not text:
            return jsonify({
                "success": False,
                "error": "Extracted text not found for project.",
            }), 400

        ontology = project.ontology

        # Clean up previous graph on rebuild after failure or forced rebuild
        if project.status == ProjectStatus.FAILED or (
            force and project.status == ProjectStatus.GRAPH_COMPLETED
        ):
            graph_id_to_delete = project.graph_id
            graph_guard = (
                graph_lifecycle_lock(graph_id_to_delete)
                if graph_id_to_delete
                else nullcontext()
            )
            # Checked under the graph lock, which a meeting start also holds, so none can start in between.
            with graph_guard:
                _ensure_no_running_meeting(project)
                _delete_cloud_graph_if_present(graph_id_to_delete)
                project.status = ProjectStatus.ONTOLOGY_GENERATED
                _clear_project_graph_reference(project)
                ProjectManager.save_project(project)

        task = task_manager.create(task_type="graph_build")
        task_id = task.task_id
        logger.info("Created graph build task: task_id=%s, project_id=%s", task_id, project_id)

        project.status = ProjectStatus.GRAPH_BUILDING
        project.graph_build_task_id = task_id
        ProjectManager.save_project(project)

        def build_task():
            build_logger = get_logger("agora.build")
            try:
                build_logger.info("[%s] Starting knowledge graph build...", task_id)
                task_manager.update(
                    task_id,
                    status=TaskStatus.PROCESSING,
                    message="Initializing Zep graph service...",
                )

                # Each save re-reads project.json so changes made during the build (e.g. run mode) survive.
                def remember_graph(gid: str) -> None:
                    ProjectManager.update_project(project_id, lambda p: setattr(p, "graph_id", gid))

                def remember_batch(batch_id: str | None, operation_id: str) -> None:
                    def apply(p) -> None:
                        p.zep_batch_id = batch_id
                        p.zep_batch_operation_id = operation_id
                    ProjectManager.update_project(project_id, apply)

                result = GraphBuilderService(api_key=Config.ZEP_API_KEY).build_graph(
                    text,
                    ontology,
                    graph_name=graph_name,
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                    resume=resume,
                    progress_callback=lambda msg, progress: task_manager.update(
                        task_id, message=msg, progress=progress
                    ),
                    graph_id_callback=remember_graph,
                    batch_created_callback=remember_batch,
                )

                ProjectManager.save_graph(project_id, result.graph_data)

                node_count = result.graph_data.get("node_count", 0)
                edge_count = result.graph_data.get("edge_count", 0)
                build_logger.info(
                    "[%s] Graph build complete: graph_id=%s, nodes=%d, edges=%d",
                    task_id,
                    result.graph_id,
                    node_count,
                    edge_count,
                )

                with _build_locks.get(project_id):
                    def complete(p) -> None:
                        p.status = ProjectStatus.GRAPH_COMPLETED
                        p.graph_node_count = node_count
                        p.graph_edge_count = edge_count
                        p.error = None
                    ProjectManager.update_project(project_id, complete)
                    task_manager.complete(
                        task_id,
                        {
                            "project_id": project_id,
                            "graph_id": result.graph_id,
                            "node_count": node_count,
                            "edge_count": edge_count,
                            "chunk_count": result.chunk_count,
                            "zep_batch_id": result.batch_id,
                        },
                        message="Knowledge Graph build completed successfully.",
                    )

            except Exception as e:
                build_logger.error("[%s] Graph build failed: %s", task_id, str(e))
                build_logger.debug(traceback.format_exc())

                task_manager.fail(task_id, str(e), message=f"Graph build failed: {str(e)}")
                with _build_locks.get(project_id):
                    def fail(p) -> None:
                        p.status = ProjectStatus.FAILED
                        p.error = str(e)
                    try:
                        ProjectManager.update_project(project_id, fail)
                    except OSError:
                        build_logger.exception("[%s] Could not record the failed build", task_id)

        thread = threading.Thread(target=build_task, daemon=True)
        thread.start()

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "resumed": resume is not None,
                "message": f"Graph build task started ({task_id}).",
            },
        }), 202

    except GraphInUseError as e:
        return jsonify({"success": False, "error": str(e)}), 409
    except Exception:
        logger.exception("Could not start the graph build")
        return jsonify({
            "success": False,
            "error": "The graph build could not be started; check the server logs",
        }), 500


@graph_bp.get("/build/status/<task_id>")
@graph_bp.get("/task/<task_id>")
def get_build_status(task_id: str):
    """Return the progress/result of a graph build task."""
    task = task_manager.get(task_id)
    if task is None:
        return jsonify({"success": False, "error": "Task not found"}), 404
    return jsonify({"success": True, "data": task.to_dict()})


@graph_bp.get("/data/<project_id>")
def get_graph_data(project_id: str):
    """Return a project's entity-relation graph, read live from Zep so knowledge added during a meeting shows up.

    Only project ids are accepted: a bare Zep graph_id could name any graph on the account.
    """
    project = ProjectManager.get_project(project_id)
    if project is None:
        return jsonify({"success": False, "error": "Project not found"}), 404
    builder = GraphBuilderService(api_key=Config.ZEP_API_KEY) if Config.ZEP_API_KEY else None
    graph, live = load_project_graph(project, builder, fresh=request.args.get("fresh") == "1")
    if graph is None:
        return jsonify({"success": False, "error": "Graph not built yet"}), 404
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    return jsonify({
        "success": True,
        "data": {
            "graph_id": graph.get("graph_id") or project.graph_id,
            "nodes": nodes,
            "edges": edges,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "live": live,
        },
    })
