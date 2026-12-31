"""Frozen types and limits of software jobs."""

from dataclasses import dataclass

MAX_COMPUTERS = 50
MAX_CHANGES = 20
MAX_JOBS = 500  # computers x packages of one batch
MAX_WAITING_PER_OPERATOR = 1000
MAX_WAIT_HOURS = 12  # a job that waited longer never starts; a command that starts just before is valid for 30 minutes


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
    "MAX_WAIT_HOURS",
    "CreateSoftwareBatchInput",
    "SoftwareChange",
]
