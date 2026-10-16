"""Flask application factory.

Wires configuration, CORS, the SQLite database, JSON error handlers, and the
API blueprints together into an app instance.
"""

import os

from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from app.config import Config
from app.core.database import init_db
from app.utils.logger import get_logger

logger = get_logger(__name__)


def create_app(config_object: type[Config] = Config) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_object(config_object)
    app.config["MAX_CONTENT_LENGTH"] = config_object.MAX_CONTENT_LENGTH

    # Allow the frontend (any origin in dev) to call the JSON API.
    CORS(app, resources={r"/api/*": {"origins": "*"}})

    # Ensure runtime directories exist.
    os.makedirs(config_object.UPLOAD_FOLDER, exist_ok=True)

    # Initialize the database schema.
    init_db()

    _register_blueprints(app)
    _register_error_handlers(app)

    @app.get("/api/health")
    def health():  # type: ignore[unused-ignore]
        return jsonify({"status": "ok"})

    logger.info("Flask app initialized")
    return app


def _register_blueprints(app: Flask) -> None:
    from app.api.project_routes import project_bp
    from app.api.graph_routes import graph_bp

    app.register_blueprint(project_bp)
    app.register_blueprint(graph_bp)


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(HTTPException)
    def handle_http_exception(exc: HTTPException):
        return jsonify({"error": exc.description}), exc.code

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        logger.exception("Unhandled error: %s", exc)
        return jsonify({"error": "Internal server error"}), 500
