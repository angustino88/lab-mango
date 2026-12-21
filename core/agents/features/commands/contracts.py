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


@dataclass(frozen=True, slots=True)
class QueueCommandInput:
    """One typed action for one agent. Parameters a given action does not take must stay ``None``."""

    agent_id: int
    action: str
    delay_seconds: int | None = None
    notify_message: str | None = None
    lines: int | None = None
    ttl_seconds: int = DEFAULT_TTL_SECONDS
    override_active_session: bool = False
    reason: str = ""


@dataclass(frozen=True, slots=True)
class CommandReportInput:
    command_id: UUID
    status: str
    boot_time: datetime | None = None
    result_code: str = ""
    detail: str = ""
    result: dict[str, Any] | None = None
