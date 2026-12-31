"""Frozen types and limits of software jobs."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

MAX_COMPUTERS = 50
MAX_CHANGES = 20
MAX_JOBS = 500  # computers x packages of one batch
MAX_WAITING_PER_OPERATOR = 1000
MAX_RULE_JOBS_AT_ONCE = 20  # computers one rule changes at the same time, so that not all download together
MAX_FAILURES = 1000  # jobs the overview looks at
MAX_WAIT_DAYS = 7  # for a computer that is offline or in use; after that nobody expects the job any more


@dataclass(frozen=True, slots=True)
class SoftwareChange:
    action: str
    package_name: str
    version: str = ""


@dataclass(frozen=True, slots=True)
class CreateSoftwareBatchInput:
    """The same changes for every computer, in this order."""

    agent_ids: tuple[int, ...]
    changes: tuple[SoftwareChange, ...]
    override_active_session: bool = False
    reason: str = ""


@dataclass(frozen=True, slots=True)
class BatchComputer:
    """How one computer of a batch goes."""

    agent: Any
    state: str
    waits_for: str
    booking_ends_at: datetime | None
    completed_at: datetime | None
    jobs: tuple[Any, ...]


@dataclass(frozen=True, slots=True)
class SoftwareFailure:
    """One change that did not work, on some computers."""

    action: str
    package_name: str
    title: str
    version: str
    agent_ids: frozenset[int]
    detail: str  # of the newest one, like the batch
    batch_id: UUID


@dataclass(frozen=True, slots=True)
class BegunInstall:
    is_success: bool
    ended_at: datetime | None  # None: it is still at it


__all__ = [
    "MAX_FAILURES",
    "MAX_CHANGES",
    "MAX_COMPUTERS",
    "MAX_JOBS",
    "MAX_WAITING_PER_OPERATOR",
    "MAX_RULE_JOBS_AT_ONCE",
    "MAX_WAIT_DAYS",
    "BatchComputer",
    "BegunInstall",
    "CreateSoftwareBatchInput",
    "SoftwareChange",
    "SoftwareFailure",
]
