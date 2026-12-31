"""Read-side selectors of software jobs."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import models
from django.db.models import BooleanField, Case, Exists, ExpressionWrapper, Min, OuterRef, Q, QuerySet, Value, When
from django.db.models.functions import Lower

from core.agents.features.commands.public import BookingInProgress, last_software_changes
from core.agents.features.software.public import is_same_version, offered_releases, package_titles, software_reports
from core.agents.models import (
    OPEN_COMMAND_STATUSES,
    AgentCommandStatus,
    AgentIdentity,
    SoftwareBatch,
    SoftwareJob,
    SoftwareJobAction,
    SoftwareJobStatus,
    SoftwarePackage,
)
from core.agents.queries import AgentHealth, agent_health, is_service_online
from core.labs.features.bench_bookings.public import bookings_in_progress

from .contracts import MAX_FAILURES, MAX_JOBS, BatchComputer, BegunInstall, SoftwareFailure
from .exceptions import SoftwareBatchNotFound, SoftwareJobNotFound
from .proof import was_requested


class SoftwareJobState(models.TextChoices):
    """How a job goes, from its own status and that of its command; never persisted."""

    WAITING = "waiting", "Waiting"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    NOT_COMPLETED = "not_completed", "Not completed"


class DeploymentState(models.TextChoices):
    """How a whole batch or one of its computers goes, from the jobs; never persisted. The first that applies, in
    this order."""

    RUNNING = "running", "In progress"
    WAITING = "waiting", "Waiting"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"
    SUCCEEDED = "succeeded", "Succeeded"


class DeploymentOrigin(models.TextChoices):
    OPERATOR = "operator", "People"
    RULE = "rule", "Automatic updates"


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


# Jobs nobody wanted any more, as opposed to those that did not work. Not the ones the signer refused.
_CANCELLED = (
    Q(status=SoftwareJobStatus.CANCELLED)
    | Q(result_code=RULE_CHANGED)
    | Q(command__status=AgentCommandStatus.CANCELLED) & ~Q(command__result_code="refused_at_signing")
)


def _outcome() -> Case:
    """``DeploymentState`` of one job."""
    return Case(
        When(Q(status=SoftwareJobStatus.WAITING) | NEVER_COLLECTED, then=Value(DeploymentState.WAITING.value)),
        When(command__status__in=OPEN_COMMAND_STATUSES, then=Value(DeploymentState.RUNNING.value)),
        When(command__status=AgentCommandStatus.SUCCEEDED, then=Value(DeploymentState.SUCCEEDED.value)),
        When(_CANCELLED, then=Value(DeploymentState.CANCELLED.value)),
        default=Value(DeploymentState.FAILED.value),
        output_field=models.CharField(),
    )


def _worst(outcomes: Collection[str]) -> str:
    return next((state for state in DeploymentState.values if state in outcomes), DeploymentState.SUCCEEDED)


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
        in_use = bookings_in_progress(computing_ids={job.agent.equipment_id for job in waiting}) if waiting else {}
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
) -> dict[tuple[int, str, str], list[BegunInstall]]:
    """Every time one of these computers began to install one of these packages (lowercase) in one of these versions,
    whoever asked. One query."""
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
    found: dict[tuple[int, str, str], list[BegunInstall]] = {}
    for agent_id, key, version, status, completed_at in jobs:
        item = BegunInstall(is_success=status == AgentCommandStatus.SUCCEEDED, ended_at=completed_at)
        found.setdefault((agent_id, key, version), []).append(item)
    return found


def has_begun(job: SoftwareJob) -> bool:
    """Whether the computer took this job, however it ended."""
    return job.command is not None and job.command.status not in _NOT_BEGUN


def job_ended_at(job: SoftwareJob) -> datetime:
    """When a job that has ended did so."""
    ended = job.command.completed_at if job.command else job.completed_at
    return ended or job.created_at


def _failed_jobs() -> QuerySet[SoftwareJob]:
    """Jobs that did not work on a computer that still has its agent, where no newer job asks for the same package.
    Not those of a rule that has ended or was replaced."""
    jobs = SoftwareJob.objects.annotate(outcome=_outcome())
    newer = jobs.exclude(outcome=DeploymentState.CANCELLED).filter(
        agent_id=OuterRef("agent_id"),
        package_name__iexact=OuterRef("package_name"),
        created_at__gt=OuterRef("created_at"),
    )
    return (
        jobs.filter(~Exists(newer), outcome=DeploymentState.FAILED)
        .filter(agent__state=AgentIdentity.State.ACTIVE, batch__rule__ended_at__isnull=True)
        .select_related("batch", "command")
        .defer("command__result", "command__envelope", "command__params")
    )


def _still_failed(jobs: Collection[SoftwareJob]) -> list[SoftwareJob]:
    """Those of ``_failed_jobs`` that were not solved another way since: by a command from the computer's own panel,
    or because the computer reports what the job asked for. Two queries."""
    if not jobs:
        return []
    names = {job.package_name.lower() for job in jobs}
    # Not commands of jobs: a newer job is looked at in ``_failed_jobs``, and an older one that ends later solves nothing.
    changes = last_software_changes(agent_ids={job.agent_id for job in jobs}, names=names, without_jobs=True)
    reports = software_reports(names)

    def is_solved(job: SoftwareJob) -> bool:
        key, ended = job.package_name.lower(), job_ended_at(job)
        change = changes.get((job.agent_id, key))
        if change is not None and change.ended_at > ended:
            return True
        report = reports.get(job.agent_id)
        # A computer whose Chocolatey does not work reports no packages, whatever it has.
        if report is None or not report.is_ready or report.reported_at <= ended:
            return False
        installed = report.versions.get(key, "")
        if job.action == SoftwareJobAction.REMOVE_SOFTWARE:
            return not installed
        return is_same_version(installed, job.version)

    return [job for job in jobs if not is_solved(job)]


def retryable_jobs(batch_ids: Collection[UUID]) -> list[SoftwareJob]:
    """What failed in these batches and can be asked for again: it still fails, somebody asked for it here, and the
    repository still has it. At most four queries."""
    failed = _failed_jobs().filter(batch_id__in=batch_ids)
    jobs = [job for job in _still_failed(list(failed)) if was_requested(job)]
    installs = {(job.package_name, job.version) for job in jobs if job.action == SoftwareJobAction.INSTALL_SOFTWARE}
    offered = offered_releases(installs) if installs else {}
    return [
        job
        for job in jobs
        if job.action == SoftwareJobAction.REMOVE_SOFTWARE
        or (job.package_name.lower(), job.version.lower()) in offered
    ]


def list_software_batches(
    *, states: Collection[str] = (), origin: str = "", search: str = ""
) -> QuerySet[SoftwareBatch]:
    """Requests, the newest first. ``BatchPages`` adds how they go."""
    batches = SoftwareBatch.objects.select_related("created_by")
    if origin:
        batches = batches.filter(rule__isnull=origin == DeploymentOrigin.OPERATOR)
    if search:
        found = SoftwareJob.objects.filter(
            Q(package_name__icontains=search)
            | Q(agent__equipment__name__icontains=search)
            | Q(package_name__in=SoftwarePackage.objects.filter(title__icontains=search).values("name")),
            batch_id=OuterRef("pk"),
        )
        batches = batches.filter(Exists(found))
    if states:
        # One pass over the jobs. Asking for every batch on its own took seconds with a long history.
        order = {state: place for place, state in enumerate(DeploymentState.values)}
        place = Case(
            *(When(outcome=state, then=Value(number)) for state, number in order.items()),
            output_field=models.IntegerField(),
        )
        found = SoftwareJob.objects.order_by().annotate(outcome=_outcome()).values("batch_id")
        found = found.annotate(first=Min(place)).filter(first__in=[order[state] for state in states])
        batches = batches.filter(pk__in=found.values("batch_id"))
    return batches.order_by("-created_at", "-pk")


class BatchPages:
    """A list of batches for the paginator. Each batch it gives out carries ``state``, ``computer_counts`` (computers
    in each ``DeploymentState``), ``computer_count``, ``equipment`` when it is for one computer only, ``changes`` and
    ``can_retry``. Four more queries, and four for what failed."""

    ordered = True

    def __init__(self, batches: QuerySet[SoftwareBatch]) -> None:
        self._batches = batches

    def count(self) -> int:
        return self._batches.count()

    def __getitem__(self, page: slice) -> list[Any]:
        batches: list[Any] = list(self._batches[page])
        ids = [batch.pk for batch in batches]
        outcomes: dict[UUID, dict[int, set[str]]] = {pk: {} for pk in ids}
        changes: dict[UUID, dict[tuple, None]] = {pk: {} for pk in ids}
        jobs = SoftwareJob.objects.filter(batch_id__in=ids).annotate(outcome=_outcome()).order_by("position")
        for batch_id, agent_id, outcome, *change in jobs.values_list(
            "batch_id", "agent_id", "outcome", "action", "package_name", "version"
        ):
            outcomes[batch_id].setdefault(agent_id, set()).add(outcome)
            changes[batch_id].setdefault(tuple(change))
        titles = package_titles({name for found in changes.values() for _, name, _ in found})
        single = {next(iter(found)) for found in outcomes.values() if len(found) == 1}
        agents = AgentIdentity.objects.select_related("equipment").in_bulk(single)
        retryable = {job.batch_id for job in retryable_jobs(ids)}
        for batch in batches:
            computers = {agent_id: _worst(found) for agent_id, found in outcomes[batch.pk].items()}
            counts = Counter(computers.values())
            batch.state = _worst(counts)
            batch.computer_counts = {state: counts.get(state, 0) for state in DeploymentState.values}
            batch.computer_count = len(computers)
            batch.equipment = agents[next(iter(computers))].equipment if len(computers) == 1 else None
            batch.changes = [
                {"action": action, "package_name": name, "title": titles.get(name.lower(), ""), "version": version}
                for action, name, version in changes[batch.pk]
            ]
            batch.can_retry = batch.pk in retryable
        return batches


def get_software_batch(batch_id: UUID) -> Any:
    """One batch with what ``BatchPages`` adds."""
    batches = BatchPages(list_software_batches().filter(pk=batch_id))[:1]
    if not batches:
        raise SoftwareBatchNotFound()
    return batches[0]


def list_batch_computers(batch_id: UUID, *, state: str = "") -> list[BatchComputer]:
    """The computers of one batch by name, each with its jobs in running order. Bounded by the size of a batch."""
    if not SoftwareBatch.objects.filter(pk=batch_id).exists():
        raise SoftwareBatchNotFound()
    jobs = JobPages(list_software_jobs(batch_id=batch_id).annotate(outcome=_outcome()))[:MAX_JOBS]
    found: dict[int, list[Any]] = {}
    for job in jobs:
        found.setdefault(job.agent_id, []).append(job)
    bookings = bookings_in_progress(computing_ids={items[0].agent.equipment_id for items in found.values()})
    computers = []
    for items in found.values():
        agent, worst = items[0].agent, _worst({job.outcome for job in items})
        if state and worst != state:
            continue
        is_open = worst in (DeploymentState.WAITING, DeploymentState.RUNNING)
        booking = bookings.get(agent.equipment_id)
        waiting = [job.waits_for for job in items if job.waits_for]
        computers.append(
            BatchComputer(
                agent=agent,
                state=worst,
                waits_for=waiting[0] if worst == DeploymentState.WAITING and waiting else "",
                booking_ends_at=booking.ends_at if booking else None,
                completed_at=None if is_open else max(map(job_ended_at, items)),
                jobs=tuple(items),
            )
        )
    return sorted(computers, key=lambda item: (item.agent.equipment.name, item.agent.pk))


def recent_failures(*, since: datetime) -> list[SoftwareFailure]:
    """What did not work since then and is not solved, by package and version, the newest first. Four queries."""
    jobs = (
        _failed_jobs()
        .filter(Q(completed_at__gte=since) | Q(command__completed_at__gte=since))
        .order_by("-created_at", "pk")
    )
    found: dict[tuple[str, str, str], list[SoftwareJob]] = {}
    for job in _still_failed(jobs[:MAX_FAILURES]):
        found.setdefault((job.action, job.package_name.lower(), job.version), []).append(job)
    titles = package_titles({key for _, key, _ in found})
    return [
        SoftwareFailure(
            action=action,
            package_name=items[0].package_name,
            title=titles.get(key, ""),
            version=version,
            agent_ids=frozenset(job.agent_id for job in items),
            detail=(items[0].command.result_detail if items[0].command else "") or items[0].result_detail,
            batch_id=items[0].batch_id,
        )
        for (action, key, version), items in found.items()
    ]


__all__ = [
    "NEVER_COLLECTED",
    "RULE_CHANGED",
    "BatchPages",
    "DeploymentOrigin",
    "DeploymentState",
    "JobPages",
    "SoftwareJobState",
    "SoftwareJobWaitReason",
    "away",
    "begun_installs",
    "get_software_batch",
    "get_software_job",
    "has_begun",
    "job_ended_at",
    "latest_rule_jobs",
    "list_batch_computers",
    "list_software_batches",
    "list_software_jobs",
    "open_package_jobs",
    "recent_failures",
    "retryable_jobs",
]
