"""Delete a project together with its simulations, reports and Zep graphs.

A Zep graph that another project or simulation still uses, or that Zep fails to delete, is kept and
reported to the caller; a Zep failure never undoes the local deletion.
"""

from __future__ import annotations

import os
import shutil
from typing import Any, Dict, List, Optional, Set

from zep_cloud import NotFoundError

from app.config import Config
from app.models.project_model import Project, ProjectManager, ProjectStatus
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager, SimulationState, SimulationStatus
from app.models.task_model import task_manager
from app.services.graph_builder import GraphBuilderService
from app.services.simulation_runner import SimulationRunner
from app.utils.logger import get_logger
from app.utils.zep_client import graph_lifecycle_lock

logger = get_logger(__name__)

ENV_CLOSE_TIMEOUT_SECONDS = 10.0


class ProjectBusyError(RuntimeError):
    """The project cannot be deleted while work on it is still running."""


def _project_simulations(project_id: str) -> List[SimulationState]:
    """Simulations of a project with their run status brought up to date."""
    found = [sim for sim in SimulationManager.list_simulations(limit=None) if sim.project_id == project_id]
    for sim in found:
        SimulationRunner.reconcile(sim.simulation_id)
    return [state for sim in found if (state := SimulationManager.get_simulation(sim.simulation_id)) is not None]


def _ensure_idle(project: Optional[Project], simulations: List[SimulationState]) -> None:
    """Raise ProjectBusyError while a graph build, preparation, meeting or report compilation is active."""
    if project is not None and project.status == ProjectStatus.GRAPH_BUILDING and task_manager.is_active(project.graph_build_task_id):
        raise ProjectBusyError("The knowledge graph of this project is still being built")

    for sim in simulations:
        if sim.status == SimulationStatus.RUNNING:
            raise ProjectBusyError(f"Simulation {sim.simulation_id} is still running")
        if sim.status == SimulationStatus.PREPARING and task_manager.is_active(sim.prepare_task_id):
            raise ProjectBusyError(f"Simulation {sim.simulation_id} is still being prepared")
        for report in ReportManager.list_by_simulation(sim.simulation_id):
            if report.status == ReportStatus.GENERATING and task_manager.is_active(report.generate_task_id):
                raise ProjectBusyError(f"Report {report.report_id} is still being compiled")


def _close_open_environment(sim_id: str) -> None:
    """Close the process a finished meeting kept open, since it holds the meeting database."""
    if not SimulationRunner.env_status(sim_id)["env_alive"]:
        return
    if not SimulationRunner.close_env(sim_id, timeout=ENV_CLOSE_TIMEOUT_SECONDS)["closed"]:
        raise ProjectBusyError(f"The meeting environment of simulation {sim_id} could not be closed")


def _graphs_in_use_elsewhere(project_id: str) -> Set[str]:
    """Graph IDs that another project or its simulations still reference."""
    used = {p.graph_id for p in ProjectManager.list_projects(limit=None) if p.project_id != project_id and p.graph_id}
    used |= {s.graph_id for s in SimulationManager.list_simulations(limit=None) if s.project_id != project_id and s.graph_id}
    return used


def _delete_zep_graph(graph_id: str) -> bool:
    """Delete one Zep graph; False when Zep is not configured or the call fails."""
    if not Config.ZEP_API_KEY:
        return False
    with graph_lifecycle_lock(graph_id):
        try:
            GraphBuilderService(api_key=Config.ZEP_API_KEY).delete_graph(graph_id)
        except NotFoundError:
            pass  # already gone
        except Exception as error:  # noqa: BLE001 - local data is already deleted; report the graph as kept
            logger.warning("Could not delete Zep graph %s: %s", graph_id, error)
            return False
    return True


def delete_project_data(project_id: str) -> Optional[Dict[str, Any]]:
    """Delete a project's reports, simulations and files; None when there is no such project, the project itself goes last so a failure can be retried."""
    if not ProjectManager.is_valid_project_id(project_id) or not os.path.isdir(ProjectManager._get_project_dir(project_id)):
        return None

    project = ProjectManager.get_project(project_id)
    simulations = _project_simulations(project_id)
    _ensure_idle(project, simulations)
    for sim in simulations:
        _close_open_environment(sim.simulation_id)

    graph_ids = {sim.graph_id for sim in simulations if sim.graph_id}
    if project is not None and project.graph_id:
        graph_ids.add(project.graph_id)

    reports_removed = 0
    for sim in simulations:
        for report in ReportManager.list_by_simulation(sim.simulation_id):
            reports_removed += int(ReportManager.delete_report(report.report_id))
        reports_dir = ReportManager.sim_reports_dir(sim.simulation_id)
        if os.path.isdir(reports_dir):
            shutil.rmtree(reports_dir)
        SimulationManager.delete_simulation(sim.simulation_id)
        sim_dir = SimulationManager.sim_dir(sim.simulation_id)
        if os.path.exists(sim_dir):
            raise OSError(f"Could not remove every file of simulation {sim.simulation_id}")

    ProjectManager.delete_project(project_id)
    shared = _graphs_in_use_elsewhere(project_id)
    deleted = {gid for gid in graph_ids - shared if _delete_zep_graph(gid)}
    return {
        "project_id": project_id,
        "simulations_removed": len(simulations),
        "reports_removed": reports_removed,
        "zep_graphs_deleted": sorted(deleted),
        "zep_graphs_kept": sorted(graph_ids - deleted),
    }
