"""Project model and persistence helpers."""

import json
import sqlite3
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.database import execute, fetch_one


@dataclass
class Project:
    """A project created from a brief and optional uploaded documents."""

    name: str
    description: str = ""
    status: str = "created"
    file_names: List[str] = field(default_factory=list)
    project_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-friendly dict (API response shape)."""
        return asdict(self)

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Project":
        """Build a Project from a database row."""
        return cls(
            project_id=row["project_id"],
            name=row["name"],
            description=row["description"],
            status=row["status"],
            created_at=row["created_at"],
            file_names=json.loads(row["file_names"] or "[]"),
        )

    def save(self) -> "Project":
        """Insert this project into the database."""
        execute(
            """
            INSERT INTO projects
                (project_id, name, description, status, created_at, file_names)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                self.project_id,
                self.name,
                self.description,
                self.status,
                self.created_at,
                json.dumps(self.file_names),
            ),
        )
        return self

    @staticmethod
    def get(project_id: str) -> Optional["Project"]:
        """Fetch a project by id, or None if it does not exist."""
        row = fetch_one(
            "SELECT * FROM projects WHERE project_id = ?", (project_id,)
        )
        return Project.from_row(row) if row else None
