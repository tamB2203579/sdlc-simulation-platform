"""Tests for the command loop that keeps a finished meeting's environment open."""

import asyncio
from types import SimpleNamespace

import pytest

from app.services.meeting import engine
from app.services.meeting.engine import MeetingRun
from app.services.meeting.ipc import Command, CommandStatus, CommandType
from app.services.meeting.run_state import RunStore

IDLE_LIMIT = 100.0


class _Script:
    """A command server driven by a list of (clock time, command or None) polls."""

    def __init__(self, polls):
        self.polls = list(polls)
        self.now = 0.0
        self.responses = []

    def monotonic(self):
        return self.now

    def poll(self):
        self.now, command = self.polls.pop(0)
        return command

    def respond(self, command, status, result=None, error=None):
        self.responses.append((command.command_type, status))


def _command(command_type):
    return Command(command_id="cmd", command_type=command_type)


@pytest.fixture
def store(tmp_path):
    return RunStore(str(tmp_path))


def _serve(store, monkeypatch, polls):
    script = _Script(polls)
    monkeypatch.setattr(engine, "ENV_IDLE_TIMEOUT_SECONDS", IDLE_LIMIT)
    monkeypatch.setattr(engine, "COMMAND_POLL_SECONDS", 0)
    monkeypatch.setattr(engine, "CommandServer", lambda _store: script)
    monkeypatch.setattr(engine, "time", SimpleNamespace(monotonic=script.monotonic))
    asyncio.run(asyncio.wait_for(MeetingRun("sim_000000000000", 1, store=store)._serve_commands(), timeout=5))
    return script


def _events(store):
    return [event["event"] for event in store.read_events()]


def test_the_environment_closes_after_the_idle_limit(store, monkeypatch):
    script = _serve(store, monkeypatch, [(50.0, None), (100.0, None)])

    assert script.polls == []
    assert "env_idle_timeout" in _events(store)
    assert store.env_status()["status"] == "stopped"


def test_the_environment_stays_open_before_the_idle_limit(store, monkeypatch):
    script = _serve(store, monkeypatch, [(99.0, None), (99.5, None), (100.0, None)])

    assert script.polls == []
    assert _events(store).count("env_idle_timeout") == 1


def test_every_command_restarts_the_idle_limit(store, monkeypatch):
    unknown = _command("interview")
    script = _serve(store, monkeypatch, [(90.0, unknown), (150.0, None), (189.0, None), (190.0, None)])

    assert script.polls == []
    assert "env_idle_timeout" in _events(store)


def test_close_env_ends_the_loop_without_an_idle_timeout(store, monkeypatch):
    script = _serve(store, monkeypatch, [(10.0, _command(CommandType.CLOSE_ENV.value)), (20.0, None)])

    assert script.responses == [(CommandType.CLOSE_ENV.value, CommandStatus.COMPLETED)]
    assert len(script.polls) == 1
    assert "env_idle_timeout" not in _events(store)
    assert store.env_status()["status"] == "stopped"


def test_an_unknown_command_fails_but_keeps_the_environment_open(store, monkeypatch):
    script = _serve(store, monkeypatch, [(1.0, _command("interview")), (2.0, _command(CommandType.CLOSE_ENV.value))])

    assert script.responses == [("interview", CommandStatus.FAILED), (CommandType.CLOSE_ENV.value, CommandStatus.COMPLETED)]


def test_a_stop_request_ends_the_loop_at_once(store, monkeypatch):
    store.request_stop()

    script = _serve(store, monkeypatch, [(1.0, None)])

    assert len(script.polls) == 1
    assert "env_idle_timeout" not in _events(store)
    assert store.env_status()["status"] == "stopped"
