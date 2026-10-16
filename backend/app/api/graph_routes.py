"""Graph API routes: project ingestion + ontology generation + Zep graph build (Step 1)."""

from contextlib import nullcontext
import re
import threading
import traceback

from flask import Blueprint, jsonify, request
from zep_cloud import NotFoundError

from app.config import Config
from app.models.project_model import ProjectManager, ProjectStatus
from app.services.document_parser import parse_document
from app.services.graph_builder import BatchSubmission, GraphBuilderService
from app.services.ontology_generator import OntologyGenerator
from app.models.task_model import TaskStatus, task_manager
from app.services.text_processor import chunk_text, clean_text
from app.utils.llm_client import LLMResponseError
from app.utils.logger import get_logger
from app.utils.zep_client import get_graph_readers, graph_lifecycle_lock

logger = get_logger(__name__)

graph_bp = Blueprint("graph", __name__, url_prefix="/api/graph")

_build_locks: dict[str, threading.Lock] = {}
_build_locks_guard = threading.Lock()


class GraphInUseError(RuntimeError):
    """Raised when attempting to delete a Zep graph that has active readers."""


def _project_build_lock(project_id: str) -> threading.Lock:
    with _build_locks_guard:
        return _build_locks.setdefault(project_id, threading.Lock())


def _project_has_active_build(project) -> bool:
    if project.status != ProjectStatus.GRAPH_BUILDING:
        return False
    if not project.graph_build_task_id:
        return False
    task = task_manager.get(project.graph_build_task_id)
    return bool(task and task.status in {TaskStatus.PENDING, TaskStatus.PROCESSING})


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
        active_readers = get_graph_readers(graph_id)
        if active_readers:
            raise GraphInUseError(
                f"Graph {graph_id} is in use by active reader(s): {', '.join(active_readers)}"
            )
        try:
            GraphBuilderService(api_key=Config.ZEP_API_KEY).delete_graph(graph_id)
        except NotFoundError:
            logger.info("Zep Cloud graph already absent: %s", graph_id)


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
        project_name = request.form.get("project_name", "Unnamed Project")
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
        project = ProjectManager.create_project(name=project_name)
        project.simulation_requirement = simulation_requirement
        logger.info("Created project: %s", project.project_id)

        # Save files and extract text.
        document_texts: list[str] = []
        all_text = ""

        for file in uploaded_files:
            if file and file.filename and allowed_file(file.filename):
                file_info = ProjectManager.save_file_to_project(
                    project.project_id, file, file.filename
                )
                project.files.append({
                    "filename": file_info["original_filename"],
                    "size": file_info["size"],
                })

                # Parse + clean the document text.
                parsed = parse_document(file_info["path"])
                text = clean_text(parsed.text)
                document_texts.append(text)
                all_text += f"\n\n=== {file_info['original_filename']} ===\n{text}"

        if not document_texts:
            ProjectManager.delete_project(project.project_id)
            return jsonify({
                "success": False,
                "error": "No supported documents could be processed.",
            }), 400

        # Persist the merged extracted text.
        project.total_text_length = len(all_text)
        ProjectManager.save_extracted_text(project.project_id, all_text)
        logger.info("Text extraction complete: %d characters", len(all_text))

        # Generate the ontology schema.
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
    data = request.get_json(silent=True) or {}
    project_id = (data.get("project_id") or "").strip()
    if not project_id:
        return _build_graph_impl(data)
    with _project_build_lock(project_id):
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

        project_id = (data.get("project_id") or "").strip()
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

        resume_existing_batch = False
        if project.status == ProjectStatus.GRAPH_BUILDING:
            if _project_has_active_build(project):
                return jsonify({
                    "success": True,
                    "data": {
                        "project_id": project_id,
                        "task_id": project.graph_build_task_id,
                        "graph_id": project.graph_id,
                        "reused": True,
                        "message": "Graph build is already in progress.",
                    },
                }), 202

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
                    resume_existing_batch = True

            if not resume_existing_batch:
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
            and project.graph_build_task_id
            and task_manager.get(project.graph_build_task_id) is not None
        ):
            return jsonify({
                "success": True,
                "data": {
                    "project_id": project_id,
                    "task_id": project.graph_build_task_id,
                    "graph_id": project.graph_id,
                    "reused": True,
                    "message": "Graph build already completed.",
                },
            }), 202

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
            with graph_guard:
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

                builder = GraphBuilderService(api_key=Config.ZEP_API_KEY)

                task_manager.update(
                    task_id,
                    message="Splitting document into chunks...",
                    progress=5,
                )
                chunks = [
                    c.text
                    for c in chunk_text(
                        text,
                        chunk_size=chunk_size,
                        chunk_overlap=chunk_overlap,
                    )
                ]
                builder.validate_batch_chunks(chunks, batch_size=350)
                total_chunks = len(chunks)

                if resume_existing_batch:
                    graph_id = project.graph_id
                    operation_id = builder.build_operation_id(graph_id, chunks)
                    if operation_id != project.zep_batch_operation_id:
                        raise RuntimeError(
                            "Persisted Zep batch does not match the current graph input"
                        )
                    submission = BatchSubmission(
                        batch_id=project.zep_batch_id,
                        operation_id=operation_id,
                        episode_uuids=[],
                        item_count=total_chunks,
                    )
                    task_manager.update(
                        task_id,
                        message="Waiting for Zep to finish processing batch...",
                        progress=55,
                    )
                else:
                    task_manager.update(
                        task_id,
                        message="Creating Zep knowledge graph...",
                        progress=10,
                    )

                    def remember_graph(gid: str) -> None:
                        project.graph_id = gid
                        ProjectManager.save_project(project)

                    graph_id = builder.create_graph(
                        name=graph_name,
                        graph_id_callback=remember_graph,
                    )

                    task_manager.update(
                        task_id,
                        message="Registering ontology schema on Zep...",
                        progress=15,
                    )
                    builder.set_ontology(graph_id, ontology)

                    def add_progress_callback(msg: str, progress_ratio: float) -> None:
                        progress = 15 + int(progress_ratio * 40)  # 15% - 55%
                        task_manager.update(
                            task_id,
                            message=msg,
                            progress=progress,
                        )

                    task_manager.update(
                        task_id,
                        message=f"Submitting {total_chunks} chunk(s) to Zep batch API...",
                        progress=15,
                    )

                    def remember_batch(batch_id: str | None, operation_id: str) -> None:
                        project.zep_batch_id = batch_id
                        project.zep_batch_operation_id = operation_id
                        ProjectManager.save_project(project)

                    submission = builder.add_text_batches(
                        graph_id,
                        chunks,
                        batch_size=350,
                        progress_callback=add_progress_callback,
                        batch_created_callback=remember_batch,
                    )

                task_manager.update(
                    task_id,
                    message="Waiting for Zep to process episodes and extract entities...",
                    progress=55,
                )

                def wait_progress_callback(msg: str, progress_ratio: float) -> None:
                    progress = 55 + int(progress_ratio * 35)  # 55% - 90%
                    task_manager.update(
                        task_id,
                        message=msg,
                        progress=progress,
                    )

                builder._wait_for_batch(submission, wait_progress_callback)

                task_manager.update(
                    task_id,
                    message="Fetching extracted graph data from Zep...",
                    progress=95,
                )
                graph_data = builder.get_graph_data(graph_id)

                # Persist full graph data locally to graph.json
                ProjectManager.save_graph(project_id, graph_data)

                node_count = graph_data.get("node_count", 0)
                edge_count = graph_data.get("edge_count", 0)
                build_logger.info(
                    "[%s] Graph build complete: graph_id=%s, nodes=%d, edges=%d",
                    task_id,
                    graph_id,
                    node_count,
                    edge_count,
                )

                with _project_build_lock(project_id):
                    project.status = ProjectStatus.GRAPH_COMPLETED
                    project.graph_node_count = node_count
                    project.graph_edge_count = edge_count
                    project.error = None
                    ProjectManager.save_project(project)
                    task_manager.update(
                        task_id,
                        status=TaskStatus.COMPLETED,
                        message="Knowledge graph build complete.",
                        progress=100,
                        result={
                            "project_id": project_id,
                            "graph_id": graph_id,
                            "node_count": node_count,
                            "edge_count": edge_count,
                            "chunk_count": total_chunks,
                            "zep_batch_id": submission.batch_id,
                        },
                    )

            except Exception as e:
                build_logger.error("[%s] Graph build failed: %s", task_id, str(e))
                build_logger.debug(traceback.format_exc())

                with _project_build_lock(project_id):
                    project.status = ProjectStatus.FAILED
                    project.error = str(e)
                    ProjectManager.save_project(project)

                    task_manager.update(
                        task_id,
                        status=TaskStatus.FAILED,
                        message=f"Graph build failed: {str(e)}",
                        error=str(e),
                    )

        thread = threading.Thread(target=build_task, daemon=True)
        thread.start()

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "resumed": resume_existing_batch,
                "message": f"Graph build task started ({task_id}).",
            },
        }), 202

    except GraphInUseError as e:
        return jsonify({"success": False, "error": str(e)}), 409
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc(),
        }), 500


@graph_bp.get("/build/status/<task_id>")
@graph_bp.get("/task/<task_id>")
def get_build_status(task_id: str):
    """Return the progress/result of a graph build task."""
    task = task_manager.get(task_id)
    if task is None:
        return jsonify({"success": False, "error": "Task not found"}), 404
    return jsonify({"success": True, "data": task.to_dict()})


@graph_bp.get("/data/<identifier>")
def get_graph_data(identifier: str):
    """Return the extracted entity-relation graph for a project_id or graph_id."""
    project = ProjectManager.get_project(identifier)
    if project is not None:
        graph = ProjectManager.get_graph(identifier)
        if graph is None and project.graph_id and Config.ZEP_API_KEY:
            try:
                builder = GraphBuilderService(api_key=Config.ZEP_API_KEY)
                graph = builder.get_graph_data(project.graph_id)
                ProjectManager.save_graph(identifier, graph)
            except Exception as exc:
                logger.warning("Failed to fetch graph %s from Zep: %s", project.graph_id, exc)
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
            },
        })

    # Fallback: treat identifier as a direct Zep graph_id
    if not Config.ZEP_API_KEY:
        return jsonify({"success": False, "error": "Project not found"}), 404
    try:
        builder = GraphBuilderService(api_key=Config.ZEP_API_KEY)
        graph_data = builder.get_graph_data(identifier)
        return jsonify({"success": True, "data": graph_data})
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc(),
        }), 500

