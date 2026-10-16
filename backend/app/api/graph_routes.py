"""Graph API routes: project ingestion + ontology generation (Step 1)."""

import re

from flask import Blueprint, jsonify, request

from app.config import Config
from app.models.project_model import ProjectManager, ProjectStatus
from app.services.document_parser import parse_document
from app.services.ontology_generator import OntologyGenerator
from app.services.text_processor import clean_text
from app.utils.llm_client import LLMResponseError
from app.utils.logger import get_logger

logger = get_logger(__name__)

graph_bp = Blueprint("graph", __name__, url_prefix="/api/graph")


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
                "project_name": project.name,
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
            # Provider exception bodies may echo request content. Keep the
            # server log useful without serializing the exception body.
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
