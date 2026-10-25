"""File-based commands from the server to a meeting process whose environment stays open after the meeting."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import os
import time
import uuid
from typing import Any, Dict, Optional

from app.services.meeting.run_state import RunStore
from app.utils.json_store import read_json, write_json_atomic
from app.utils.timestamps import utc_now_iso


class CommandType(str, Enum):
    """Commands the open meeting environment accepts."""

    CLOSE_ENV = "close_env"


class CommandStatus(str, Enum):
    """Outcome of a command."""

    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Command:
    """One command, stored as ipc_commands/<command_id>.json."""

    command_id: str
    command_type: str
    args: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)


@dataclass
class CommandResponse:
    """Answer to a command, stored as ipc_responses/<command_id>.json."""

    command_id: str
    status: CommandStatus
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        data = asdict(self)
        data["status"] = self.status.value
        return data


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


class CommandClient:
    """Server side: queues a command for the meeting process and waits for its answer."""

    def __init__(self, store: RunStore) -> None:
        self.store = store

    def send(
        self,
        command_type: CommandType,
        args: Optional[Dict[str, Any]] = None,
        timeout: float = 30.0,
        poll_interval: float = 0.5,
    ) -> CommandResponse:
        """Queue a command and return its response; raises TimeoutError when none arrives within timeout seconds."""
        os.makedirs(self.store.commands_dir, exist_ok=True)
        # Ids sort in sending order, so the process answers commands oldest first.
        command = Command(f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}", command_type.value, dict(args or {}))
        write_json_atomic(os.path.join(self.store.commands_dir, f"{command.command_id}.json"), asdict(command))
        response_path = os.path.join(self.store.responses_dir, f"{command.command_id}.json")
        deadline = time.monotonic() + timeout
        while True:
            data = read_json(response_path)
            if isinstance(data, dict):
                _remove(response_path)
                try:
                    status = CommandStatus(data.get("status"))
                except ValueError:
                    status = CommandStatus.FAILED
                return CommandResponse(
                    command.command_id, status, data.get("result"), data.get("error"), data.get("timestamp") or utc_now_iso()
                )
            if time.monotonic() >= deadline:
                raise TimeoutError(f"No response to {command_type.value} within {timeout}s")
            time.sleep(poll_interval)


class CommandServer:
    """Meeting-process side: takes pending commands oldest first and answers them."""

    def __init__(self, store: RunStore) -> None:
        self.store = store

    def poll(self) -> Optional[Command]:
        """Oldest pending command, taken off the queue, or None."""
        if not os.path.isdir(self.store.commands_dir):
            return None
        for name in sorted(n for n in os.listdir(self.store.commands_dir) if n.endswith(".json")):
            path = os.path.join(self.store.commands_dir, name)
            data = read_json(path)
            _remove(path)
            if isinstance(data, dict):
                # The file name is the id the client waits on.
                return Command(name[: -len(".json")], str(data.get("command_type")), data.get("args") or {},
                               data.get("timestamp") or utc_now_iso())
        return None

    def respond(
        self,
        command: Command,
        status: CommandStatus,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> None:
        """Write the response the client of this command is waiting for."""
        os.makedirs(self.store.responses_dir, exist_ok=True)
        response = CommandResponse(command.command_id, status, result, error)
        write_json_atomic(os.path.join(self.store.responses_dir, f"{command.command_id}.json"), response.to_dict())
