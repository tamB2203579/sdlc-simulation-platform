"""In-memory background task registry and models."""

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional


class TaskStatus(str, Enum):
    """Lifecycle status of a background task."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Task:
    """Tracked background task entity."""

    task_id: str
    task_type: str
    status: TaskStatus = TaskStatus.PENDING
    progress: int = 0
    message: str = ""
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    progress_detail: Optional[Dict[str, Any]] = None
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary response shape."""
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "status": self.status.value,
            "progress": self.progress,
            "message": self.message,
            "result": self.result,
            "error": self.error,
            "progress_detail": self.progress_detail,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TaskManager:
    """Thread-safe in-memory task registry keyed by task ID."""

    def __init__(self) -> None:
        self._tasks: Dict[str, Task] = {}
        self._lock = threading.Lock()

    def create(self, task_type: str) -> Task:
        """Create and register a new pending task."""
        task = Task(task_id=f"task_{uuid.uuid4().hex[:12]}", task_type=task_type)
        with self._lock:
            self._tasks[task.task_id] = task
        return task

    def update(
        self,
        task_id: str,
        *,
        status: Optional[TaskStatus] = None,
        progress: Optional[int] = None,
        message: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        progress_detail: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Update task fields in place."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            if status is not None:
                task.status = status
            if progress is not None:
                task.progress = max(0, min(100, progress))
            if message is not None:
                task.message = message
            if result is not None:
                task.result = result
            if error is not None:
                task.error = error
            if progress_detail is not None:
                task.progress_detail = progress_detail
            task.updated_at = datetime.now(timezone.utc).isoformat()

    def complete(self, task_id: str, result: Dict[str, Any]) -> None:
        """Mark task as completed with result."""
        self.update(
            task_id,
            status=TaskStatus.COMPLETED,
            progress=100,
            result=result,
            message="Completed",
        )

    def fail(self, task_id: str, error: str) -> None:
        """Mark task as failed with error message."""
        self.update(task_id, status=TaskStatus.FAILED, error=error, message="Failed")

    def get(self, task_id: str) -> Optional[Task]:
        """Get task by ID, or None if not found."""
        with self._lock:
            return self._tasks.get(task_id)


task_manager = TaskManager()
