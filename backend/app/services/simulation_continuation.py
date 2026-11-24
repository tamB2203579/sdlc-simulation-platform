"""New simulations on a finished project: sharing the project's knowledge graph, or continuing an earlier run."""

from __future__ import annotations

from dataclasses import replace
import os
import shutil
from typing import Any, Callable, Dict, List, Optional

from app.models.project_model import Project, ProjectManager
from app.models.simulation_model import SimulationManager, SimulationState, SimulationStatus
from app.utils.logger import get_logger

logger = get_logger(__name__)

CONTINUABLE_STATUSES = (SimulationStatus.COMPLETED, SimulationStatus.STOPPED)


class ContinuationError(Exception):
    """The simulation cannot be continued yet: it has not run to an end."""


def _brief(value: Optional[str]) -> Optional[str]:
    return " ".join(str(value or "").split()) or None


def simulation_brief(state: Optional[SimulationState], project: Optional[Project] = None) -> str:
    """The brief a simulation explores: its own, else its project's."""
    def text(value: Any) -> str:
        return value.strip() if isinstance(value, str) else ""

    own = text(getattr(state, "simulation_requirement", None))
    if project is None and state is not None:
        project = ProjectManager.get_project(state.project_id)
    return own or text(getattr(project, "simulation_requirement", None))


def with_brief(project: Project, state: Optional[SimulationState]) -> Project:
    """A copy of the project carrying the simulation's brief, for code that reads the brief off the project."""
    return replace(project, simulation_requirement=simulation_brief(state, project))


def lineage(state: Optional[SimulationState]) -> List[SimulationState]:
    """The simulation and the earlier simulations it continues, nearest first."""
    chain: List[SimulationState] = []
    while state is not None and state.simulation_id not in {s.simulation_id for s in chain}:
        chain.append(state)
        state = SimulationManager.get_simulation(state.parent_simulation_id) if state.parent_simulation_id else None
    return chain


def simulation_documents(state: Optional[SimulationState]) -> str:
    """Project documents plus any documents added along the simulation's lineage."""
    project_text = (ProjectManager.get_extracted_text(state.project_id) if state is not None else "") or ""
    added = [SimulationManager.get_extracted_text(s.simulation_id) for s in reversed(lineage(state))]
    return "\n\n".join(text for text in [project_text, *added] if text)


def simulation_graph_id(state: Optional[SimulationState], project: Optional[Project] = None) -> Optional[str]:
    """The shared graph of a simulation and its project."""
    if state is None:
        return project.graph_id if project is not None else None
    if project is None and state.project_id:
        project = ProjectManager.get_project(state.project_id)
    return state.graph_id or (project.graph_id if project is not None else None)


def new_simulation(project_id: str, brief: Optional[str] = None) -> SimulationState:
    """A simulation bound to the project's graph, exploring its own brief when one is given."""
    project = ProjectManager.get_project(project_id)
    return SimulationManager.create_simulation(
        project_id=project_id,
        graph_id=project.graph_id if project is not None else None,
        simulation_requirement=_brief(brief),
    )


def continue_simulation(
    parent_id: str,
    brief: Optional[str] = None,
    documents: Optional[List[Dict[str, Any]]] = None,
) -> SimulationState:
    """A child simulation that keeps the parent's personas and shares the project's graph, plus added documents.

    Each document is {"filename", "path", "size", "text"}; their text is saved and appended to the
    project's graph when the prepare step runs.
    """
    parent = SimulationManager.get_simulation(parent_id)
    if parent is None:
        raise ValueError("Simulation not found")
    if parent.status not in CONTINUABLE_STATUSES:
        raise ContinuationError("Only a simulation whose meeting has ended can be continued")

    project = ProjectManager.get_project(parent.project_id)
    shared_graph = (project.graph_id if project is not None else None) or parent.graph_id
    child = SimulationManager.create_simulation(
        project_id=parent.project_id,
        graph_id=shared_graph,
        simulation_requirement=_brief(brief) or parent.simulation_requirement,
        parent_simulation_id=parent.simulation_id,
    )
    profiles = SimulationManager.get_profiles(parent.simulation_id) or []
    if profiles:
        SimulationManager.save_profiles(child.simulation_id, profiles)
        child.profiles_generated = True

    documents = documents or []
    if documents:
        folder = SimulationManager.documents_dir(child.simulation_id)
        os.makedirs(folder, exist_ok=True)
        for document in documents:
            shutil.move(document["path"], os.path.join(folder, os.path.basename(document["path"])))
            child.files.append({"filename": document["filename"], "size": document["size"]})
        SimulationManager.save_extracted_text(
            child.simulation_id,
            "\n\n".join(f"=== {d['filename']} ===\n{d['text']}" for d in documents),
        )
    SimulationManager.save_simulation(child)
    logger.info("Simulation %s continues %s with %d added document(s)", child.simulation_id, parent_id, len(documents))
    return child


def ingest_added_documents(
    simulation_id: str,
    builder: Any,
    progress_callback: Optional[Callable[[str, int], None]] = None,
) -> Optional[str]:
    """Ingest documents added to a simulation into the project's shared graph, once; returns that graph id."""
    state = SimulationManager.get_simulation(simulation_id)
    text = SimulationManager.get_extracted_text(simulation_id)
    if state is None:
        return None
    project = ProjectManager.get_project(state.project_id)
    if project is None:
        raise ValueError(f"Project not found: {state.project_id}")

    graph_id = state.graph_id or project.graph_id
    if state.documents_ingested or not text.strip():
        return graph_id

    if graph_id:
        result = builder.append_text(
            graph_id,
            text,
            chunk_size=project.chunk_size,
            chunk_overlap=project.chunk_overlap,
            progress_callback=progress_callback,
        )
    else:
        result = builder.build_graph(
            text,
            project.ontology or {},
            graph_name=project.name,
            chunk_size=project.chunk_size,
            chunk_overlap=project.chunk_overlap,
            progress_callback=progress_callback,
        )
        graph_id = result.graph_id
        ProjectManager.update_project(project.project_id, lambda p: setattr(p, "graph_id", graph_id))

    ProjectManager.save_graph(project.project_id, result.graph_data)
    ProjectManager.update_project(
        project.project_id,
        lambda p: (
            setattr(p, "graph_node_count", result.graph_data.get("node_count", 0)),
            setattr(p, "graph_edge_count", result.graph_data.get("edge_count", 0)),
        ),
    )

    with SimulationManager.sim_lock(simulation_id):
        current = SimulationManager.get_simulation(simulation_id)
        if current is not None:
            current.graph_id = graph_id
            current.documents_ingested = True
            SimulationManager.save_simulation(current)
    return graph_id
