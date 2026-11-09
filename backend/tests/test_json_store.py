"""Tests for the JSON file helpers, including retries while another process holds the file."""

import builtins
import os

import pytest

from app.utils import json_store
from app.utils.json_store import read_json, write_json_atomic


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr(json_store.time, "sleep", lambda seconds: None)


def test_written_data_reads_back_with_unicode_intact(tmp_path):
    path = str(tmp_path / "data.json")

    write_json_atomic(path, {"title": "Đặt sân cầu lông", "rounds": [1, 2]})

    assert read_json(path) == {"title": "Đặt sân cầu lông", "rounds": [1, 2]}
    assert "Đặt sân" in open(path, encoding="utf-8").read()


def test_writing_leaves_no_temp_file(tmp_path):
    write_json_atomic(str(tmp_path / "data.json"), {"a": 1})

    assert os.listdir(tmp_path) == ["data.json"]


def test_writing_replaces_the_previous_content(tmp_path):
    path = str(tmp_path / "data.json")
    write_json_atomic(path, {"version": 1})

    write_json_atomic(path, {"version": 2})

    assert read_json(path) == {"version": 2}


def test_reading_a_missing_file_gives_none(tmp_path):
    assert read_json(str(tmp_path / "missing.json")) is None


def test_reading_malformed_json_gives_none_and_sets_the_file_aside(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")

    assert read_json(str(path)) is None
    # The next write starts fresh and the damaged content survives for manual repair.
    write_json_atomic(str(path), {"fresh": True})
    corrupt = [name for name in os.listdir(tmp_path) if name.startswith("broken.json.corrupt-")]
    assert len(corrupt) == 1 and (tmp_path / corrupt[0]).read_text(encoding="utf-8") == "{not json"


def test_reading_retries_while_the_file_is_locked(tmp_path, monkeypatch):
    path = str(tmp_path / "data.json")
    write_json_atomic(path, {"a": 1})
    real_open = builtins.open
    attempts = []

    def locked_twice(*args, **kwargs):
        attempts.append(1)
        if len(attempts) <= 2:
            raise PermissionError("locked")
        return real_open(*args, **kwargs)

    monkeypatch.setattr(builtins, "open", locked_twice)

    assert read_json(path) == {"a": 1}
    assert len(attempts) == 3


def test_reading_gives_up_on_a_file_that_stays_locked(tmp_path, monkeypatch):
    path = str(tmp_path / "data.json")
    write_json_atomic(path, {"a": 1})

    def always_locked(*args, **kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr(builtins, "open", always_locked)

    assert read_json(path) is None


def test_writing_retries_while_the_target_is_locked(tmp_path, monkeypatch):
    path = str(tmp_path / "data.json")
    real_replace = os.replace
    attempts = []

    def locked_once(source, target):
        attempts.append(1)
        if len(attempts) == 1:
            raise PermissionError("locked")
        real_replace(source, target)

    monkeypatch.setattr(json_store.os, "replace", locked_once)

    write_json_atomic(path, {"a": 1})

    assert read_json(path) == {"a": 1}
    assert len(attempts) == 2


def test_a_failed_write_keeps_the_old_file_and_removes_the_temp_file(tmp_path, monkeypatch):
    path = str(tmp_path / "data.json")
    write_json_atomic(path, {"version": 1})

    def always_locked(source, target):
        raise PermissionError("locked")

    monkeypatch.setattr(json_store.os, "replace", always_locked)

    with pytest.raises(PermissionError):
        write_json_atomic(path, {"version": 2})

    assert read_json(path) == {"version": 1}
    assert os.listdir(tmp_path) == ["data.json"]
