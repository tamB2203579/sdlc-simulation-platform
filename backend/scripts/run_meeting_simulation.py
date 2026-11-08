"""Run one requirements-analysis meeting simulation in its own process.

Started by SimulationRunner; usage from the backend directory:
    python scripts/run_meeting_simulation.py --simulation-id sim_xxxxxxxxxxxx --recommended-rounds 8
"""

import argparse
import asyncio
import os
import signal
import sys
import traceback

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from app.models.simulation_model import SimulationManager
from app.services.meeting.engine import run_meeting
from app.services.meeting.run_state import RunStatus, RunStore


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a requirements-analysis meeting simulation.")
    parser.add_argument("--simulation-id", required=True)
    parser.add_argument("--recommended-rounds", type=int, required=True)
    parser.add_argument(
        "--graph-memory",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Feed utterances into the project's Zep graph while running (default: on).",
    )
    parser.add_argument(
        "--wait-for-commands",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Keep the environment open after the meeting until a close_env command arrives (default: on).",
    )
    args = parser.parse_args()

    store = RunStore(SimulationManager.sim_dir(args.simulation_id))

    def request_stop(signum, frame):
        store.request_stop()

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), request_stop)

    try:
        state = asyncio.run(run_meeting(
            args.simulation_id, args.recommended_rounds, store=store, graph_memory=args.graph_memory,
            wait_for_commands=args.wait_for_commands,
        ))
    except Exception:
        traceback.print_exc()
        return 1
    print(f"Meeting {args.simulation_id} ended: {state.status.value} ({state.end_reason})", flush=True)
    return 1 if state.status is RunStatus.FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
