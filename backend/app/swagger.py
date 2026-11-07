"""Swagger / OpenAPI integration for Agora Flask backend."""

import re
from typing import Any, Dict
from flask import Flask
from flasgger import Swagger


def _generate_swagger_paths(app: Flask) -> Dict[str, Any]:
    """Inspect app.url_map and view functions to automatically build OpenAPI paths."""
    paths: Dict[str, Any] = {}

    for rule in app.url_map.iter_rules():
        # Exclude static and swagger-internal endpoints
        if any(x in rule.rule for x in ("static", "apidocs", "apispec", "flasgger", "oauth2")):
            continue

        # Convert Flask parameter syntax <param> or <type:param> to Swagger {param}
        swagger_path = re.sub(r"<(?:[^:]+:)?([^>]+)>", r"{\1}", rule.rule)
        path_item = paths.setdefault(swagger_path, {})

        view_func = app.view_functions.get(rule.endpoint)
        doc = (view_func.__doc__ or "").strip() if view_func else ""
        summary = doc.split("\n")[0] if doc else rule.endpoint

        # Extract path parameters
        path_params = re.findall(r"<(?:[^:]+:)?([^>]+)>", rule.rule)
        parameters = [
            {
                "name": p,
                "in": "path",
                "required": True,
                "type": "string",
            }
            for p in path_params
        ]

        # Determine tag from URL: /api/simulation/... -> Simulation
        parts = rule.rule.strip("/").split("/")
        tag = parts[1].capitalize() if len(parts) > 1 and parts[0] == "api" else "General"
        if len(parts) > 2 and parts[1] == "graph" and parts[2] == "project":
            tag = "Project"

        for method in rule.methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            m = method.lower()
            op: Dict[str, Any] = {
                "tags": [tag],
                "summary": summary,
                "description": doc,
                "responses": {
                    "200": {"description": "Successful operation"},
                },
            }
            if parameters:
                op["parameters"] = parameters
            path_item[m] = op

    return paths


def init_swagger(app: Flask) -> Swagger:
    """Initialize Swagger UI with all registered routes."""
    paths = _generate_swagger_paths(app)
    template = {
        "swagger": "2.0",
        "info": {
            "title": "Agora SDLC Simulation Platform API",
            "description": "Interactive API documentation for Agora Requirements Engineering Multi-Agent Platform.",
            "version": "1.0.0",
        },
        "basePath": "/",
        "schemes": ["http", "https"],
        "paths": paths,
    }

    swagger_config = {
        "headers": [],
        "specs": [
            {
                "endpoint": "apispec_1",
                "route": "/apispec_1.json",
                "rule_filter": lambda rule: True,
                "model_filter": lambda tag: True,
            }
        ],
        "static_url_path": "/flasgger_static",
        "swagger_ui": True,
        "specs_route": "/apidocs/",
    }

    return Swagger(app, template=template, config=swagger_config)

