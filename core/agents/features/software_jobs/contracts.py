"""Frozen types and limits of software jobs."""

from dataclasses import dataclass

MAX_COMPUTERS = 50
MAX_CHANGES = 20
MAX_JOBS = 500  # computers x packages of one batch
MAX_WAITING_PER_OPERATOR = 1000
MAX_RULE_JOBS_AT_ONCE = 20  # computers one rule changes at the same time, so that not all download together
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


__all__ = [
    "MAX_CHANGES",
    "MAX_COMPUTERS",
    "MAX_JOBS",
    "MAX_WAITING_PER_OPERATOR",
    "MAX_RULE_JOBS_AT_ONCE",
    "MAX_WAIT_DAYS",
    "CreateSoftwareBatchInput",
    "SoftwareChange",
]
