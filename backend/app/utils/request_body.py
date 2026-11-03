"""Helpers for reading request bodies in API routes."""

from typing import Any, Dict

from flask import request


def json_object_body() -> Dict[str, Any]:
    """The request's JSON body when it is an object, else an empty dict."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}
