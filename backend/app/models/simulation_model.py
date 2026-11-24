"""Simulation model and file-based persistence helpers."""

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


class SimulationStatus(str, Enum):
    """Lifecycle status of a simulation."""

    CREATED = "created"
    PREPARING = "preparing"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass
class SimulationState:
    """Simulation state entity persisted in state.json."""

    simulation_id: str
    project_id: str
    graph_id: Optional[str] = None
    status: SimulationStatus = SimulationStatus.CREATED
    profiles_generated: bool = False
    config_generated: bool = False
    generation_stage: Optional[str] = None  # None | generating_profiles | generating_config | completed | failed
    prepare_task_id: Optional[str] = None
    config_reasoning: Optional[str] = None
    error: Optional[str] = None
    # The brief this simulation explores; None keeps the project's.
    simulation_requirement: Optional[str] = None
    # Set when this simulation continues an earlier one.
    parent_simulation_id: Optional[str] = None
    # Documents added to this simulation (ingested into the project's shared graph).
    files: List[Dict[str, Any]] = field(default_factory=list)
    documents_ingested: bool = False
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "simulation_id": self.simulation_id,
            "project_id": self.project_id,
            "graph_id": self.graph_id,
            "status": (
                self.status.value
                if isinstance(self.status, SimulationStatus)
                else self.status
            ),
            "profiles_generated": self.profiles_generated,
            "config_generated": self.config_generated,
            "generation_stage": self.generation_stage,
            "prepare_task_id": self.prepare_task_id,
            "simulation_requirement": self.simulation_requirement,
            "parent_simulation_id": self.parent_simulation_id,
            "files": list(self.files),
            "documents_ingested": self.documents_ingested,
            "config_reasoning": self.config_reasoning,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SimulationState:
        """Deserialize SimulationState from dictionary."""
        status_val = data.get("status", "created")
        if isinstance(status_val, str):
            try:
                status_val = SimulationStatus(status_val)
            except ValueError:
                status_val = SimulationStatus.CREATED

        return cls(
            simulation_id=data["simulation_id"],
            project_id=data["project_id"],
            graph_id=data.get("graph_id"),
            status=status_val,
            profiles_generated=bool(data.get("profiles_generated", False)),
            config_generated=bool(data.get("config_generated", False)),
            generation_stage=data.get("generation_stage"),
            prepare_task_id=data.get("prepare_task_id"),
            config_reasoning=data.get("config_reasoning"),
            error=data.get("error"),
            simulation_requirement=data.get("simulation_requirement"),
            parent_simulation_id=data.get("parent_simulation_id"),
            files=list(data.get("files") or []),
            documents_ingested=bool(data.get("documents_ingested", False)),
            created_at=data.get("created_at") or utc_now_iso(),
            updated_at=data.get("updated_at") or utc_now_iso(),
        )


DEFAULT_AGENTS: List[Dict[str, Any]] = [
    {"agent_id": 0, "role": "Customer"},
    {"agent_id": 1, "role": "BA"},
    {"agent_id": 2, "role": "Domain Expert"},
]

SIMULATION_ID_REGEX = re.compile(r"^sim_[0-9a-f]{12}$")


class SimulationManager:
    """File-based simulation manager persisting state and configurations under uploads/simulations."""

    SIMULATIONS_DIR: Optional[str] = None
    _sim_locks: KeyedLocks[threading.Lock] = KeyedLocks(threading.Lock)

    @classmethod
    def is_valid_simulation_id(cls, sim_id: str) -> bool:
        """Return True if sim_id matches the required regex format."""
        if not sim_id or not isinstance(sim_id, str):
            return False
        return bool(SIMULATION_ID_REGEX.match(sim_id.strip()))

    @classmethod
    def sim_lock(cls, sim_id: str) -> threading.Lock:
        """Return per-simulation lock for coordinating state updates and prepare tasks."""
        return cls._sim_locks.get(sim_id)

    @classmethod
    def _simulations_dir(cls) -> str:
        return cls.SIMULATIONS_DIR or Config.OASIS_SIMULATION_DATA_DIR

    @classmethod
    def _ensure_simulations_dir(cls) -> None:
        os.makedirs(cls._simulations_dir(), exist_ok=True)

    @classmethod
    def _get_sim_dir(cls, sim_id: str) -> str:
        if not cls.is_valid_simulation_id(sim_id):
            raise ValueError(f"Invalid simulation ID format: {sim_id}")
        return os.path.join(cls._simulations_dir(), sim_id)

    @classmethod
    def sim_dir(cls, sim_id: str) -> str:
        """Directory holding a simulation's state, config and run files; raises ValueError on a bad ID."""
        return cls._get_sim_dir(sim_id)

    @classmethod
    def _get_state_path(cls, sim_id: str) -> str:
        return os.path.join(cls._get_sim_dir(sim_id), "state.json")

    @classmethod
    def _get_config_path(cls, sim_id: str) -> str:
        return os.path.join(cls._get_sim_dir(sim_id), "simulation_config.json")

    @classmethod
    def _get_profiles_path(cls, sim_id: str) -> str:
        return os.path.join(cls._get_sim_dir(sim_id), "profiles.json")

    @classmethod
    def create_simulation(
        cls, project_id: str, graph_id: Optional[str] = None, **fields: Any
    ) -> SimulationState:
        """Create a new simulation workspace and initialize state.json."""
        cls._ensure_simulations_dir()
        sim_id = f"sim_{uuid.uuid4().hex[:12]}"
        sim_dir = os.path.join(cls._simulations_dir(), sim_id)
        os.makedirs(sim_dir, exist_ok=True)

        now = utc_now_iso()
        state = SimulationState(
            simulation_id=sim_id,
            project_id=project_id,
            graph_id=graph_id,
            status=SimulationStatus.CREATED,
            created_at=now,
            updated_at=now,
            **fields,
        )
        cls.save_simulation(state)
        return state

    @classmethod
    def get_simulation(cls, sim_id: str) -> Optional[SimulationState]:
        """Load simulation state from state.json, or None if invalid or not found."""
        if not cls.is_valid_simulation_id(sim_id):
            return None

        data = read_json(cls._get_state_path(sim_id))
        if not isinstance(data, dict):
            return None
        try:
            return SimulationState.from_dict(data)
        except (KeyError, TypeError, ValueError):
            return None

    @classmethod
    def save_simulation(cls, state: SimulationState) -> None:
        """Persist simulation state to state.json atomically."""
        os.makedirs(cls._get_sim_dir(state.simulation_id), exist_ok=True)
        state.updated_at = utc_now_iso()
        write_json_atomic(cls._get_state_path(state.simulation_id), state.to_dict())

    @classmethod
    def get_config(cls, sim_id: str) -> Optional[Dict[str, Any]]:
        """Return simulation configuration from simulation_config.json, or None."""
        if not cls.is_valid_simulation_id(sim_id):
            return None
        config = read_json(cls._get_config_path(sim_id))
        # Configs saved before the rename call the recommended round count max_rounds.
        round_config = (config or {}).get("round_config")
        if isinstance(round_config, dict) and "max_rounds" in round_config:
            round_config.setdefault("recommended_rounds", round_config.pop("max_rounds"))
        return config

    @classmethod
    def save_config(cls, sim_id: str, config: Dict[str, Any]) -> None:
        """Persist simulation configuration atomically."""
        os.makedirs(cls._get_sim_dir(sim_id), exist_ok=True)
        write_json_atomic(cls._get_config_path(sim_id), config)

    @classmethod
    def documents_dir(cls, sim_id: str) -> str:
        """Folder of the documents added to a simulation."""
        return os.path.join(cls._get_sim_dir(sim_id), "documents")

    @classmethod
    def save_extracted_text(cls, sim_id: str, text: str) -> None:
        """Persist the text of the documents added to a simulation."""
        os.makedirs(cls._get_sim_dir(sim_id), exist_ok=True)
        with open(os.path.join(cls._get_sim_dir(sim_id), "extracted_text.txt"), "w", encoding="utf-8") as f:
            f.write(text)

    @classmethod
    def get_extracted_text(cls, sim_id: str) -> str:
        """Text of the documents added to a simulation, or an empty string."""
        if not cls.is_valid_simulation_id(sim_id):
            return ""
        path = os.path.join(cls._get_sim_dir(sim_id), "extracted_text.txt")
        if not os.path.exists(path):
            return ""
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    @classmethod
    def save_profiles(cls, sim_id: str, profiles: List[Dict[str, Any]]) -> None:
        """Persist the generated agent profiles (profiles.json) atomically."""
        os.makedirs(cls._get_sim_dir(sim_id), exist_ok=True)
        write_json_atomic(cls._get_profiles_path(sim_id), profiles)

    @classmethod
    def get_profiles(cls, sim_id: str) -> Optional[List[Dict[str, Any]]]:
        """Return generated profiles from profiles.json, or None if absent."""
        if not cls.is_valid_simulation_id(sim_id):
            return None
        data = read_json(cls._get_profiles_path(sim_id))
        return data if isinstance(data, list) else None

    @classmethod
    def get_agents(cls, sim_id: str) -> List[Dict[str, Any]]:
        """Return agents from profiles.json if generated, else fallback to DEFAULT_AGENTS."""
        if cls.is_valid_simulation_id(sim_id):
            data = read_json(cls._get_profiles_path(sim_id))
            if isinstance(data, list) and len(data) > 0:
                return data

        return [dict(a) for a in DEFAULT_AGENTS]

    @classmethod
    def list_simulations(cls, limit: Optional[int] = 50) -> List[SimulationState]:
        """List persisted simulations sorted by creation time descending."""
        cls._ensure_simulations_dir()
        simulations: List[SimulationState] = []
        for sim_id in os.listdir(cls._simulations_dir()):
            if cls.is_valid_simulation_id(sim_id):
                state = cls.get_simulation(sim_id)
                if state:
                    simulations.append(state)

        simulations.sort(key=lambda s: s.created_at, reverse=True)
        return simulations if limit is None else simulations[:limit]

    @classmethod
    def delete_simulation(cls, sim_id: str) -> bool:
        """Delete simulation directory and all contents."""
        if not cls.is_valid_simulation_id(sim_id):
            return False

        sim_dir = cls._get_sim_dir(sim_id)
        if not os.path.exists(sim_dir):
            return False

        shutil.rmtree(sim_dir, ignore_errors=True)
        return True
