"""SRS report model and file-based persistence.

A report is the compiled SRS of one simulation in one standard, grouped by the simulation it belongs to::

    uploads/reports/
        index.json                      report_id → {simulation_id, standard}
        <sim_id>/<standard>/
            state.json                  lifecycle: status, progress, current version
            report.json                 the current document (markdown, sections, requirements, rtm)
            requirement_set.json        generator input of the latest compile
            diagrams.json               design diagrams
            versions/NNNN.json          superseded versions, listed in versions/index.json

The index keeps the id-based API unchanged; it is rebuilt by scanning when an entry is missing or stale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import os
import re
import shutil
import threading
import time
from typing import Any, Dict, List, Optional
import uuid

from app.config import Config
from app.models.simulation_model import SimulationManager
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

VERSIONS_SUBDIR = "versions"
SNAPSHOT_FILE = re.compile(r"^\d+\.json$")
INDEX_RESCAN_SECONDS = 30.0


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


def snapshot_meta(content: Dict[str, Any], version: int) -> Dict[str, Any]:
    """Version-history metadata for one document version."""
    return {
        "version": version,
        "source": content.get("source") or ("compiled" if version == 1 else "edited"),
        "saved_at": content.get("saved_at") or content.get("updated_at") or content.get("generated_at"),
        "chars": len(content.get("markdown_content") or ""),
    }


class ReportManager:
    """File-based report manager: uploads/reports/<sim_id>/<standard>/, one report per standard."""

    REPORTS_DIR: Optional[str] = None
    _report_locks: KeyedLocks[threading.Lock] = KeyedLocks(threading.Lock)
    _index_lock = threading.Lock()
    _last_rescan: Dict[str, float] = {}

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
    def reports_root(cls) -> str:
        """Root folder of all reports (uploads/reports)."""
        return cls.REPORTS_DIR or os.path.join(Config.UPLOAD_FOLDER, "reports")

    @classmethod
    def sim_reports_dir(cls, simulation_id: str) -> str:
        """Folder holding every report of a simulation; raises ValueError on a bad simulation ID."""
        if not SimulationManager.is_valid_simulation_id(simulation_id):
            raise ValueError(f"Invalid simulation ID format: {simulation_id}")
        return os.path.join(cls.reports_root(), simulation_id)

    @classmethod
    def _index_path(cls) -> str:
        return os.path.join(cls.reports_root(), "index.json")

    @classmethod
    def _read_index(cls) -> Dict[str, Dict[str, str]]:
        data = read_json(cls._index_path())
        return data if isinstance(data, dict) else {}

    @classmethod
    def _write_index(cls, index: Dict[str, Dict[str, str]]) -> None:
        os.makedirs(os.path.dirname(cls._index_path()), exist_ok=True)
        write_json_atomic(cls._index_path(), index)

    @classmethod
    def _entry_dir(cls, entry: Dict[str, str]) -> Optional[str]:
        sim_id, standard = entry.get("simulation_id", ""), entry.get("standard", "")
        if not SimulationManager.is_valid_simulation_id(sim_id) or standard not in VALID_STANDARDS:
            return None
        return os.path.join(cls.sim_reports_dir(sim_id), standard)

    @classmethod
    def rebuild_index(cls) -> Dict[str, Dict[str, str]]:
        """Rebuild the report_id index by scanning every simulation's reports folder."""
        index: Dict[str, Dict[str, str]] = {}
        for state in cls.list_reports(limit=None):
            index[state.report_id] = {"simulation_id": state.simulation_id, "standard": state.standard}
        with cls._index_lock:
            cls._write_index(index)
        return index

    @classmethod
    def _may_rescan(cls) -> bool:
        """True when the index is missing or the last rescan is old enough, so unknown ids cannot force a scan each time."""
        root = cls.reports_root()
        now = time.monotonic()
        with cls._index_lock:
            last = cls._last_rescan.get(root)
            if os.path.exists(cls._index_path()) and last is not None and now - last < INDEX_RESCAN_SECONDS:
                return False
            cls._last_rescan[root] = now
        return True

    @classmethod
    def _locate(cls, report_id: str) -> Optional[str]:
        """Folder of an existing report, or None; a stale or missing index entry triggers a rescan."""
        if not cls.is_valid_report_id(report_id):
            return None
        for index in (cls._read_index(), None):
            if index is None:
                if not cls._may_rescan():
                    return None
                index = cls.rebuild_index()
            entry = index.get(report_id)
            path = cls._entry_dir(entry) if entry else None
            if path and os.path.isfile(os.path.join(path, "state.json")):
                return path
        return None

    @classmethod
    def _get_report_dir(cls, report_id: str) -> str:
        if not cls.is_valid_report_id(report_id):
            raise ValueError(f"Invalid report ID format: {report_id}")
        path = cls._locate(report_id)
        if path is None:
            raise ValueError(f"Report not found: {report_id}")
        return path

    @classmethod
    def report_dir(cls, report_id: str) -> str:
        """Directory holding a report's state and document; raises ValueError on a bad or unknown ID."""
        return cls._get_report_dir(report_id)

    @classmethod
    def _file(cls, report_id: str, *parts: str) -> Optional[str]:
        """Path of a file inside an existing report, or None when the report is unknown."""
        base = cls._locate(report_id)
        return os.path.join(base, *parts) if base else None

    @staticmethod
    def _snapshot_name(version: int) -> str:
        return f"{int(version):04d}.json"


    @classmethod
    def create_report(
        cls,
        simulation_id: str,
        project_id: str,
        graph_id: Optional[str] = None,
        standard: str = DEFAULT_STANDARD,
        generate_task_id: Optional[str] = None,
    ) -> ReportState:
        """Create the simulation's report for one standard; raises ValueError if it already exists."""
        standard = standard if standard in VALID_STANDARDS else DEFAULT_STANDARD
        report_dir = os.path.join(cls.sim_reports_dir(simulation_id), standard)
        if os.path.isfile(os.path.join(report_dir, "state.json")):
            raise ValueError(f"The {standard} report of {simulation_id} already exists")
        os.makedirs(report_dir, exist_ok=True)

        now = utc_now_iso()
        state = ReportState(
            report_id=f"report_{uuid.uuid4().hex[:12]}",
            simulation_id=simulation_id,
            project_id=project_id,
            graph_id=graph_id,
            standard=standard,
            status=ReportStatus.GENERATING,
            generate_task_id=generate_task_id,
            created_at=now,
            updated_at=now,
        )
        write_json_atomic(os.path.join(report_dir, "state.json"), state.to_dict())
        with cls._index_lock:
            index = cls._read_index()
            index[state.report_id] = {"simulation_id": simulation_id, "standard": standard}
            cls._write_index(index)
        return state

    @classmethod
    def get_state(cls, report_id: str) -> Optional[ReportState]:
        """Load report state from state.json, or None if invalid or not found."""
        path = cls._file(report_id, "state.json")
        data = read_json(path) if path else None
        if not isinstance(data, dict):
            return None
        try:
            return ReportState.from_dict(data)
        except (KeyError, TypeError, ValueError):
            return None

    @classmethod
    def save_state(cls, state: ReportState) -> None:
        """Persist report state to state.json atomically."""
        state.updated_at = utc_now_iso()
        write_json_atomic(os.path.join(cls._get_report_dir(state.report_id), "state.json"), state.to_dict())

    @classmethod
    def get_content(cls, report_id: str) -> Optional[Dict[str, Any]]:
        """Return the report document (markdown, sections, requirements, rtm), or None."""
        path = cls._file(report_id, "report.json")
        data = read_json(path) if path else None
        return data if isinstance(data, dict) else None

    @classmethod
    def save_content(cls, report_id: str, content: Dict[str, Any]) -> None:
        """Persist the report document atomically (called repeatedly while streaming)."""
        write_json_atomic(os.path.join(cls._get_report_dir(report_id), "report.json"), content)


    @classmethod
    def save_version_snapshot(cls, report_id: str, version: int, content: Dict[str, Any]) -> None:
        """Freeze a superseded document version under versions/NNNN.json and record it in versions/index.json."""
        versions_dir = os.path.join(cls._get_report_dir(report_id), VERSIONS_SUBDIR)
        os.makedirs(versions_dir, exist_ok=True)
        write_json_atomic(os.path.join(versions_dir, cls._snapshot_name(version)), content)
        entries = [e for e in cls.version_index(report_id) if e.get("version") != int(version)]
        entries.append(snapshot_meta(content, int(version)))
        write_json_atomic(os.path.join(versions_dir, "index.json"), sorted(entries, key=lambda e: e["version"]))

    @classmethod
    def version_index(cls, report_id: str) -> List[Dict[str, Any]]:
        """Metadata of the stored snapshots (versions/index.json), ascending."""
        path = cls._file(report_id, VERSIONS_SUBDIR, "index.json")
        data = read_json(path) if path else None
        return [e for e in data if isinstance(e, dict) and isinstance(e.get("version"), int)] if isinstance(data, list) else []

    @classmethod
    def get_version_snapshot(cls, report_id: str, version: int) -> Optional[Dict[str, Any]]:
        """A superseded document version, or None if it was never saved."""
        path = cls._file(report_id, VERSIONS_SUBDIR, cls._snapshot_name(version))
        data = read_json(path) if path else None
        return data if isinstance(data, dict) else None

    @classmethod
    def list_version_snapshots(cls, report_id: str) -> List[int]:
        """Version numbers with a stored snapshot, ascending."""
        path = cls._file(report_id, VERSIONS_SUBDIR)
        if path is None or not os.path.isdir(path):
            return []
        return sorted(int(name[:-5]) for name in os.listdir(path) if SNAPSHOT_FILE.match(name))


    @classmethod
    def get_diagrams(cls, report_id: str) -> List[Dict[str, Any]]:
        """Design diagrams attached to a report (empty list if none)."""
        path = cls._file(report_id, "diagrams.json")
        data = read_json(path) if path else None
        return data if isinstance(data, list) else []

    @classmethod
    def save_diagrams(cls, report_id: str, diagrams: List[Dict[str, Any]]) -> None:
        """Persist the report's diagram list atomically."""
        write_json_atomic(os.path.join(cls._get_report_dir(report_id), "diagrams.json"), diagrams)

    @classmethod
    def delete_diagram(cls, report_id: str, diagram_id: str) -> bool:
        """Remove one diagram from a report; False when the report has no such diagram."""
        with cls.report_lock(report_id):
            diagrams = cls.get_diagrams(report_id)
            remaining = [d for d in diagrams if d.get("diagram_id") != diagram_id]
            if len(remaining) == len(diagrams):
                return False
            cls.save_diagrams(report_id, remaining)
        return True


    @classmethod
    def by_simulation(cls, simulation_id: str, standard: Optional[str] = None) -> Optional[ReportState]:
        """Most recently active report for a simulation (optionally of one standard), or None."""
        reports = cls.list_by_simulation(simulation_id)
        if standard is not None:
            reports = [s for s in reports if s.standard == standard]
        return reports[0] if reports else None

    @classmethod
    def list_by_simulation(cls, simulation_id: str) -> List[ReportState]:
        """The simulation's reports (one per standard), most recently active first."""
        if not SimulationManager.is_valid_simulation_id(simulation_id):
            return []
        base = cls.sim_reports_dir(simulation_id)
        if not os.path.isdir(base):
            return []
        reports: List[ReportState] = []
        for standard in os.listdir(base):
            data = read_json(os.path.join(base, standard, "state.json"))
            if standard in VALID_STANDARDS and isinstance(data, dict):
                try:
                    reports.append(ReportState.from_dict(data))
                except (KeyError, TypeError, ValueError):
                    continue
        return sorted(reports, key=lambda s: s.updated_at, reverse=True)

    @classmethod
    def list_reports(cls, limit: Optional[int] = 50) -> List[ReportState]:
        """Every persisted report across simulations, newest first."""
        root = cls.reports_root()
        reports: List[ReportState] = []
        if os.path.isdir(root):
            for sim_id in os.listdir(root):
                if SimulationManager.is_valid_simulation_id(sim_id):
                    reports.extend(cls.list_by_simulation(sim_id))
        reports.sort(key=lambda s: s.created_at, reverse=True)
        return reports if limit is None else reports[:limit]

    @classmethod
    def delete_report(cls, report_id: str) -> bool:
        """Delete a report folder and all its contents."""
        report_dir = cls._locate(report_id)
        if report_dir is None:
            return False
        shutil.rmtree(report_dir, ignore_errors=True)
        with cls._index_lock:
            index = cls._read_index()
            index.pop(report_id, None)
            cls._write_index(index)
        return True
