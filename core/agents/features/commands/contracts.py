"""Frozen inputs for agent commands."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

DEFAULT_DELAY_SECONDS = 30
MIN_DELAY_SECONDS = 10
MAX_DELAY_SECONDS = 600
DEFAULT_TTL_SECONDS = 300
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 1800
MAX_NOTIFY_MESSAGE = 200
MAX_RESULT_DETAIL = 1024
DEFAULT_LOG_LINES = 500
MIN_LOG_LINES = 1
MAX_LOG_LINES = 5000
MAX_REASON = 500
# run_command: one command line, run once by the agent service (SYSTEM) with a timeout (owner decision D13).
SHELLS = ("cmd", "powershell")
DEFAULT_SHELL = "cmd"
MAX_COMMAND_LINE = 8000
DEFAULT_COMMAND_TIMEOUT_SECONDS = 60
MIN_COMMAND_TIMEOUT_SECONDS = 5
MAX_COMMAND_TIMEOUT_SECONDS = 600


@dataclass(frozen=True, slots=True)
class QueueCommandInput:
    """One typed action for one agent. Parameters a given action does not take must stay ``None``."""

    agent_id: int
    action: str
    delay_seconds: int | None = None
    notify_message: str | None = None
    lines: int | None = None
    shell: str | None = None
    command_line: str | None = None
    timeout_seconds: int | None = None
    package_name: str | None = None
    version: str | None = None
    # Never sent by an operator: the server looks the files up in the software catalog.
    files: tuple[dict[str, str], ...] | None = None
    ttl_seconds: int = DEFAULT_TTL_SECONDS
    override_active_session: bool = False
    # Of a software job: the override is only for this booking.
    override_booking_id: int | None = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class CommandReportInput:
    command_id: UUID
    status: str
    boot_time: datetime | None = None
    result_code: str = ""
    detail: str = ""
    result: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class SoftwareChanged:
    """A command that installed or removed a package, and worked."""

    is_removal: bool
    ended_at: datetime
