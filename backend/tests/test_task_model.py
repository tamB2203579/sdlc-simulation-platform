"""Unit tests for Task, TaskStatus, and TaskManager in app.models.task_model."""

import pytest
from app.models.task_model import (
    Task,
    TaskManager,
    TaskStatus,
    _TaskManager,
    task_manager,
)


def test_task_model_serialization():
    task = Task(
        task_id="task_test123",
        task_type="graph_build",
        status=TaskStatus.PROCESSING,
        progress=45,
        message="Building nodes...",
    )
    d = task.to_dict()
    assert d["task_id"] == "task_test123"
    assert d["task_type"] == "graph_build"
    assert d["status"] == "processing"
    assert d["progress"] == 45
    assert d["message"] == "Building nodes..."
    assert d["error"] is None
    assert "created_at" in d
    assert "updated_at" in d


def test_task_manager_lifecycle():
    manager = TaskManager()
    task = manager.create("ontology_generation")
    assert task.task_id.startswith("task_")
    assert task.task_type == "ontology_generation"
    assert task.status == TaskStatus.PENDING
    assert task.progress == 0

    # Test update
    manager.update(task.task_id, progress=50, message="Halfway done")
    fetched = manager.get(task.task_id)
    assert fetched is not None
    assert fetched.progress == 50
    assert fetched.message == "Halfway done"

    # Test complete
    manager.complete(task.task_id, result={"nodes": 10})
    completed = manager.get(task.task_id)
    assert completed is not None
    assert completed.status == TaskStatus.COMPLETED
    assert completed.progress == 100
    assert completed.result == {"nodes": 10}

    # Test fail
    failed_task = manager.create("fail_test")
    manager.fail(failed_task.task_id, error="Something went wrong")
    f_task = manager.get(failed_task.task_id)
    assert f_task is not None
    assert f_task.status == TaskStatus.FAILED
    assert f_task.error == "Something went wrong"


def test_task_manager_singleton_and_alias():
    assert isinstance(task_manager, TaskManager)
    assert _TaskManager is TaskManager
