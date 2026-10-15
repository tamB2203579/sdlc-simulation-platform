"""Flask development entrypoint.

Run with: `uv run python run.py` (or via `npm run backend` from the repo root).
"""

from app import create_app
from app.config import Config

app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=Config.DEBUG)
