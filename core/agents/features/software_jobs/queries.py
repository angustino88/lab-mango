"""Read-side selectors of software jobs."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import models
from django.db.models import BooleanField, Case, Count, ExpressionWrapper, Q, QuerySet, Value, When
from django.db.models.functions import Lower

from core.agents.features.commands.public import BookingInProgress
from core.agents.models import (
    OPEN_COMMAND_STATUSES,
    AgentCommandStatus,
    AgentIdentity,
    SoftwareBatch,
    SoftwareJob,
    SoftwareJobAction,
    SoftwareJobStatus,
)
from core.agents.queries import AgentHealth, agent_health, is_service_online
from core.labs.features.bench_bookings.public import computers_in_use

from .exceptions import SoftwareBatchNotFound, SoftwareJobNotFound


class SoftwareJobState(models.TextChoices):
    """How a job goes, from its own status and that of its command; never persisted."""

    WAITING = "waiting", "Waiting"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    NOT_COMPLETED = "not_completed", "Not completed"


class SoftwareJobWaitReason(models.TextChoices):
    """What a waiting job waits for, read when it is shown; never persisted."""

    COMPUTER_OFFLINE = "computer_offline", "The computer is offline"
    SERVICE_STOPPED = "service_stopped", "The Lab Mango service on the computer is not running"
    COMPUTER_IN_USE = "computer_in_use", "The computer is in use"


# The computer never collected the command: it went offline, or a booking began. A command only runs after the agent
# acknowledged it, and one that ended this way cannot be acknowledged any more. So the job gets its place in the queue
# again (``application``) and is shown as waiting until then.
NEVER_COLLECTED = Q(command__status=AgentCommandStatus.EXPIRED) | Q(
    command__status=AgentCommandStatus.CANCELLED, command__result_code=BookingInProgress.code
)


# ``result_code`` of a job whose rule was paused, ended or replaced before its turn came.
RULE_CHANGED = "rule_changed"
_NOT_BEGUN = (
    AgentCommandStatus.QUEUED,
    AgentCommandStatus.DISPATCHED,
    AgentCommandStatus.EXPIRED,
    AgentCommandStatus.CANCELLED,
)


def _state() -> Case:
    return Case(
        When(Q(status=SoftwareJobStatus.WAITING) | NEVER_COLLECTED, then=Value(SoftwareJobState.WAITING.value)),
        When(command__status__in=OPEN_COMMAND_STATUSES, then=Value(SoftwareJobState.RUNNING.value)),
        When(command__status=AgentCommandStatus.SUCCEEDED, then=Value(SoftwareJobState.SUCCEEDED.value)),
        default=Value(SoftwareJobState.NOT_COMPLETED.value),
        output_field=models.CharField(),
    )


def list_software_jobs(
    *, state: str = "", batch_id: UUID | None = None, agent_id: int | None = None
) -> QuerySet[SoftwareJob]:
    """Jobs of all computers, the newest request first and in running order within it. Two queries per page.

    The command's ``result`` is not read; ``is_result_stored`` says whether its detail has one.
    """
    jobs = SoftwareJob.objects.annotate(state=_state())
    if state:
        jobs = jobs.filter(state=state)
    if batch_id is not None:
        jobs = jobs.filter(batch_id=batch_id)
    if agent_id is not None:
        jobs = jobs.filter(agent_id=agent_id)
    return (
        jobs.select_related("batch__created_by", "cancelled_by", "agent__equipment", "command")
        .defer("command__result", "command__envelope", "command__params")
        .annotate(
            is_result_stored=ExpressionWrapper(Q(command__result__isnull=False), output_field=BooleanField()),
        )
        .order_by("-created_at", "batch_id", "agent_id", "position")
    )


class JobPages:
    """A list of jobs for the paginator. Each job it gives out carries ``waits_for``; one more query for that."""

    ordered = True

    def __init__(self, jobs: QuerySet[SoftwareJob]) -> None:
        self._jobs = jobs

    def count(self) -> int:
        return self._jobs.count()

    def __getitem__(self, page: slice) -> list[Any]:
        jobs: list[Any] = list(self._jobs[page])
        waiting = [job for job in jobs if job.state == SoftwareJobState.WAITING]
        in_use = (
            computers_in_use(computing_ids={job.agent.equipment_id for job in waiting}) if waiting else frozenset()
        )
        for job in jobs:
            job.waits_for = None
        for job in waiting:
            job.waits_for = away(job.agent)
            if not job.waits_for and job.agent.equipment_id in in_use:
                job.waits_for = SoftwareJobWaitReason.COMPUTER_IN_USE
        return jobs


def away(agent: AgentIdentity, *, now: datetime | None = None) -> str | None:
    """Why this computer cannot collect a command now; ``None`` when it can."""
    if is_service_online(agent, now=now):
        return None
    is_offline = agent_health(agent, now=now) in (None, AgentHealth.OFFLINE)
    return SoftwareJobWaitReason.COMPUTER_OFFLINE if is_offline else SoftwareJobWaitReason.SERVICE_STOPPED


def get_software_job(job_id: UUID) -> SoftwareJob:
    jobs = JobPages(list_software_jobs().filter(pk=job_id))[:1]
    if not jobs:
        raise SoftwareJobNotFound()
    return jobs[0]


def latest_rule_jobs(rule_ids: Collection[UUID]) -> dict[tuple[UUID, int], Any]:
    """The last job each of these rules made for each computer, with its ``state``. One query."""
    jobs = (
        SoftwareJob.objects.filter(batch__rule_id__in=rule_ids)
        .annotate(state=_state())
        .select_related("batch", "command", "cancelled_by")
        .defer("command__result", "command__envelope", "command__params")
        .order_by("batch__rule_id", "agent_id", "-created_at")
        .distinct("batch__rule_id", "agent_id")
    )
    return {(job.batch.rule_id, job.agent_id): job for job in jobs}


def open_package_jobs(names: Collection[str]) -> dict[tuple[int, str], str]:
    """Computers with an open job for one of these packages (lowercase), whoever asked: its state. One query."""
    jobs = SoftwareJob.objects.annotate(state=_state(), package_key=Lower("package_name")).filter(
        Q(status=SoftwareJobStatus.WAITING) | Q(command__status__in=OPEN_COMMAND_STATUSES) | NEVER_COLLECTED,
        package_key__in=names,
    )
    # Running after waiting, so that it is the one that counts.
    return {
        (agent_id, key): state
        for agent_id, key, state in jobs.order_by("-state").values_list("agent_id", "package_key", "state")
    }


def begun_installs(
    *, agent_ids: Collection[int], names: Collection[str], versions: Collection[str]
) -> dict[tuple[int, str, str], list[datetime | None]]:
    """Every time one of these computers began to install one of these packages (lowercase) in one of these versions,
    whoever asked: when it succeeded, or ``None``. One query."""
    jobs = (
        SoftwareJob.objects.annotate(package_key=Lower("package_name"))
        .filter(
            agent_id__in=agent_ids,
            package_key__in=names,
            version__in=versions,
            action=SoftwareJobAction.INSTALL_SOFTWARE,
            command__isnull=False,
        )
        .exclude(command__status__in=_NOT_BEGUN)
        .order_by()
        .values_list("agent_id", "package_key", "version", "command__status", "command__completed_at")
    )
    found: dict[tuple[int, str, str], list[datetime | None]] = {}
    for agent_id, key, version, status, completed_at in jobs:
        ended = completed_at if status == AgentCommandStatus.SUCCEEDED else None
        found.setdefault((agent_id, key, version), []).append(ended)
    return found


def job_ended_at(job: SoftwareJob) -> datetime:
    """When a job that has ended did so."""
    ended = job.command.completed_at if job.command else job.completed_at
    return ended or job.created_at


def get_software_batch(batch_id: UUID) -> SoftwareBatch:
    """One batch with ``job_counts``: how many jobs are in each state."""
    batch = SoftwareBatch.objects.select_related("created_by").filter(pk=batch_id).first()
    if batch is None:
        raise SoftwareBatchNotFound()
    found = SoftwareJob.objects.filter(batch=batch).annotate(state=_state()).order_by().values_list("state")
    counts = dict(found.annotate(number=Count("pk")))
    batch.job_counts = {state: counts.get(state, 0) for state in SoftwareJobState.values}  # type: ignore[attr-defined]
    return batch


__all__ = [
    "NEVER_COLLECTED",
    "RULE_CHANGED",
    "JobPages",
    "SoftwareJobState",
    "SoftwareJobWaitReason",
    "away",
    "begun_installs",
    "get_software_batch",
    "get_software_job",
    "job_ended_at",
    "latest_rule_jobs",
    "list_software_jobs",
    "open_package_jobs",
]
