"""JSON file helpers shared by the file-based model managers."""

import json
import os
import uuid
from typing import Any, Optional


def read_json(path: str) -> Optional[Any]:
    """Load a JSON file, or None when it is missing, unreadable or malformed."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json_atomic(path: str, data: Any) -> None:
    """Write JSON through a temp file + rename so readers never see a partial file.

    The parent directory must already exist.
    """
    tmp_path = f"{path}.tmp_{uuid.uuid4().hex[:6]}"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)
