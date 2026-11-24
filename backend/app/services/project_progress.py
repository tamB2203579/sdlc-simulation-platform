"""Where a project's workflow stopped, so the home page can resume it there."""

from __future__ import annotations

from typing import Any, Dict, Iterable

from app.models.project_model import Project, ProjectStatus
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationState, SimulationStatus
from app.services.report.review import review_status

_SETUP_STATUSES = frozenset({SimulationStatus.CREATED, SimulationStatus.PREPARING, SimulationStatus.READY})


def resume_point(project: Project, simulations: Iterable[SimulationState]) -> Dict[str, Any]:
    """Workflow step (1-5) and page where the project's most recently updated simulation stopped."""
    point: Dict[str, Any] = {
        "step": 1,
        "path": f"/project/{project.project_id}",
        "simulation_id": None,
        "report_id": None,
        "done": False,
        "failed": project.status == ProjectStatus.FAILED,
        # The latest simulation's meeting has ended, so a new simulation can continue it.
        "continuable": False,
    }
    sims = [s for s in simulations if s.project_id == project.project_id]
    if not sims or project.status != ProjectStatus.GRAPH_COMPLETED:
        return point

    sim = max(sims, key=lambda s: s.updated_at or s.created_at)
    base = f"/simulation/{sim.simulation_id}"
    point.update(
        simulation_id=sim.simulation_id,
        failed=sim.status == SimulationStatus.FAILED,
        continuable=sim.status in (SimulationStatus.COMPLETED, SimulationStatus.STOPPED),
    )
    # A failure before the config exists happened while preparing, after it while running.
    if sim.status in _SETUP_STATUSES or (sim.status == SimulationStatus.FAILED and not sim.config_generated):
        return {**point, "step": 2, "path": base}

    report = ReportManager.by_simulation(sim.simulation_id) if sim.status == SimulationStatus.COMPLETED else None
    if report is None:
        return {**point, "step": 3, "path": f"{base}/start"}

    point.update(report_id=report.report_id, failed=report.status == ReportStatus.FAILED)
    status = review_status(report.report_id)
    if status == "draft":
        return {**point, "step": 4, "path": f"{base}/report"}
    return {**point, "step": 5, "path": f"{base}/review", "done": status == "approved"}
