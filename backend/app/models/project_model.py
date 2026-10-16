"""Project model and file-based persistence helpers."""

import json
import os
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from app.config import Config


class ProjectStatus(str, Enum):
    """Lifecycle status of a project."""

    CREATED = "created"
    ONTOLOGY_GENERATED = "ontology_generated"
    GRAPH_BUILDING = "graph_building"
    GRAPH_COMPLETED = "graph_completed"
    FAILED = "failed"


@dataclass
class Project:
    """Project entity created from uploaded documents and simulation brief."""

    project_id: str
    name: str
    status: ProjectStatus
    created_at: str
    updated_at: str

    files: List[Dict[str, Any]] = field(default_factory=list)
    total_text_length: int = 0

    ontology: Optional[Dict[str, Any]] = None
    analysis_summary: Optional[str] = None

    graph_id: Optional[str] = None
    graph_build_task_id: Optional[str] = None
    zep_batch_id: Optional[str] = None
    zep_batch_operation_id: Optional[str] = None
    graph_node_count: int = 0
    graph_edge_count: int = 0

    simulation_requirement: Optional[str] = None
    chunk_size: int = Config.DEFAULT_CHUNK_SIZE
    chunk_overlap: int = Config.DEFAULT_CHUNK_OVERLAP

    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "project_id": self.project_id,
            "name": self.name,
            "status": self.status.value if isinstance(self.status, ProjectStatus) else self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "files": self.files,
            "total_text_length": self.total_text_length,
            "ontology": self.ontology,
            "analysis_summary": self.analysis_summary,
            "graph_id": self.graph_id,
            "graph_build_task_id": self.graph_build_task_id,
            "zep_batch_id": self.zep_batch_id,
            "zep_batch_operation_id": self.zep_batch_operation_id,
            "graph_node_count": self.graph_node_count,
            "graph_edge_count": self.graph_edge_count,
            "simulation_requirement": self.simulation_requirement,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Project":
        """Deserialize Project from dictionary."""
        status = data.get("status", "created")
        if isinstance(status, str):
            status = ProjectStatus(status)

        return cls(
            project_id=data["project_id"],
            name=data.get("name", "Unnamed Project"),
            status=status,
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
            files=data.get("files", []),
            total_text_length=data.get("total_text_length", 0),
            ontology=data.get("ontology"),
            analysis_summary=data.get("analysis_summary"),
            graph_id=data.get("graph_id"),
            graph_build_task_id=data.get("graph_build_task_id"),
            zep_batch_id=data.get("zep_batch_id"),
            zep_batch_operation_id=data.get("zep_batch_operation_id"),
            graph_node_count=data.get("graph_node_count", 0),
            graph_edge_count=data.get("graph_edge_count", 0),
            simulation_requirement=data.get("simulation_requirement"),
            chunk_size=data.get("chunk_size", Config.DEFAULT_CHUNK_SIZE),
            chunk_overlap=data.get("chunk_overlap", Config.DEFAULT_CHUNK_OVERLAP),
            error=data.get("error"),
        )


class ProjectManager:
    """Manages project persistence on the local filesystem."""

    PROJECTS_DIR = os.path.join(Config.UPLOAD_FOLDER, "projects")

    @classmethod
    def _projects_dir(cls) -> str:
        """Resolve projects root dynamically from Config.UPLOAD_FOLDER."""
        return os.path.join(Config.UPLOAD_FOLDER, "projects")

    @classmethod
    def _ensure_projects_dir(cls):
        """Ensure projects root directory exists."""
        os.makedirs(cls._projects_dir(), exist_ok=True)

    @classmethod
    def _get_project_dir(cls, project_id: str) -> str:
        """Return a project's directory path."""
        return os.path.join(cls._projects_dir(), project_id)

    @classmethod
    def _get_project_meta_path(cls, project_id: str) -> str:
        """Return project metadata file path (project.json)."""
        return os.path.join(cls._get_project_dir(project_id), "project.json")

    @classmethod
    def _get_project_files_dir(cls, project_id: str) -> str:
        """Return uploaded files directory path (files/)."""
        return os.path.join(cls._get_project_dir(project_id), "files")

    @classmethod
    def _get_project_text_path(cls, project_id: str) -> str:
        """Return extracted text file path (extracted_text.txt)."""
        return os.path.join(cls._get_project_dir(project_id), "extracted_text.txt")

    @classmethod
    def _get_project_graph_path(cls, project_id: str) -> str:
        """Return extracted graph file path (graph.json)."""
        return os.path.join(cls._get_project_dir(project_id), "graph.json")

    @classmethod
    def create_project(cls, name: str = "Unnamed Project") -> Project:
        """Create and persist a new project directory structure."""
        cls._ensure_projects_dir()

        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        now = datetime.now().isoformat()

        project = Project(
            project_id=project_id,
            name=name,
            status=ProjectStatus.CREATED,
            created_at=now,
            updated_at=now,
        )

        os.makedirs(cls._get_project_dir(project_id), exist_ok=True)
        os.makedirs(cls._get_project_files_dir(project_id), exist_ok=True)

        cls.save_project(project)
        return project

    @classmethod
    def save_project(cls, project: Project) -> None:
        """Persist project metadata to project.json."""
        project.updated_at = datetime.now().isoformat()
        meta_path = cls._get_project_meta_path(project.project_id)

        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(project.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def get_project(cls, project_id: str) -> Optional[Project]:
        """Load project by ID, or return None if not found."""
        meta_path = cls._get_project_meta_path(project_id)

        if not os.path.exists(meta_path):
            return None

        with open(meta_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        return Project.from_dict(data)

    @classmethod
    def list_projects(cls, limit: Optional[int] = 50) -> List[Project]:
        """List persisted projects sorted by creation time descending."""
        cls._ensure_projects_dir()

        projects: List[Project] = []
        for project_id in os.listdir(cls._projects_dir()):
            project = cls.get_project(project_id)
            if project:
                projects.append(project)

        projects.sort(key=lambda p: p.created_at, reverse=True)
        return projects if limit is None else projects[:limit]

    @classmethod
    def delete_project(cls, project_id: str) -> bool:
        """Delete project directory and contents. Return True if removed."""
        project_dir = cls._get_project_dir(project_id)

        if not os.path.exists(project_dir):
            return False

        shutil.rmtree(project_dir)
        return True

    @classmethod
    def save_file_to_project(
        cls, project_id: str, file_storage, original_filename: str
    ) -> Dict[str, Any]:
        """Save an uploaded file to project's files directory."""
        files_dir = cls._get_project_files_dir(project_id)
        os.makedirs(files_dir, exist_ok=True)

        ext = os.path.splitext(original_filename)[1].lower()
        safe_filename = f"{uuid.uuid4().hex[:8]}{ext}"
        file_path = os.path.join(files_dir, safe_filename)

        file_storage.save(file_path)
        file_size = os.path.getsize(file_path)

        return {
            "original_filename": original_filename,
            "saved_filename": safe_filename,
            "path": file_path,
            "size": file_size,
        }

    @classmethod
    def save_extracted_text(cls, project_id: str, text: str) -> None:
        """Persist extracted text for a project."""
        text_path = cls._get_project_text_path(project_id)
        with open(text_path, "w", encoding="utf-8") as f:
            f.write(text)

    @classmethod
    def get_extracted_text(cls, project_id: str) -> Optional[str]:
        """Return extracted text for a project, or None."""
        text_path = cls._get_project_text_path(project_id)

        if not os.path.exists(text_path):
            return None

        with open(text_path, "r", encoding="utf-8") as f:
            return f.read()

    @classmethod
    def save_graph(cls, project_id: str, graph: Dict[str, Any]) -> None:
        """Persist extracted graph data to graph.json."""
        graph_path = cls._get_project_graph_path(project_id)
        with open(graph_path, "w", encoding="utf-8") as f:
            json.dump(graph, f, ensure_ascii=False, indent=2)

    @classmethod
    def get_graph(cls, project_id: str) -> Optional[Dict[str, Any]]:
        """Return extracted graph data, or None."""
        graph_path = cls._get_project_graph_path(project_id)

        if not os.path.exists(graph_path):
            return None

        with open(graph_path, "r", encoding="utf-8") as f:
            return json.load(f)

    @classmethod
    def get_project_files(cls, project_id: str) -> List[str]:
        """Return all file paths under a project's files directory."""
        files_dir = cls._get_project_files_dir(project_id)

        if not os.path.exists(files_dir):
            return []

        return [
            os.path.join(files_dir, f)
            for f in os.listdir(files_dir)
            if os.path.isfile(os.path.join(files_dir, f))
        ]
