"""Read-side selectors of software jobs."""

from __future__ import annotations

from uuid import UUID

from django.db import models
from django.db.models import BooleanField, Case, Count, ExpressionWrapper, Q, QuerySet, Value, When

from core.agents.models import (
    OPEN_COMMAND_STATUSES,
    AgentCommandStatus,
    SoftwareBatch,
    SoftwareJob,
    SoftwareJobStatus,
)

from .exceptions import SoftwareBatchNotFound, SoftwareJobNotFound


class SoftwareJobState(models.TextChoices):
    """How a job goes, from its own status and that of its command; never persisted."""

    WAITING = "waiting", "Waiting"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    NOT_COMPLETED = "not_completed", "Not completed"


def _state(prefix: str = "") -> Case:
    return Case(
        When(**{f"{prefix}status": SoftwareJobStatus.WAITING}, then=Value(SoftwareJobState.WAITING.value)),
        When(**{f"{prefix}command__status__in": OPEN_COMMAND_STATUSES}, then=Value(SoftwareJobState.RUNNING.value)),
        When(
            **{f"{prefix}command__status": AgentCommandStatus.SUCCEEDED},
            then=Value(SoftwareJobState.SUCCEEDED.value),
        ),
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


def get_software_job(job_id: UUID) -> SoftwareJob:
    job = list_software_jobs().filter(pk=job_id).first()
    if job is None:
        raise SoftwareJobNotFound()
    return job


def get_software_batch(batch_id: UUID) -> SoftwareBatch:
    """One batch with ``job_counts``: how many jobs are in each state."""
    batch = SoftwareBatch.objects.select_related("created_by").filter(pk=batch_id).first()
    if batch is None:
        raise SoftwareBatchNotFound()
    found = SoftwareJob.objects.filter(batch=batch).annotate(state=_state()).order_by().values_list("state")
    counts = dict(found.annotate(number=Count("pk")))
    batch.job_counts = {state: counts.get(state, 0) for state in SoftwareJobState.values}  # type: ignore[attr-defined]
    return batch


__all__ = ["SoftwareJobState", "get_software_batch", "get_software_job", "list_software_jobs"]
