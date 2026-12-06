"""Simulation API routes: sessions, preparation, personas, configuration, run control, run monitoring and raw meeting data."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import os
import shutil
import sqlite3
import tempfile
import threading

from flask import Blueprint, jsonify, request

from app.api.graph_routes import _skip_reason, allowed_file
from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_config_model import SimulationParameters, config_type_error
from app.models.simulation_model import SimulationManager, SimulationState, SimulationStatus
from app.models.task_model import task_manager, TaskStatus
from app.services.meeting.run_state import RunStore
from app.services.meeting.transcript import fetch_utterances
from app.services.requirements.decisions import requirements_with_decisions
from app.services.persona_generator import (
    PersonaGenerationError,
    RosterLockedError,
    generate_and_save_profiles,
    generate_custom_profile,
)
from app.services.document_parser import DocumentParserError, parse_document
from app.services.graph_builder import GraphBuilderService
from app.services.simulation_config_generator import generate_and_save_config
from app.services.simulation_continuation import (
    ContinuationError,
    continue_simulation,
    ingest_added_documents,
    new_simulation,
)
from app.services.text_processor import clean_text
from app.services.simulation_runner import SimulationRunError, SimulationRunner
from app.utils.logger import get_logger
from app.utils.request_body import json_object_body
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

simulation_bp = Blueprint("simulation", __name__, url_prefix="/api/simulation")

# Statuses whose config is considered prepared once config_generated is set.
PREPARED_STATUSES = frozenset({
    SimulationStatus.READY,
    SimulationStatus.RUNNING,
    SimulationStatus.COMPLETED,
    SimulationStatus.STOPPED,
})

# Fields the client may edit on a prepared config (round + seed/event settings).
_EDITABLE_ROUND_KEYS = (
    "recommended_rounds", "complexity", "reasoning", "convergence_rounds", "convergence_epsilon", "extra_rounds",
)
_EDITABLE_EVENT_KEYS = ("initial_posts", "hot_topics", "narrative_direction")


@simulation_bp.post("/create")
def create_simulation():
    """Create a new simulation session bound to a project (and its graph).

    Body: {"project_id": "proj_...", "simulation_requirement": optional brief, else the project's}.
    The simulation always uses the project's own graph; a graph_id in the body is ignored, so a
    simulation can never read or write another project's graph.
    """
    data = json_object_body()
    project_id = str(data.get("project_id") or "").strip()
    if not project_id:
        return jsonify({"success": False, "error": "project_id is required"}), 400

    project = ProjectManager.get_project(project_id)
    if project is None:
        return jsonify({"success": False, "error": "Project not found"}), 404

    state = new_simulation(project_id, data.get("simulation_requirement"))
    logger.info("Created simulation %s for project %s", state.simulation_id, project_id)
    return jsonify({"success": True, "data": state.to_dict()}), 201


@simulation_bp.post("/<sim_id>/continue")
def continue_simulation_route(sim_id: str):
    """Start a new simulation that continues a finished one, with an optional new brief and added documents.

    Multipart form: simulation_requirement (optional) and files (optional). The new simulation keeps the
    personas and shares the project's graph, ingesting any added documents into it.
    """
    parent = SimulationManager.get_simulation(sim_id) if SimulationManager.is_valid_simulation_id(sim_id) else None
    if parent is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404

    uploads = [f for f in request.files.getlist("files") if f and f.filename]
    staging = tempfile.mkdtemp(prefix="agora_upload_")
    try:
        documents, skipped = [], []
        for index, upload in enumerate(uploads):
            if not allowed_file(upload.filename):
                skipped.append({"filename": upload.filename, "reason": "Unsupported file type."})
                continue
            path = os.path.join(staging, f"{index}{os.path.splitext(upload.filename)[1].lower()}")
            upload.save(path)
            try:
                text = clean_text(parse_document(path).text)
            except DocumentParserError as error:
                skipped.append({"filename": upload.filename, "reason": _skip_reason(error)})
                continue
            if not text:
                skipped.append({"filename": upload.filename, "reason": "No usable text after cleaning."})
                continue
            documents.append({"filename": upload.filename, "path": path, "size": os.path.getsize(path), "text": text})
        if uploads and not documents:
            return jsonify({"success": False, "error": "No supported documents could be processed.",
                            "data": {"skipped_files": skipped}}), 400
        try:
            child = continue_simulation(sim_id, request.form.get("simulation_requirement"), documents)
        except ContinuationError as error:
            return jsonify({"success": False, "error": str(error)}), 409
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    data = child.to_dict()
    data["skipped_files"] = skipped
    return jsonify({"success": True, "data": data}), 201


@simulation_bp.get("/list")
def list_simulations():
    """List persisted simulations, newest first."""
    for sim in SimulationManager.list_simulations():
        if sim.status == SimulationStatus.RUNNING:
            SimulationRunner.reconcile(sim.simulation_id)
    sims = SimulationManager.list_simulations()
    return jsonify({"success": True, "data": [s.to_dict() for s in sims]})


@simulation_bp.get("/<sim_id>")
def get_simulation(sim_id: str):
    """Return a simulation's state plus whether its config/profiles are ready."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404

    state = SimulationManager.get_simulation(sim_id)
    if state is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    if state.status == SimulationStatus.RUNNING:
        SimulationRunner.reconcile(sim_id)
        state = SimulationManager.get_simulation(sim_id)

    data = state.to_dict()
    data["has_config"] = SimulationManager.get_config(sim_id) is not None
    data["has_profiles"] = state.profiles_generated
    return jsonify({"success": True, "data": data})


def _prepare_task(sim_id: str, task_id: str) -> None:
    """Background prepare: generate profiles, then config, then mark ready."""
    try:
        task_manager.update(
            task_id, status=TaskStatus.PROCESSING,
            message="Generating personas...", progress=5,
        )
        state = SimulationManager.get_simulation(sim_id)
        if state is not None and state.files and not state.documents_ingested:
            ingest_added_documents(
                sim_id,
                GraphBuilderService(),
                progress_callback=lambda msg, pct: task_manager.update(task_id, message=msg, progress=5 + int(pct * 0.2)),
            )
        # A continued simulation keeps the personas of the simulation it continues.
        if not (state is not None and state.parent_simulation_id and SimulationManager.get_profiles(sim_id)):
            generate_and_save_profiles(
                sim_id,
                progress_callback=lambda msg, pct: task_manager.update(
                    task_id, message=msg, progress=25 + int(pct * 0.25)
                ),
            )
        else:
            with SimulationManager.sim_lock(sim_id):
                current = SimulationManager.get_simulation(sim_id)
                current.profiles_generated = True
                SimulationManager.save_simulation(current)
        task_manager.update(task_id, message="Generating simulation config...", progress=55)
        generate_and_save_config(
            sim_id,
            progress_callback=lambda msg, pct: task_manager.update(
                task_id, message=msg, progress=55 + int(pct * 0.45)
            ),
        )
        task_manager.complete(
            task_id, result={"simulation_id": sim_id}, message="Preparation complete."
        )
    except Exception as exc:  # noqa: BLE001 - surface any failure to the task + state
        logger.exception("Prepare task failed for %s", sim_id)
        task_manager.fail(task_id, error=str(exc), message=f"Preparation failed: {exc}")
        with SimulationManager.sim_lock(sim_id):
            state = SimulationManager.get_simulation(sim_id)
            if state and state.status != SimulationStatus.FAILED:
                state.status = SimulationStatus.FAILED
                state.generation_stage = "failed"
                state.error = str(exc)
                SimulationManager.save_simulation(state)


@simulation_bp.post("/prepare")
def prepare_simulation():
    """Kick off async personalization of the 3 personas + config generation.

    Body: {"simulation_id": "sim_..."}. Idempotent: returns the in-flight task if
    one is active, or 'already_prepared' if the config is ready. Poll progress via
    POST /api/simulation/prepare/status.
    """
    data = json_object_body()
    sim_id = str(data.get("simulation_id") or "").strip()
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 400

    with SimulationManager.sim_lock(sim_id):
        state = SimulationManager.get_simulation(sim_id)
        if state is None:
            return jsonify({"success": False, "error": "Simulation not found"}), 404

        if state.status == SimulationStatus.READY and state.config_generated:
            return jsonify({"success": True, "data": {
                "simulation_id": sim_id,
                "task_id": state.prepare_task_id,
                "already_prepared": True,
                "status": state.status.value,
            }}), 200

        if state.status == SimulationStatus.PREPARING and task_manager.is_active(
            state.prepare_task_id
        ):
            return jsonify({"success": True, "data": {
                "simulation_id": sim_id,
                "task_id": state.prepare_task_id,
                "already_prepared": False,
                "reused": True,
                "status": state.status.value,
            }}), 202

        # Preparing again would overwrite the personas and config a meeting already used.
        if state.status in (SimulationStatus.RUNNING, SimulationStatus.COMPLETED, SimulationStatus.STOPPED) or (
            state.status == SimulationStatus.FAILED and state.generation_stage != "failed"
        ):
            return jsonify({"success": False, "error": "This simulation has already run and cannot be prepared again"}), 409

        task = task_manager.create("simulation_prepare")
        state.status = SimulationStatus.PREPARING
        state.generation_stage = "generating_profiles"
        state.prepare_task_id = task.task_id
        state.error = None
        SimulationManager.save_simulation(state)

    threading.Thread(target=_prepare_task, args=(sim_id, task.task_id), daemon=True).start()
    return jsonify({"success": True, "data": {
        "simulation_id": sim_id,
        "task_id": task.task_id,
        "already_prepared": False,
        "status": SimulationStatus.PREPARING.value,
    }}), 202


def _prepared_info(state: SimulationState) -> dict | None:
    """Prepare info if the simulation has a usable config, else None; heals a stale 'preparing' state. Caller must hold sim_lock."""
    config = SimulationManager.get_config(state.simulation_id) if state.config_generated else None
    if config is None:
        return None

    if state.status == SimulationStatus.PREPARING and not task_manager.is_active(state.prepare_task_id):
        state.status = SimulationStatus.READY
        state.generation_stage = "completed"
        SimulationManager.save_simulation(state)
        logger.info("Healed simulation %s: preparing -> ready", state.simulation_id)

    if state.status not in PREPARED_STATUSES:
        return None

    return {
        "simulation_id": state.simulation_id,
        "project_id": state.project_id,
        "status": state.status.value,
        "recommended_rounds": config.get("round_config", {}).get("recommended_rounds"),
        "initial_posts_count": len(config.get("event_config", {}).get("initial_posts", [])),
        "updated_at": config.get("updated_at"),
    }


@simulation_bp.post("/prepare/status")
def prepare_status():
    """Poll preparation progress by simulation_id and/or task_id.

    Statuses: "ready" (with prepare_info), the task's own status while it exists,
    "failed", "interrupted" (preparing but the task is gone, e.g. after a restart)
    or "not_started".
    """
    data = json_object_body()
    simulation_id = str(data.get("simulation_id") or "").strip()
    task_id = str(data.get("task_id") or "").strip()
    if not simulation_id and not task_id:
        return jsonify({"success": False, "error": "simulation_id or task_id is required"}), 400

    state = None
    if simulation_id and SimulationManager.is_valid_simulation_id(simulation_id):
        with SimulationManager.sim_lock(simulation_id):
            state = SimulationManager.get_simulation(simulation_id)
            prepare_info = _prepared_info(state) if state else None
        if prepare_info is not None:
            return jsonify({"success": True, "data": {
                "simulation_id": simulation_id,
                "status": "ready",
                "progress": 100,
                "already_prepared": True,
                "generation_stage": state.generation_stage,
                "prepare_info": prepare_info,
            }})

    target_task_id = task_id or (state.prepare_task_id if state else None)
    task = task_manager.get(target_task_id) if target_task_id else None
    if task is not None:
        return jsonify({"success": True, "data": {
            **task.to_dict(),
            "simulation_id": state.simulation_id if state else None,
            "generation_stage": state.generation_stage if state else None,
            "already_prepared": False,
        }})

    if state is None:
        return jsonify({"success": False, "error": "Task or simulation not found"}), 404

    base = {
        "simulation_id": state.simulation_id,
        "progress": 0,
        "already_prepared": False,
        "generation_stage": state.generation_stage,
    }
    if state.status == SimulationStatus.FAILED:
        status = {**base, "status": "failed", "error": state.error}
    elif state.status == SimulationStatus.PREPARING:
        status = {**base, "status": "interrupted", "recoverable": True}
    else:
        status = {**base, "status": "not_started"}
    return jsonify({"success": True, "data": status})


@simulation_bp.get("/<sim_id>/profiles")
def get_simulation_profiles(sim_id: str):
    """Return the generated agent profiles, or 404 if not generated yet."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    profiles = SimulationManager.get_profiles(sim_id)
    if profiles is None:
        return jsonify({"success": False, "error": "Profiles not generated yet"}), 404
    return jsonify({"success": True, "data": profiles})


@simulation_bp.get("/<sim_id>/profiles/realtime")
def get_simulation_profiles_realtime(sim_id: str):
    """Return profile-generation progress plus whatever profiles exist so far."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    state = SimulationManager.get_simulation(sim_id)
    if state is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404

    profiles = SimulationManager.get_profiles(sim_id) or []
    return jsonify({"success": True, "data": {
        "simulation_id": sim_id,
        "status": state.status.value,
        "generation_stage": state.generation_stage,
        "profiles_generated": state.profiles_generated,
        "is_generating": (
            state.status == SimulationStatus.PREPARING
            and task_manager.is_active(state.prepare_task_id)
        ),
        "error": state.error,
        "profiles": profiles,
        "count": len(profiles),
    }})


@simulation_bp.post("/<sim_id>/profiles/custom")
def add_custom_profile(sim_id: str):
    """Generate a persona for a user-defined role and append it to the roster.

    Body: {"role_category": "Customer", "BA", "Domain Expert" or a new category, "custom_role": str, "focus": str}.
    """
    if not SimulationManager.is_valid_simulation_id(sim_id) or SimulationManager.get_simulation(sim_id) is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    data = json_object_body()
    try:
        profile = generate_custom_profile(
            sim_id, data.get("role_category"), data.get("custom_role"), data.get("focus")
        )
    except RosterLockedError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except PersonaGenerationError as exc:
        return jsonify({"success": False, "error": str(exc)}), 502
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "data": profile}), 201


@simulation_bp.get("/<sim_id>/config")
def get_simulation_config(sim_id: str):
    """Return the generated simulation config."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404

    config = SimulationManager.get_config(sim_id)
    if config is None:
        return jsonify({"success": False, "error": "Simulation config not found"}), 404
    return jsonify({"success": True, "data": config})


@simulation_bp.get("/<sim_id>/config/realtime")
def get_simulation_config_realtime(sim_id: str):
    """Return state plus whatever config is on disk, for polling during generation.

    A missing or half-written config file yields config=None instead of an error.
    """
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404

    state = SimulationManager.get_simulation(sim_id)
    if state is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404

    config_path = SimulationManager._get_config_path(sim_id)
    file_exists = os.path.exists(config_path)
    file_modified_at = None
    if file_exists:
        try:
            mtime = os.path.getmtime(config_path)
            file_modified_at = datetime.fromtimestamp(mtime, timezone.utc).isoformat()
        except OSError:
            file_modified_at = None
    config = SimulationManager.get_config(sim_id)

    summary = None
    if isinstance(config, dict):
        event_config = config.get("event_config", {})
        summary = {
            "recommended_rounds": config.get("round_config", {}).get("recommended_rounds"),
            "initial_posts_count": len(event_config.get("initial_posts", [])),
            "hot_topics_count": len(event_config.get("hot_topics", [])),
            "generated_at": config.get("generated_at"),
        }

    return jsonify({"success": True, "data": {
        "simulation_id": sim_id,
        "file_exists": file_exists,
        "file_modified_at": file_modified_at,
        "is_generating": (
            state.status == SimulationStatus.PREPARING
            and task_manager.is_active(state.prepare_task_id)
        ),
        "status": state.status.value,
        "generation_stage": state.generation_stage,
        "profiles_generated": state.profiles_generated,
        "config_generated": state.config_generated,
        "error": state.error,
        "config": config,
        "round_limits": {
            "min": Config.SIMULATION_MIN_ROUNDS,
            "max": Config.SIMULATION_MAX_ROUNDS,
        },
        "summary": summary,
    }})


@simulation_bp.put("/<sim_id>/config")
def update_simulation_config(sim_id: str):
    """Save user edits to a prepared simulation config while holding the simulation's lock."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    with SimulationManager.sim_lock(sim_id):
        return _apply_config_edits(sim_id)


def _apply_config_edits(sim_id: str):
    """Save user edits to a prepared simulation config (seed script, rounds...).

    Only allowed while the simulation is READY. Merges the editable round/event
    fields into the existing config, rejects recommended_rounds outside the configured range,
    validates the structure, and persists it.
    """
    state = SimulationManager.get_simulation(sim_id)
    if state is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    if state.status != SimulationStatus.READY:
        return jsonify({
            "success": False,
            "error": "Config can only be edited while the simulation is ready.",
        }), 409

    existing = SimulationManager.get_config(sim_id)
    if existing is None:
        return jsonify({"success": False, "error": "Simulation config not found"}), 404

    body = json_object_body()
    merged = dict(existing)

    if isinstance(body.get("round_config"), dict):
        round_config = dict(existing.get("round_config") or {})
        round_config.update(
            {k: v for k, v in body["round_config"].items() if k in _EDITABLE_ROUND_KEYS}
        )
        merged["round_config"] = round_config

    if isinstance(body.get("event_config"), dict):
        event_config = dict(existing.get("event_config") or {})
        for key in _EDITABLE_EVENT_KEYS:
            if key in body["event_config"]:
                event_config[key] = body["event_config"][key]
        merged["event_config"] = event_config

    type_error = config_type_error(merged)
    if type_error:
        return jsonify({"success": False, "error": type_error}), 400
    recommended_rounds = merged["round_config"]["recommended_rounds"]
    lo, hi = Config.SIMULATION_MIN_ROUNDS, Config.SIMULATION_MAX_ROUNDS
    if not (lo <= recommended_rounds <= hi):
        return jsonify({
            "success": False,
            "error": f"recommended_rounds must be between {lo} and {hi}",
        }), 400

    # Validate the full structure by rebuilding the typed model.
    try:
        params = SimulationParameters.from_dict(merged)
    except (KeyError, TypeError, ValueError) as exc:
        return jsonify({"success": False, "error": f"Invalid config: {exc}"}), 400

    params.updated_at = utc_now_iso()
    config_dict = params.to_dict()
    SimulationManager.save_config(sim_id, config_dict)
    logger.info("Updated config for simulation %s", sim_id)
    return jsonify({"success": True, "data": config_dict})


@simulation_bp.post("/start")
def start_simulation():
    """Start the meeting in its own process; recommended_rounds overrides the estimate, enable_graph_memory_update defaults to on, force stops a previous run first."""
    data = json_object_body()
    sim_id = str(data.get("simulation_id") or "").strip()
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "A valid simulation_id is required"}), 400
    graph_memory = data.get("enable_graph_memory_update")
    if graph_memory is not None and not isinstance(graph_memory, bool):
        return jsonify({"success": False, "error": "enable_graph_memory_update must be a JSON boolean"}), 400
    force = data.get("force", False)
    if not isinstance(force, bool):
        return jsonify({"success": False, "error": "force must be a JSON boolean"}), 400
    try:
        run = SimulationRunner.start(sim_id, data.get("recommended_rounds"), enable_graph_memory_update=graph_memory, force=force)
    except SimulationRunError as exc:
        message = str(exc)
        status = 404 if message == "Simulation not found" else 409 if "already running" in message or "still stopping" in message else 400
        return jsonify({"success": False, "error": str(exc)}), status
    return jsonify({"success": True, "data": run.to_dict()}), 202


@simulation_bp.post("/stop")
def stop_simulation():
    """Ask a running meeting to stop after the current turn; it is killed if the grace period passes."""
    data = json_object_body()
    sim_id = str(data.get("simulation_id") or "").strip()
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    if SimulationManager.get_simulation(sim_id) is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    if not SimulationRunner.stop(sim_id):
        return jsonify({"success": False, "error": "Simulation is not running"}), 409
    return jsonify({"success": True, "data": {"simulation_id": sim_id, "stopping": True}}), 202


@simulation_bp.post("/env-status")
def get_env_status():
    """Whether the OASIS environment of the simulation in the JSON body is still open for commands."""
    data = json_object_body()
    sim_id = str(data.get("simulation_id") or "").strip()
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    if SimulationManager.get_simulation(sim_id) is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    status = SimulationRunner.env_status(sim_id)
    message = "Environment is open for commands" if status["env_alive"] else "Environment is not running"
    return jsonify({"success": True, "data": {"simulation_id": sim_id, **status, "message": message}})


@simulation_bp.post("/close-env")
def close_simulation_env():
    """Close the OASIS environment a finished meeting kept open so its process exits; unlike stop it never ends a running meeting."""
    data = json_object_body()
    sim_id = str(data.get("simulation_id") or "").strip()
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    if SimulationManager.get_simulation(sim_id) is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    timeout = data.get("timeout", 30)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 300:
        return jsonify({"success": False, "error": "timeout must be a number of seconds between 1 and 300"}), 400
    result = SimulationRunner.close_env(sim_id, timeout=float(timeout))
    return jsonify({"success": True, "data": {"simulation_id": sim_id, **result}})


@simulation_bp.get("/<sim_id>/run-status")
def get_run_status(sim_id: str):
    """Latest run progress — status, current round, speaker and counts — for monitoring a run."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    status = SimulationRunner.get_run_status(sim_id)
    if status is None:
        return jsonify({"success": False, "error": "No run found for this simulation"}), 404
    reqs = status.get("requirements", 0)
    confirmed = status.get("confirmed", 0)
    status["consensus_index"] = round(confirmed / max(1, reqs), 2) if reqs > 0 else 0.0
    if status.get("status") == "completed":
        saved = RunStore(SimulationManager.sim_dir(sim_id)).load_requirements() or {}
        count = (saved.get("stats") or {}).get("open_item_count")
        if type(count) is int:
            status["open_item_count"] = count
    return jsonify({"success": True, "data": status})


@simulation_bp.get("/<sim_id>/run-status/detail")
def get_run_status_detail(sim_id: str):
    """Meeting utterances after the after_rowid cursor, oldest first, each with its round, time and closing flag."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    after_rowid = request.args.get("after_rowid", default=0, type=int)
    limit = min(max(request.args.get("limit", default=200, type=int), 1), 1000)
    store = RunStore(SimulationManager.sim_dir(sim_id))
    utterances = fetch_utterances(store.db_path, after_rowid, limit=limit)
    details = store.utterance_details()
    return jsonify({"success": True, "data": {
        "simulation_id": sim_id,
        "utterances": [{**u.to_dict(), **details.get(u.rowid, {})} for u in utterances],
        "next_rowid": utterances[-1].rowid if utterances else after_rowid,
    }})


@simulation_bp.get("/<sim_id>/requirements")
def get_simulation_requirements(sim_id: str):
    """Return the normalized canonical requirement set, or 404 if not normalized yet."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    if SimulationManager.get_simulation(sim_id) is None:
        return jsonify({"success": False, "error": "Simulation not found"}), 404
    store = RunStore(SimulationManager.sim_dir(sim_id))
    requirements = store.load_requirements()
    if requirements is None:
        return jsonify({"success": False, "error": "Requirements not normalized yet"}), 404
    canonical_fields = {"id", "thread_id", "status", "kind", "statement"}
    if all(isinstance(item, dict) and canonical_fields <= item.keys() for item in requirements.get("items") or []):
        requirements = requirements_with_decisions(requirements, store.db_path).to_dict()
    return jsonify({"success": True, "data": requirements})


@simulation_bp.get("/<sim_id>/actions")
def get_simulation_actions(sim_id: str):
    """Query OASIS trace action history with optional filters for role and action."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    store = RunStore(SimulationManager.sim_dir(sim_id))
    if not os.path.exists(store.db_path):
        return jsonify({"success": True, "data": {"simulation_id": sim_id, "actions": [], "total": 0}})

    role_filter = request.args.get("role", type=str)
    action_filter = request.args.get("action", type=str)
    limit = min(max(request.args.get("limit", default=200, type=int), 1), 1000)
    offset = max(request.args.get("offset", default=0, type=int), 0)

    joins = "FROM trace t LEFT JOIN user u ON u.user_id = t.user_id WHERE 1=1"
    params = []
    if role_filter:
        joins += " AND (u.user_name = ? OR u.name = ?)"
        params.extend([role_filter, role_filter])
    if action_filter:
        joins += " AND t.action = ?"
        params.append(action_filter)

    actions = []
    with closing(sqlite3.connect(f"file:{store.db_path}?mode=ro", uri=True)) as conn:
        total = conn.execute(f"SELECT COUNT(*) {joins}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT t.rowid, t.user_id, u.name, u.user_name, t.action, t.info, t.created_at {joins} "
            "ORDER BY t.rowid ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        for row in rows:
            rowid, user_id, name, user_name, action, info_text, created_at = row
            try:
                info = json.loads(info_text or "{}")
            except Exception:
                info = {}
            actions.append({
                "rowid": rowid,
                "agent_id": user_id,
                "speaker": name,
                "role": user_name,
                "action": action,
                "info": info,
                "created_at": created_at,
            })

    return jsonify({
        "success": True,
        "data": {
            "simulation_id": sim_id,
            "actions": actions,
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    })


@simulation_bp.get("/<sim_id>/posts")
def get_simulation_posts(sim_id: str):
    """Direct query of post table from meeting SQLite database."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    store = RunStore(SimulationManager.sim_dir(sim_id))
    if not os.path.exists(store.db_path):
        return jsonify({"success": True, "data": {"simulation_id": sim_id, "posts": [], "total": 0}})

    limit = min(max(request.args.get("limit", default=200, type=int), 1), 1000)
    offset = max(request.args.get("offset", default=0, type=int), 0)

    posts = []
    with closing(sqlite3.connect(f"file:{store.db_path}?mode=ro", uri=True)) as conn:
        total = conn.execute("SELECT COUNT(*) FROM post").fetchone()[0]
        rows = conn.execute(
            "SELECT post_id, user_id, content, created_at, num_likes, num_dislikes, num_shares "
            "FROM post ORDER BY post_id ASC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        for r in rows:
            posts.append({
                "post_id": r[0],
                "user_id": r[1],
                "content": r[2],
                "created_at": r[3],
                "num_likes": r[4],
                "num_dislikes": r[5],
                "num_shares": r[6],
            })

    return jsonify({
        "success": True,
        "data": {
            "simulation_id": sim_id,
            "posts": posts,
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    })


@simulation_bp.get("/<sim_id>/comments")
def get_simulation_comments(sim_id: str):
    """Direct query of comment table from meeting SQLite database."""
    if not SimulationManager.is_valid_simulation_id(sim_id):
        return jsonify({"success": False, "error": "Invalid simulation ID"}), 404
    store = RunStore(SimulationManager.sim_dir(sim_id))
    if not os.path.exists(store.db_path):
        return jsonify({"success": True, "data": {"simulation_id": sim_id, "comments": [], "total": 0}})

    limit = min(max(request.args.get("limit", default=200, type=int), 1), 1000)
    offset = max(request.args.get("offset", default=0, type=int), 0)
    post_id = request.args.get("post_id", type=int)

    where = "WHERE post_id = ?" if post_id is not None else ""
    params = [post_id] if post_id is not None else []

    comments = []
    with closing(sqlite3.connect(f"file:{store.db_path}?mode=ro", uri=True)) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM comment {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT comment_id, post_id, user_id, content, created_at FROM comment {where} "
            "ORDER BY comment_id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        for r in rows:
            comments.append({
                "comment_id": r[0],
                "post_id": r[1],
                "user_id": r[2],
                "content": r[3],
                "created_at": r[4],
            })

    return jsonify({
        "success": True,
        "data": {
            "simulation_id": sim_id,
            "comments": comments,
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    })
