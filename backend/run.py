"""Flask development entrypoint.

Run with: `uv run python run.py` (or via `npm run backend` from the repo root).
"""

from app import create_app
from app.config import Config
from app.services.report.export import pdf_renderer_available
from app.services.simulation_runner import SimulationRunner
from app.utils.logger import get_logger

app = create_app()

if __name__ == "__main__":
    # Report missing settings up front; features that do not need them keep working.
    for problem in Config.validate():
        get_logger(__name__).error("Configuration problem: %s", problem)
    if not pdf_renderer_available():
        get_logger(__name__).error(
            "Configuration problem: Chromium is not installed, so PDF export is skipped. Run `uv run playwright install chromium`."
        )
    # Stop running meetings and record them as stopped when the server shuts down.
    SimulationRunner.register_cleanup()
    # The Werkzeug debugger runs arbitrary code, so debug mode never listens beyond this machine.
    app.run(host="127.0.0.1" if Config.DEBUG else Config.HOST, port=5000, debug=Config.DEBUG)
