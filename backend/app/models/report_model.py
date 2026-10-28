"""SRS report model and file-based persistence (one report per directory under uploads/reports).

A report is the compiled SRS for a finished simulation: its lightweight lifecycle lives in
``state.json`` and its (growing) document — markdown, section tree, requirements and the RTM —
lives in ``report.json`` so the Step 4 UI can stream it in while generation is still running.
S3-03 (ReportAgent) and S3-04 (versioning/verification) build on this store.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import os
import re
import shutil
import threading
from typing import Any, Dict, List, Optional
import uuid

from app.config import Config
from app.utils.json_store import read_json, write_json_atomic
from app.utils.locks import KeyedLocks
from app.utils.timestamps import utc_now_iso


class ReportStatus(str, Enum):
    """Lifecycle status of a report compilation."""

    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"


# SRS standards the template adapter can render into (UI picks one).
VALID_STANDARDS = ("nasa", "ieee", "agile")
DEFAULT_STANDARD = "nasa"

REPORT_ID_REGEX = re.compile(r"^report_[0-9a-f]{12}$")


@dataclass
class ReportState:
    """Lightweight report lifecycle, persisted in state.json."""

    report_id: str
    simulation_id: str
    project_id: str
    graph_id: Optional[str] = None
    standard: str = DEFAULT_STANDARD
    status: ReportStatus = ReportStatus.GENERATING
    current_stage: Optional[str] = None
    progress: int = 0
    version: int = 1
    generate_task_id: Optional[str] = None
    error: Optional[str] = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "report_id": self.report_id,
            "simulation_id": self.simulation_id,
            "project_id": self.project_id,
            "graph_id": self.graph_id,
            "standard": self.standard,
            "status": self.status.value if isinstance(self.status, ReportStatus) else self.status,
            "current_stage": self.current_stage,
            "progress": self.progress,
            "version": self.version,
            "generate_task_id": self.generate_task_id,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReportState":
        """Rebuild from state.json; an unknown status is treated as failed."""
        status_val = data.get("status", ReportStatus.GENERATING.value)
        if isinstance(status_val, str):
            try:
                status_val = ReportStatus(status_val)
            except ValueError:
                status_val = ReportStatus.FAILED
        return cls(
            report_id=data["report_id"],
            simulation_id=data.get("simulation_id", ""),
            project_id=data.get("project_id", ""),
            graph_id=data.get("graph_id"),
            standard=data.get("standard") or DEFAULT_STANDARD,
            status=status_val,
            current_stage=data.get("current_stage"),
            progress=int(data.get("progress") or 0),
            version=int(data.get("version") or 1),
            generate_task_id=data.get("generate_task_id"),
            error=data.get("error"),
            created_at=data.get("created_at") or utc_now_iso(),
            updated_at=data.get("updated_at") or utc_now_iso(),
        )


class ReportManager:
    """File-based report manager persisting state + document under uploads/reports."""

    REPORTS_DIR: Optional[str] = None
    _report_locks: KeyedLocks[threading.Lock] = KeyedLocks(threading.Lock)

    @classmethod
    def is_valid_report_id(cls, report_id: str) -> bool:
        """True if report_id matches the required format."""
        if not report_id or not isinstance(report_id, str):
            return False
        return bool(REPORT_ID_REGEX.match(report_id.strip()))

    @classmethod
    def report_lock(cls, report_id: str) -> threading.Lock:
        """Per-report lock for coordinating state + content writes."""
        return cls._report_locks.get(report_id)

    @classmethod
    def _reports_dir(cls) -> str:
        return cls.REPORTS_DIR or os.path.join(Config.UPLOAD_FOLDER, "reports")

    @classmethod
    def _ensure_reports_dir(cls) -> None:
        os.makedirs(cls._reports_dir(), exist_ok=True)

    @classmethod
    def _get_report_dir(cls, report_id: str) -> str:
        if not cls.is_valid_report_id(report_id):
            raise ValueError(f"Invalid report ID format: {report_id}")
        return os.path.join(cls._reports_dir(), report_id)

    @classmethod
    def report_dir(cls, report_id: str) -> str:
        """Directory holding a report's state and document; raises ValueError on a bad ID."""
        return cls._get_report_dir(report_id)

    @classmethod
    def _state_path(cls, report_id: str) -> str:
        return os.path.join(cls._get_report_dir(report_id), "state.json")

    @classmethod
    def _content_path(cls, report_id: str) -> str:
        return os.path.join(cls._get_report_dir(report_id), "report.json")

    @classmethod
    def _diagrams_path(cls, report_id: str) -> str:
        return os.path.join(cls._get_report_dir(report_id), "diagrams.json")

    @classmethod
    def create_report(
        cls,
        simulation_id: str,
        project_id: str,
        graph_id: Optional[str] = None,
        standard: str = DEFAULT_STANDARD,
    ) -> ReportState:
        """Create a report workspace and initialize its state.json."""
        cls._ensure_reports_dir()
        report_id = f"report_{uuid.uuid4().hex[:12]}"
        os.makedirs(os.path.join(cls._reports_dir(), report_id), exist_ok=True)

        now = utc_now_iso()
        state = ReportState(
            report_id=report_id,
            simulation_id=simulation_id,
            project_id=project_id,
            graph_id=graph_id,
            standard=standard if standard in VALID_STANDARDS else DEFAULT_STANDARD,
            status=ReportStatus.GENERATING,
            created_at=now,
            updated_at=now,
        )
        cls.save_state(state)
        return state

    @classmethod
    def get_state(cls, report_id: str) -> Optional[ReportState]:
        """Load report state from state.json, or None if invalid or not found."""
        if not cls.is_valid_report_id(report_id):
            return None
        data = read_json(cls._state_path(report_id))
        if not isinstance(data, dict):
            return None
        try:
            return ReportState.from_dict(data)
        except (KeyError, TypeError, ValueError):
            return None

    @classmethod
    def save_state(cls, state: ReportState) -> None:
        """Persist report state to state.json atomically."""
        os.makedirs(cls._get_report_dir(state.report_id), exist_ok=True)
        state.updated_at = utc_now_iso()
        write_json_atomic(cls._state_path(state.report_id), state.to_dict())

    @classmethod
    def get_content(cls, report_id: str) -> Optional[Dict[str, Any]]:
        """Return the report document (markdown, sections, requirements, rtm), or None."""
        if not cls.is_valid_report_id(report_id):
            return None
        data = read_json(cls._content_path(report_id))
        return data if isinstance(data, dict) else None

    @classmethod
    def save_content(cls, report_id: str, content: Dict[str, Any]) -> None:
        """Persist the report document atomically (called repeatedly while streaming)."""
        os.makedirs(cls._get_report_dir(report_id), exist_ok=True)
        write_json_atomic(cls._content_path(report_id), content)

    @classmethod
    def get_diagrams(cls, report_id: str) -> List[Dict[str, Any]]:
        """Design diagrams attached to a report (empty list if none)."""
        if not cls.is_valid_report_id(report_id):
            return []
        data = read_json(cls._diagrams_path(report_id))
        return data if isinstance(data, list) else []

    @classmethod
    def save_diagrams(cls, report_id: str, diagrams: List[Dict[str, Any]]) -> None:
        """Persist the report's diagram list atomically."""
        os.makedirs(cls._get_report_dir(report_id), exist_ok=True)
        write_json_atomic(cls._diagrams_path(report_id), diagrams)

    @classmethod
    def by_simulation(cls, simulation_id: str) -> Optional[ReportState]:
        """Latest report for a simulation (newest created_at), or None."""
        matches = [s for s in cls.list_reports(limit=None) if s.simulation_id == simulation_id]
        return matches[0] if matches else None

    @classmethod
    def list_reports(cls, limit: Optional[int] = 50) -> List[ReportState]:
        """List persisted reports, newest first."""
        cls._ensure_reports_dir()
        reports: List[ReportState] = []
        for report_id in os.listdir(cls._reports_dir()):
            if cls.is_valid_report_id(report_id):
                state = cls.get_state(report_id)
                if state:
                    reports.append(state)
        reports.sort(key=lambda s: s.created_at, reverse=True)
        return reports if limit is None else reports[:limit]

    @classmethod
    def delete_report(cls, report_id: str) -> bool:
        """Delete a report directory and all its contents."""
        if not cls.is_valid_report_id(report_id):
            return False
        report_dir = cls._get_report_dir(report_id)
        if not os.path.exists(report_dir):
            return False
        shutil.rmtree(report_dir, ignore_errors=True)
        return True
