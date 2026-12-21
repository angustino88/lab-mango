"""Frozen inputs for agent commands."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

DEFAULT_DELAY_SECONDS = 30
MIN_DELAY_SECONDS = 10
MAX_DELAY_SECONDS = 600
DEFAULT_TTL_SECONDS = 300
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 1800
MAX_NOTIFY_MESSAGE = 200
MAX_RESULT_DETAIL = 1024


@dataclass(frozen=True, slots=True)
class QueueRestartInput:
    agent_id: int
    delay_seconds: int = DEFAULT_DELAY_SECONDS
    notify_message: str = ""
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
