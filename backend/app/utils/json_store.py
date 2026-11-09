"""JSON file helpers shared by the file-based model managers."""

import json
import logging
import os
import time
import uuid
from datetime import datetime
from typing import Any, Optional

logger = logging.getLogger(__name__)

_LOCK_RETRIES = 10
_LOCK_BACKOFF_SECONDS = 0.02


def _set_aside_corrupt(path: str, error: ValueError) -> None:
    """Move a malformed file out of the way so the next write cannot overwrite what is left of it."""
    target = f"{path}.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
    try:
        os.replace(path, target)
        logger.error("Malformed JSON in %s (%s); moved to %s", path, error, target)
    except OSError as move_error:
        logger.error("Malformed JSON in %s (%s); could not move it aside: %s", path, error, move_error)


def read_json(path: str) -> Optional[Any]:
    """Load a JSON file, or None when it is missing or unreadable.

    Writes are atomic, so a malformed file is really corrupt: it is renamed to ``<path>.corrupt-<time>``
    and None is returned, which lets callers start fresh without destroying the old data.
    """
    for attempt in range(_LOCK_RETRIES):
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:
            time.sleep(_LOCK_BACKOFF_SECONDS * (attempt + 1))
        except ValueError as error:
            _set_aside_corrupt(path, error)
            return None
        except OSError:
            return None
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
    for attempt in range(_LOCK_RETRIES):
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError:
            if attempt == _LOCK_RETRIES - 1:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise
            time.sleep(_LOCK_BACKOFF_SECONDS * (attempt + 1))
