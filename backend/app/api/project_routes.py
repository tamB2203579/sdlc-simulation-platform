"""Project API routes: create a project from a brief + uploaded documents."""

import os

from flask import Blueprint, abort, jsonify, request
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from app.config import Config
from app.models.project_model import Project
from app.utils.logger import get_logger

logger = get_logger(__name__)

project_bp = Blueprint("projects", __name__, url_prefix="/api/projects")


def _has_allowed_extension(filename: str) -> bool:
    """True if the filename's extension is in the configured whitelist."""
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in Config.ALLOWED_EXTENSION


def _derive_name(description: str, file_names: list[str]) -> str:
    """Pick a human-readable project name from the brief or first filename."""
    for line in description.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:80]
    if file_names:
        return file_names[0]
    return "Untitled Project"


def _save_uploads(project_id: str, files: list[FileStorage]) -> list[str]:
    """Validate and store uploaded files under uploads/<project_id>/.

    Returns the list of stored filenames. Aborts with 400 on an unsupported
    file type.
    """
    saved: list[str] = []
    if not files:
        return saved

    # Validate everything before touching the filesystem, so a rejected file
    # never leaves behind a partial/empty project directory.
    for storage in files:
        if storage and storage.filename and not _has_allowed_extension(
            storage.filename
        ):
            abort(400, f"Unsupported file type: {storage.filename}")

    target_dir = os.path.join(Config.UPLOAD_FOLDER, project_id)
    os.makedirs(target_dir, exist_ok=True)

    for storage in files:
        if not storage or not storage.filename:
            continue
        safe_name = secure_filename(storage.filename)
        storage.save(os.path.join(target_dir, safe_name))
        saved.append(safe_name)

    return saved


@project_bp.post("")
def create_project():
    """Create a new project from a description and/or uploaded documents."""
    description = (request.form.get("description") or "").strip()
    files = [f for f in request.files.getlist("files") if f and f.filename]

    if not description and not files:
        abort(400, "Provide a project description or at least one file.")

    project = Project(name="", description=description)
    project.file_names = _save_uploads(project.project_id, files)
    project.name = _derive_name(description, project.file_names)
    project.save()

    logger.info(
        "Created project %s (%d file(s))",
        project.project_id,
        len(project.file_names),
    )
    return jsonify(project.to_dict()), 201


@project_bp.get("/<project_id>")
def get_project(project_id: str):
    """Return a single project's metadata, or 404."""
    project = Project.get(project_id)
    if project is None:
        abort(404, "Project not found")
    return jsonify(project.to_dict())
