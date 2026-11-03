"""Tests for the in-memory task manager: task lifecycle and expiry of finished tasks."""

import pytest

from app.models.task_model import TaskManager, TaskStatus


def test_new_task_is_pending_and_active():
    manager = TaskManager()
    task = manager.create("graph_build")

    assert task.status == TaskStatus.PENDING
    assert manager.is_active(task.task_id) is True


@pytest.mark.parametrize("given, stored", [(-5, 0), (40, 40), (140, 100)])
def test_progress_stays_between_zero_and_one_hundred(given, stored):
    manager = TaskManager()
    task = manager.create("graph_build")

    manager.update(task.task_id, progress=given)

    assert manager.get(task.task_id).progress == stored


def test_complete_records_the_result_and_ends_the_task():
    manager = TaskManager()
    task = manager.create("graph_build")

    manager.complete(task.task_id, {"graph_id": "agora_graph"})

    finished = manager.get(task.task_id)
    assert finished.status == TaskStatus.COMPLETED and finished.progress == 100
    assert finished.result == {"graph_id": "agora_graph"}
    assert manager.is_active(task.task_id) is False


def test_fail_records_the_error_and_ends_the_task():
    manager = TaskManager()
    task = manager.create("graph_build")

    manager.fail(task.task_id, "Zep is down")

    finished = manager.get(task.task_id)
    assert finished.status == TaskStatus.FAILED and finished.error == "Zep is down"
    assert manager.is_active(task.task_id) is False


def test_updating_an_unknown_task_does_nothing():
    manager = TaskManager()

    manager.update("task_000000000000", progress=50)

    assert manager.get("task_000000000000") is None


@pytest.mark.parametrize("task_id", [None, "", "task_000000000000"])
def test_a_missing_task_is_not_active(task_id):
    assert TaskManager().is_active(task_id) is False


@pytest.mark.parametrize("finish", ["complete", "fail"])
def test_finished_tasks_expire_when_the_next_task_is_created(finish):
    manager = TaskManager(ttl_seconds=0)
    done = manager.create("graph_build")
    if finish == "complete":
        manager.complete(done.task_id, {})
    else:
        manager.fail(done.task_id, "failed")

    manager.create("graph_build")

    assert manager.get(done.task_id) is None


def test_active_tasks_never_expire():
    manager = TaskManager(ttl_seconds=0)
    active = manager.create("graph_build")
    manager.update(active.task_id, status=TaskStatus.PROCESSING)

    manager.create("graph_build")

    assert manager.is_active(active.task_id) is True


def test_finished_tasks_stay_readable_within_the_ttl():
    manager = TaskManager(ttl_seconds=3600)
    done = manager.create("graph_build")
    manager.complete(done.task_id, {})

    manager.create("graph_build")

    assert manager.get(done.task_id) is not None
