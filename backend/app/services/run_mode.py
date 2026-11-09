"""Pipeline run mode: how far the SDLC pipeline advances on its own before waiting for the user.

A project chooses a mode:

* ``auto``   — runs Step 1 → Step 4 without stopping, then waits at Step 5 (sign-off is always manual).
* ``step``   — stops after every step for the user to review and continue (the default).
* ``hybrid`` — stops only at the two decision gates: ontology/graph approval and the final SRS.

``requires_approval(mode, step)`` is the pure decision the frontend uses to auto-advance or show a
"Continue" button. Each manual continue is appended to the project's ``run_mode_log`` with an optional
note of what the user changed before continuing, so the run is auditable. The mode can be changed at any
time.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.models.project_model import ProjectManager
from app.utils.timestamps import utc_now_iso

RUN_MODES = ("auto", "step", "hybrid")
DEFAULT_RUN_MODE = "step"

# The pipeline steps that can gate, in order.
PIPELINE_STEPS = ("graph", "setup", "meeting", "report", "review")

# Steps that pause for user approval, per mode. Step 5 (review/sign-off) is always manual.
_APPROVAL_GATES: Dict[str, set] = {
    "auto": {"review"},
    "step": set(PIPELINE_STEPS),
    "hybrid": {"graph", "review"},
}


class RunModeError(Exception):
    """A run-mode action that cannot proceed (unknown project, mode or step)."""


def normalize_mode(mode: Optional[str]) -> str:
    """Validate and canonicalize a run mode, raising RunModeError on an unknown value."""
    value = (mode or "").strip().lower()
    if value not in RUN_MODES:
        raise RunModeError(f"run_mode must be one of {list(RUN_MODES)}")
    return value


def requires_approval(mode: str, step: str) -> bool:
    """True when ``step`` pauses for user approval under ``mode``."""
    return step in _APPROVAL_GATES.get(mode, _APPROVAL_GATES[DEFAULT_RUN_MODE])


def _state(project: Any) -> Dict[str, Any]:
    mode = project.run_mode or DEFAULT_RUN_MODE
    return {
        "project_id": project.project_id,
        "run_mode": mode,
        "steps": [{"step": step, "requires_approval": requires_approval(mode, step)} for step in PIPELINE_STEPS],
        "log": list(project.run_mode_log or []),
    }


def _load(project_id: str) -> Any:
    project = ProjectManager.get_project(project_id)
    if project is None:
        raise RunModeError("Project not found")
    return project


def get_run_state(project_id: str) -> Dict[str, Any]:
    """The project's run mode and per-step approval requirement, plus the continue log."""
    return _state(_load(project_id))


def set_run_mode(project_id: str, mode: Optional[str]) -> Dict[str, Any]:
    """Change the project's run mode (allowed at any time)."""
    _load(project_id)
    run_mode = normalize_mode(mode)
    project = ProjectManager.update_project(project_id, lambda p: setattr(p, "run_mode", run_mode))
    if project is None:
        raise RunModeError("Project not found")
    return _state(project)


def record_continue(project_id: str, step: str, note: Optional[str] = None) -> Dict[str, Any]:
    """Audit a manual continue past one step, with an optional note of what was changed first."""
    if step not in PIPELINE_STEPS:
        raise RunModeError(f"step must be one of {list(PIPELINE_STEPS)}")
    entry = {"step": step, "action": "continue", "note": (note or "").strip() or None, "at": utc_now_iso()}
    project = ProjectManager.update_project(
        project_id, lambda p: setattr(p, "run_mode_log", list(p.run_mode_log or []) + [entry])
    )
    if project is None:
        raise RunModeError("Project not found")
    return _state(project)
