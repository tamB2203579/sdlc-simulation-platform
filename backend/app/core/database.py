"""SQLite persistence layer.

Provides a tiny connection helper plus schema initialization. Stores local
project configuration and session state (SRS §2.5, "Relational database").
"""

import os
import sqlite3
from typing import Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

# backend/ root = two levels up from app/core/
_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
_DATA_DIR = os.path.join(_BACKEND_ROOT, "data")
DATABASE_PATH = os.path.join(_DATA_DIR, "agora.db")


def get_connection() -> sqlite3.Connection:
    """Open a SQLite connection with row access by column name."""
    os.makedirs(_DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create database tables if they do not already exist."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                project_id  TEXT PRIMARY KEY,
                name        TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status      TEXT NOT NULL DEFAULT 'created',
                created_at  TEXT NOT NULL,
                file_names  TEXT NOT NULL DEFAULT '[]'
            )
            """
        )
        conn.commit()
    logger.info("SQLite initialized at %s", DATABASE_PATH)


def fetch_one(query: str, params: tuple = ()) -> Optional[sqlite3.Row]:
    """Run a query and return the first row, or None."""
    with get_connection() as conn:
        cursor = conn.execute(query, params)
        return cursor.fetchone()


def execute(query: str, params: tuple = ()) -> None:
    """Run a write query and commit."""
    with get_connection() as conn:
        conn.execute(query, params)
        conn.commit()
