"""Flask development entrypoint.

Run with: `uv run python run.py` (or via `npm run backend` from the repo root).
"""

from app import create_app
from app.config import Config
from app.services.simulation_runner import SimulationRunner
from app.utils.logger import get_logger

app = create_app()

if __name__ == "__main__":
    # Report missing settings up front; features that do not need them keep working.
    for problem in Config.validate():
        get_logger(__name__).error("Configuration problem: %s", problem)
    # Stop running meetings and record them as stopped when the server shuts down.
    SimulationRunner.register_cleanup()
    app.run(host="0.0.0.0", port=5000, debug=Config.DEBUG)
