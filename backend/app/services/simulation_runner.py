"""Start, monitor and stop meeting simulations running in their own process."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional

from app.config import Config
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.meeting.run_state import TERMINAL_RUN_STATUSES, RunState, RunStatus, RunStore

logger = logging.getLogger(__name__)

SCRIPT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "scripts", "run_meeting_simulation.py")
STOP_GRACE_SECONDS = 60.0

# Simulation statuses from which a (re)run may start.
STARTABLE_STATUSES = frozenset({
    SimulationStatus.READY,
    SimulationStatus.COMPLETED,
    SimulationStatus.STOPPED,
    SimulationStatus.FAILED,
})

_RUN_TO_SIMULATION_STATUS = {
    RunStatus.COMPLETED: SimulationStatus.COMPLETED,
    RunStatus.STOPPED: SimulationStatus.STOPPED,
    RunStatus.FAILED: SimulationStatus.FAILED,
}


class SimulationRunError(ValueError):
    """Raised when a simulation cannot be started in its current state."""


def resolve_max_rounds(config: Dict[str, Any], custom_rounds: Any = None) -> int:
    """Rounds to run: the user's value within the allowed range if given, else the config's estimate."""
    min_r, max_r = Config.SIMULATION_MIN_ROUNDS, Config.SIMULATION_MAX_ROUNDS
    if custom_rounds is None:
        estimated = (config.get("round_config") or {}).get("max_rounds")
        if not isinstance(estimated, int) or isinstance(estimated, bool):
            raise SimulationRunError("Simulation config has no estimated max_rounds")
        return estimated
    if not isinstance(custom_rounds, int) or isinstance(custom_rounds, bool):
        raise SimulationRunError("max_rounds must be an integer")
    if not min_r <= custom_rounds <= max_r:
        raise SimulationRunError(f"max_rounds must be between {min_r} and {max_r}")
    return custom_rounds


def _process_options() -> Dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _terminate(process: subprocess.Popen) -> None:
    """Kill the process tree of a meeting that did not stop in time."""
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError) as error:
        logger.warning("Could not terminate meeting process %s: %s", process.pid, error)


class SimulationRunner:
    """Process registry of running meeting simulations in this server."""

    _processes: Dict[str, subprocess.Popen] = {}
    _guard = threading.Lock()

    @classmethod
    def is_running(cls, sim_id: str) -> bool:
        """True while this server holds a live process for the simulation."""
        with cls._guard:
            process = cls._processes.get(sim_id)
        return process is not None and process.poll() is None

    @classmethod
    def start(
        cls,
        sim_id: str,
        max_rounds: Any = None,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
        enable_graph_memory_update: Optional[bool] = None,
    ) -> RunState:
        """Launch the meeting process and mark the simulation running; graph memory is on unless turned off."""
        with SimulationManager.sim_lock(sim_id):
            state = SimulationManager.get_simulation(sim_id)
            if state is None:
                raise SimulationRunError("Simulation not found")
            if cls.is_running(sim_id):
                raise SimulationRunError("Simulation is already running")
            config = SimulationManager.get_config(sim_id)
            if state.status not in STARTABLE_STATUSES or not state.config_generated or config is None:
                raise SimulationRunError("Simulation is not prepared; generate its config first")
            rounds = resolve_max_rounds(config, max_rounds)

            store = RunStore(SimulationManager.sim_dir(sim_id))
            store.reset_run_files()
            run = RunState(simulation_id=sim_id, status=RunStatus.STARTING, total_rounds=rounds)
            store.save_state(run)

            command = [sys.executable, SCRIPT_PATH, "--simulation-id", sim_id, "--max-rounds", str(rounds)]
            if enable_graph_memory_update is not None:
                command.append("--graph-memory" if enable_graph_memory_update else "--no-graph-memory")
            log_file = open(store.log_path, "w", encoding="utf-8")
            try:
                process = popen(
                    command,
                    cwd=store.sim_dir,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                    **_process_options(),
                )
            except Exception:
                log_file.close()
                raise
            run.pid = process.pid
            store.save_state(run)

            state.status = SimulationStatus.RUNNING
            state.error = None
            SimulationManager.save_simulation(state)
            with cls._guard:
                cls._processes[sim_id] = process

        threading.Thread(target=cls._monitor, args=(sim_id, process, log_file), daemon=True).start()
        return run

    @classmethod
    def _monitor(cls, sim_id: str, process: subprocess.Popen, log_file: Any) -> None:
        exit_code = process.wait()
        log_file.close()
        cls.finish(sim_id, exit_code)

    @classmethod
    def finish(cls, sim_id: str, exit_code: int) -> SimulationStatus:
        """Record the end of a meeting process in run_state.json and state.json."""
        store = RunStore(SimulationManager.sim_dir(sim_id))
        run = store.load_state() or RunState(simulation_id=sim_id)
        if run.status not in TERMINAL_RUN_STATUSES and store.stop_requested():
            # Killed after a stop request before it could finish the turn.
            run.status, run.end_reason = RunStatus.STOPPED, "stopped"
            store.save_state(run)
        elif (exit_code != 0 and run.status is not RunStatus.STOPPED) or run.status not in TERMINAL_RUN_STATUSES:
            run.status = RunStatus.FAILED
            run.error = run.error or store.log_tail() or f"Meeting process exited with code {exit_code}"
            store.save_state(run)
        final = _RUN_TO_SIMULATION_STATUS[run.status]

        with SimulationManager.sim_lock(sim_id):
            state = SimulationManager.get_simulation(sim_id)
            if state is not None:
                state.status = final
                state.error = run.error if final is SimulationStatus.FAILED else None
                SimulationManager.save_simulation(state)
        with cls._guard:
            cls._processes.pop(sim_id, None)
        logger.info("Meeting %s finished: %s", sim_id, final.value)
        return final

    @classmethod
    def stop(cls, sim_id: str, grace_seconds: float = STOP_GRACE_SECONDS) -> bool:
        """Ask the meeting to stop after the current turn, killing it after grace_seconds."""
        with cls._guard:
            process = cls._processes.get(sim_id)
        if process is None or process.poll() is not None:
            return False
        RunStore(SimulationManager.sim_dir(sim_id)).request_stop()

        def _enforce() -> None:
            deadline = time.monotonic() + grace_seconds
            while time.monotonic() < deadline and process.poll() is None:
                time.sleep(1)
            _terminate(process)

        threading.Thread(target=_enforce, daemon=True).start()
        return True

    @classmethod
    def get_run_status(cls, sim_id: str) -> Optional[Dict[str, Any]]:
        """Run state of the latest run plus whether its process is alive here."""
        run = RunStore(SimulationManager.sim_dir(sim_id)).load_state()
        if run is None:
            return None
        return {**run.to_dict(), "process_alive": cls.is_running(sim_id)}
