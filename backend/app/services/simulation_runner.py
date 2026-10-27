"""Start, monitor and stop meeting simulations running in their own process."""

from __future__ import annotations

import atexit
import ctypes
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

from app.config import Config
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.meeting.ipc import CommandClient, CommandStatus, CommandType
from app.services.meeting.run_state import TERMINAL_RUN_STATUSES, RunState, RunStatus, RunStore

logger = logging.getLogger(__name__)

SCRIPT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "scripts", "run_meeting_simulation.py")
STOP_GRACE_SECONDS = 60.0
SHUTDOWN_WAIT_SECONDS = 5.0
RESTART_WAIT_SECONDS = 15.0
ENV_CLOSE_GRACE_SECONDS = 5.0
CLOSE_ENV_TIMEOUT_SECONDS = 30.0
# Held in a variable: the editor greys out a branch on os.name written in the condition itself as unreachable on this OS.
IS_WINDOWS = os.name == "nt"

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
    if IS_WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _terminate_pid(pid: int) -> None:
    """Kill the process tree rooted at pid."""
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
        else:
            # A negative pid signals the whole group; start_new_session made the meeting its leader. 9 is SIGKILL.
            os.kill(-pid, 9)
    except (OSError, ProcessLookupError) as error:
        logger.warning("Could not terminate meeting process %s: %s", pid, error)


def _terminate(process: subprocess.Popen) -> None:
    """Kill the process tree of a meeting that is still running."""
    if process.poll() is None:
        _terminate_pid(process.pid)


def _windows_process_created_at(kernel32: Any, handle: Any) -> Optional[datetime]:
    times = [ctypes.c_ulonglong() for _ in range(4)]
    if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        return None
    # FILETIME counts 100ns intervals since 1601-01-01 UTC.
    return datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=times[0].value // 10)


def _pid_alive(pid: Optional[int], started_at: Optional[str] = None) -> bool:
    """Whether the OS still runs this pid as the meeting started at started_at, not a later reuse of the pid."""
    if not pid:
        return False
    if not IS_WINDOWS:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:  # STILL_ACTIVE
            return False
        if started_at:
            created = _windows_process_created_at(kernel32, handle)
            # The meeting records started_at after its process exists; a later process holds a reused pid.
            if created is not None and created > datetime.fromisoformat(started_at) + timedelta(seconds=5):
                return False
        return True
    finally:
        kernel32.CloseHandle(handle)


class SimulationRunner:
    """Process registry of running meeting simulations in this server."""

    _processes: Dict[str, subprocess.Popen] = {}
    _monitors: Dict[str, threading.Thread] = {}
    _guard = threading.Lock()
    _finish_locks: Dict[str, threading.Lock] = {}
    _cleanup_registered = False

    @classmethod
    def _registered(cls, sim_id: str) -> Optional[subprocess.Popen]:
        with cls._guard:
            return cls._processes.get(sim_id)

    @classmethod
    def _finish_lock(cls, sim_id: str) -> threading.Lock:
        with cls._guard:
            return cls._finish_locks.setdefault(sim_id, threading.Lock())

    @classmethod
    def is_running(cls, sim_id: str) -> bool:
        """True while this server holds a live process for the simulation."""
        process = cls._registered(sim_id)
        return process is not None and process.poll() is None

    @classmethod
    def start(
        cls,
        sim_id: str,
        max_rounds: Any = None,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
        enable_graph_memory_update: Optional[bool] = None,
        force: bool = False,
    ) -> RunState:
        """Launch the meeting process and mark the simulation running; force stops a previous run first, and a finished run's open environment is closed."""
        cls.reconcile(sim_id)
        if force or cls.env_status(sim_id)["env_alive"]:
            cls._stop_for_restart(sim_id)
        with SimulationManager.sim_lock(sim_id):
            state = SimulationManager.get_simulation(sim_id)
            if state is None:
                raise SimulationRunError("Simulation not found")
            store = RunStore(SimulationManager.sim_dir(sim_id))
            previous = store.load_state()
            if cls._registered(sim_id) is not None or (previous is not None and previous.status not in TERMINAL_RUN_STATUSES):
                raise SimulationRunError("Simulation is already running")
            config = SimulationManager.get_config(sim_id)
            if state.status not in STARTABLE_STATUSES or not state.config_generated or config is None:
                raise SimulationRunError("Simulation is not prepared; generate its config first")
            rounds = resolve_max_rounds(config, max_rounds)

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
            monitor = threading.Thread(target=cls._monitor, args=(sim_id, process, log_file), daemon=True)
            with cls._guard:
                cls._processes[sim_id] = process
                cls._monitors[sim_id] = monitor

        monitor.start()
        return run

    @classmethod
    def _stop_for_restart(cls, sim_id: str) -> None:
        """Stop whatever still runs the simulation and wait until its end is recorded."""
        process = cls._registered(sim_id)
        if process is None:
            cls.stop(sim_id)  # settles a run left by a previous server, killing its process if it lives
            return
        run = RunStore(SimulationManager.sim_dir(sim_id)).load_state()
        # A finished meeting only keeps its environment open, which closes on the stop flag.
        finished = run is not None and run.status in TERMINAL_RUN_STATUSES
        cls.stop(sim_id, grace_seconds=ENV_CLOSE_GRACE_SECONDS if finished else 0)
        with cls._guard:
            monitor = cls._monitors.get(sim_id)
        if monitor is not None and monitor is not threading.current_thread():
            monitor.join(RESTART_WAIT_SECONDS)
        if cls._registered(sim_id) is process:
            raise SimulationRunError("The previous run is still stopping; try again shortly")

    @classmethod
    def _monitor(cls, sim_id: str, process: subprocess.Popen, log_file: Any) -> None:
        exit_code = process.wait()
        log_file.close()
        try:
            cls.finish(sim_id, exit_code)
        finally:
            with cls._guard:
                if cls._processes.get(sim_id) is process:
                    del cls._processes[sim_id]
                if cls._monitors.get(sim_id) is threading.current_thread():
                    del cls._monitors[sim_id]

    @classmethod
    def finish(cls, sim_id: str, exit_code: int) -> SimulationStatus:
        """Record the end of a meeting process in run_state.json and state.json."""
        with cls._finish_lock(sim_id):
            store = RunStore(SimulationManager.sim_dir(sim_id))
            run = store.load_state() or RunState(simulation_id=sim_id)
            if run.status not in TERMINAL_RUN_STATUSES and store.stop_requested():
                # Killed after a stop request before it could finish the turn.
                run.status, run.end_reason = RunStatus.STOPPED, "stopped"
                store.save_state(run)
            # A completed or stopped run keeps its recorded end; a later exit code only reflects closing its environment.
            elif run.status not in TERMINAL_RUN_STATUSES or run.status is RunStatus.FAILED:
                run.status = RunStatus.FAILED
                run.error = run.error or store.log_tail() or f"Meeting process exited with code {exit_code}"
                store.save_state(run)
            proc = cls._registered(sim_id)
            proc_alive = (proc.poll() is None) if proc is not None else _pid_alive(run.pid, run.started_at)
            if store.env_status().get("status") == "alive" and not proc_alive:
                store.set_env_status("stopped")
                store.append_event("env_closed", reason="process_exited")
            final = _RUN_TO_SIMULATION_STATUS[run.status]

            with SimulationManager.sim_lock(sim_id):
                state = SimulationManager.get_simulation(sim_id)
                if state is not None:
                    state.status = final
                    state.error = run.error if final is SimulationStatus.FAILED else None
                    SimulationManager.save_simulation(state)
        logger.info("Meeting %s finished: %s", sim_id, final.value)
        return final

    @classmethod
    def reconcile(cls, sim_id: str) -> None:
        """Settle a run no process of this server owns: a dead pid ends it, a finished run syncs the session."""
        with SimulationManager.sim_lock(sim_id):
            store = RunStore(SimulationManager.sim_dir(sim_id))
            run = store.load_state()
            if run is None:
                return
            if run.status in TERMINAL_RUN_STATUSES:
                state = SimulationManager.get_simulation(sim_id)
                if state is None or state.status not in (SimulationStatus.RUNNING, SimulationStatus.PAUSED):
                    return
                exit_code = 0  # the run recorded its own end, its environment may still be open; only the session status lags
            else:
                if cls._registered(sim_id) is not None:
                    return  # its monitor records the end
                if _pid_alive(run.pid, run.started_at):
                    return  # still running, outside this server's control
                if not store.stop_requested():
                    run.error = (
                        f"Meeting process {run.pid or '(not started)'} is no longer running; "
                        "the server was likely restarted or killed while it ran"
                    )
                    store.save_state(run)
                exit_code = -1
        cls.finish(sim_id, exit_code)

    @classmethod
    def stop(cls, sim_id: str, grace_seconds: float = STOP_GRACE_SECONDS) -> bool:
        """Ask the meeting to stop after the current turn, killing it after grace_seconds; a run no process owns stops at once."""
        store = RunStore(SimulationManager.sim_dir(sim_id))
        with SimulationManager.sim_lock(sim_id):  # start registers its process under this lock
            process = cls._registered(sim_id)
            run = store.load_state()
        if process is not None:
            store.request_stop()
            if process.poll() is None:
                def _enforce() -> None:
                    deadline = time.monotonic() + grace_seconds
                    while time.monotonic() < deadline and process.poll() is None:
                        time.sleep(1)
                    _terminate(process)

                threading.Thread(target=_enforce, daemon=True).start()
            return True

        if run is None or run.status in TERMINAL_RUN_STATUSES:
            cls.reconcile(sim_id)
            return False
        store.request_stop()
        if _pid_alive(run.pid, run.started_at):
            _terminate_pid(run.pid)
        cls.finish(sim_id, -1)
        return True

    @classmethod
    def get_run_status(cls, sim_id: str) -> Optional[Dict[str, Any]]:
        """Run state of the latest run plus whether its process is alive here."""
        cls.reconcile(sim_id)
        run = RunStore(SimulationManager.sim_dir(sim_id)).load_state()
        if run is None:
            return None
        return {**run.to_dict(), "process_alive": cls.is_running(sim_id)}

    @classmethod
    def env_status(cls, sim_id: str) -> Dict[str, Any]:
        """Whether the meeting environment is open for commands, which needs its process alive too."""
        store = RunStore(SimulationManager.sim_dir(sim_id))
        recorded = store.env_status()
        alive = recorded.get("status") == "alive"
        if alive and not cls.is_running(sim_id):
            run = store.load_state()
            alive = run is not None and _pid_alive(run.pid, run.started_at)
        return {"env_alive": alive, "status": "alive" if alive else "stopped", "updated_at": recorded.get("timestamp")}

    @classmethod
    def close_env(cls, sim_id: str, timeout: float = CLOSE_ENV_TIMEOUT_SECONDS) -> Dict[str, Any]:
        """Ask the environment a finished meeting kept open to close, so its process exits; a running meeting is not stopped."""
        if not cls.env_status(sim_id)["env_alive"]:
            return {"closed": True, "message": "Environment is already closed"}
        logger.info("Closing the environment of meeting %s", sim_id)
        try:
            response = CommandClient(RunStore(SimulationManager.sim_dir(sim_id))).send(CommandType.CLOSE_ENV, timeout=timeout)
        except TimeoutError:
            return {"closed": False, "message": "Close command sent; no answer in time, the environment may still be closing"}
        return {
            "closed": response.status is CommandStatus.COMPLETED,
            "message": (response.result or {}).get("message") or response.error or "",
            "timestamp": response.timestamp,
        }

    @classmethod
    def cleanup_all(cls) -> None:
        """Stop every meeting this server runs and record it as stopped; called when the server exits."""
        with cls._guard:
            running = dict(cls._processes)
        for sim_id, process in running.items():
            try:
                RunStore(SimulationManager.sim_dir(sim_id)).request_stop()
                deadline = time.monotonic() + 1.5
                while time.monotonic() < deadline and process.poll() is None:
                    time.sleep(0.05)
                _terminate(process)
                with cls._guard:
                    monitor = cls._monitors.get(sim_id)
                if monitor is not None and monitor is not threading.current_thread():
                    monitor.join(SHUTDOWN_WAIT_SECONDS)
                if cls._registered(sim_id) is process:
                    # The monitor did not record the end in time; record it before the server exits.
                    logger.warning("Meeting %s did not finish within %ss", sim_id, SHUTDOWN_WAIT_SECONDS)
                    exit_code = process.poll()
                    cls.finish(sim_id, -1 if exit_code is None else exit_code)
            except Exception as error:  # one failure must not leave the other meetings running
                logger.error("Could not stop meeting %s on shutdown: %s", sim_id, error)

    @classmethod
    def register_cleanup(cls) -> None:
        """Run cleanup_all when the server exits: on SIGINT/SIGTERM, SIGBREAK (a closing Windows console), SIGHUP, and atexit."""
        if cls._cleanup_registered:
            return
        cls._cleanup_registered = True
        atexit.register(cls.cleanup_all)
        for name in ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP"):
            signum = getattr(signal, name, None)
            if signum is None:
                continue
            previous = signal.getsignal(signum)

            def _handler(received: int, frame: Any, previous: Any = previous) -> None:
                cls.cleanup_all()
                if callable(previous):
                    previous(received, frame)
                else:
                    raise KeyboardInterrupt

            try:
                signal.signal(signum, _handler)
            except (ValueError, OSError):
                logger.warning("Cannot handle %s outside the main thread; relying on atexit", name)
