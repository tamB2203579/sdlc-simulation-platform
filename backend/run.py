"""Flask development entrypoint.

Run with: `uv run python run.py` (or via `npm run backend` from the repo root).
"""

from app import create_app
from app.config import Config
from app.services.simulation_runner import SimulationRunner

app = create_app()

if __name__ == "__main__":
    # Stop running meetings and record them as stopped when the server shuts down.
    SimulationRunner.register_cleanup()
    app.run(host="0.0.0.0", port=5000, debug=Config.DEBUG)
