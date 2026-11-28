"""Run state, event log, stop flag and environment status of a meeting simulation, stored in its directory."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import json
import os
import shutil
import threading
from typing import Any, Dict, List, Optional

from app.config import Config
from app.utils.json_store import read_json, write_json_atomic
from app.utils.timestamps import utc_now_iso


class RunStatus(str, Enum):
    """Lifecycle of one meeting run."""

    STARTING = "starting"
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


TERMINAL_RUN_STATUSES = frozenset({RunStatus.COMPLETED, RunStatus.STOPPED, RunStatus.FAILED})


def meeting_round_limit(recommended_rounds: int, extra_rounds: int) -> int:
    """The fixed discussion limit for the run's budget."""
    return min(recommended_rounds + extra_rounds, max(Config.SIMULATION_MAX_ROUNDS, recommended_rounds))


@dataclass
class RunState:
    """Progress of a meeting run, persisted as run_state.json."""

    simulation_id: str
    status: RunStatus = RunStatus.STARTING
    total_rounds: int = 0
    current_round: int = 0
    agent_count: int = 0
    completed_rounds: int = 0
    recommended_rounds: int = 0
    round_limit: int = 0
    stage: Optional[str] = None
    open_work: List[Dict[str, Any]] = field(default_factory=list)
    phase: Optional[str] = None
    speaker: Optional[str] = None
    utterance_count: int = 0
    requirements: int = 0
    specified: int = 0  # requirements with an up-to-date specification
    confirmed: int = 0  # specifications confirmed by the Customer
    agenda_total: int = 0
    agenda_covered: int = 0
    graph_pending_episodes: int = 0  # meeting episodes Zep had not processed when the run ended
    graph_failed_batches: int = 0  # meeting batches Zep refused, so their content never reached the graph
    normalized_items: int = 0
    normalization_error: Optional[str] = None
    end_reason: Optional[str] = None  # converged | blocked | max_rounds | budget | stopped | llm_unavailable
    # One convergence snapshot per round (round 0 is the seed baseline), see engine.round_metrics.
    metrics_history: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None
    pid: Optional[int] = None
    started_at: Optional[str] = None
    updated_at: Optional[str] = None
    completed_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        data = asdict(self)
        data["status"] = self.status.value
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RunState":
        """Rebuild from run_state.json, treating an unknown status as failed."""
        try:
            status = RunStatus(data.get("status", RunStatus.STARTING.value))
        except ValueError:
            status = RunStatus.FAILED
        fields = {key: data.get(key) for key in cls.__dataclass_fields__ if key in data and key != "status"}
        if "completed_rounds" not in fields:
            history = fields.get("metrics_history") or []
            fallback = fields.get("current_round", 0) if status is RunStatus.COMPLETED else 0
            fields["completed_rounds"] = max((row.get("round", 0) for row in history), default=fallback)
        return cls(**{**fields, "status": status})


@dataclass
class _EventDetails:
    """What has been read of one event log so far."""

    offset: int = 0
    closing: bool = False
    details: Dict[int, Dict[str, Any]] = field(default_factory=dict)


_details_cache: Dict[str, _EventDetails] = {}
_details_lock = threading.Lock()


class RunStore:
    """Files of one meeting run inside the simulation directory."""

    def __init__(self, sim_dir: str) -> None:
        self.sim_dir = sim_dir
        self.state_path = os.path.join(sim_dir, "run_state.json")
        self.events_path = os.path.join(sim_dir, "events.jsonl")
        self.stop_path = os.path.join(sim_dir, "stop.flag")
        self.db_path = os.path.join(sim_dir, "meeting.db")
        self.log_path = os.path.join(sim_dir, "simulation.log")
        self.oasis_log_dir = os.path.join(sim_dir, "log")
        self.env_status_path = os.path.join(sim_dir, "env_status.json")
        self.requirements_path = os.path.join(sim_dir, "requirements.json")
        self.commands_dir = os.path.join(sim_dir, "ipc_commands")
        self.responses_dir = os.path.join(sim_dir, "ipc_responses")

    def load_state(self) -> Optional[RunState]:
        """Current run state, or None before the first run."""
        data = read_json(self.state_path)
        return RunState.from_dict(data) if isinstance(data, dict) else None

    def save_state(self, state: RunState) -> None:
        """Persist the run state atomically and stamp updated_at."""
        state.updated_at = utc_now_iso()
        write_json_atomic(self.state_path, state.to_dict())

    def append_event(self, event_type: str, **data: Any) -> None:
        """Append one event line to events.jsonl."""
        line = json.dumps({"event": event_type, "timestamp": utc_now_iso(), **data}, ensure_ascii=False)
        with open(self.events_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def utterance_details(self) -> Dict[int, Dict[str, Any]]:
        """Round, logged time and closing flag of every utterance in the event log, by rowid; polls read only new lines."""
        with _details_lock:
            cached = _details_cache.get(self.events_path)
            if cached is None or not os.path.exists(self.events_path) or os.path.getsize(self.events_path) < cached.offset:
                cached = _details_cache[self.events_path] = _EventDetails()
            if not os.path.exists(self.events_path):
                return {}
            with open(self.events_path, "rb") as f:
                f.seek(cached.offset)
                chunk = f.read()
            # The writer may be mid-line; an unfinished line waits for the next poll.
            complete = chunk[: chunk.rfind(b"\n") + 1]
            cached.offset += len(complete)
            for line in complete.decode("utf-8", errors="replace").splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                kind = event.get("event")
                if kind == "closing_start":
                    cached.closing = True
                elif kind == "utterance" and isinstance(event.get("rowid"), int):
                    details = {
                        "round": event.get("round"),
                        "timestamp": event.get("timestamp"),
                        "closing": cached.closing,
                    }
                    if isinstance(event.get("phase"), str):
                        details["phase"] = event["phase"]
                    cached.details[event["rowid"]] = details
            return dict(cached.details)

    def read_events(self, after: int = 0, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Events after the first after lines, at most limit of them."""
        if not os.path.exists(self.events_path):
            return []
        events: List[Dict[str, Any]] = []
        with open(self.events_path, "r", encoding="utf-8") as f:
            for index, line in enumerate(f):
                if index < after or not line.strip():
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
                if limit is not None and len(events) >= limit:
                    break
        return events

    def reset_run_files(self) -> None:
        """Remove files of a previous run before starting a new one."""
        with _details_lock:
            _details_cache.pop(self.events_path, None)
        for path in (self.events_path, self.stop_path, self.db_path, self.env_status_path, self.requirements_path):
            if os.path.exists(path):
                os.remove(path)
        for directory in (self.commands_dir, self.responses_dir):
            shutil.rmtree(directory, ignore_errors=True)

    def save_requirements(self, data: Dict[str, Any]) -> None:
        """Persist the canonical requirement set atomically."""
        write_json_atomic(self.requirements_path, data)

    def load_requirements(self) -> Optional[Dict[str, Any]]:
        """Load the canonical requirement set, or None if not generated yet."""
        data = read_json(self.requirements_path)
        return data if isinstance(data, dict) else None

    def set_env_status(self, status: str) -> None:
        """Record whether the meeting environment is open for commands (alive) or closed (stopped)."""
        write_json_atomic(self.env_status_path, {"status": status, "timestamp": utc_now_iso()})

    def env_status(self) -> Dict[str, Any]:
        """Last recorded environment status, empty before the environment was ever kept open."""
        data = read_json(self.env_status_path)
        return data if isinstance(data, dict) else {}

    def request_stop(self) -> None:
        """Ask the running meeting to stop after the current turn."""
        with open(self.stop_path, "w", encoding="utf-8") as f:
            f.write(utc_now_iso())

    def stop_requested(self) -> bool:
        """True once a stop was requested for this run."""
        return os.path.exists(self.stop_path)

    def log_tail(self, max_chars: int = 2000) -> str:
        """Last characters of simulation.log, for error reports."""
        if not os.path.exists(self.log_path):
            return ""
        with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()[-max_chars:]
