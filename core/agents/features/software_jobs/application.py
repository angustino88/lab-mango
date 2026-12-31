"""Install or remove several packages on several computers, one after the other on each.

A job is only a place in the queue. When its turn comes, ``start_next_job`` queues an ordinary agent command, so every
rule of that command (active agent, readiness, booking, repository, signature) is checked at that moment. It waits
while the computer is offline or in use, and gets its place back when the computer never collected its command.

Race guards (write-safety section 2):
- start: the agent row is locked first, as every command writer does, then the job. Two workers therefore start one
  job, and ``agent_command_one_open_per_agent`` refuses a second command for the computer.
- cancel: the job row is locked, so a job is either cancelled or started. A started job is cancelled through its
  command, which decides whether that is still possible.
- create: ``Idempotency-Key``; the limit of waiting jobs is a soft limit.
"""

from __future__ import annotations

import json
import logging
import random
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from celery.exceptions import SoftTimeLimitExceeded
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from core.agents.features.commands.public import (
    MAX_REASON,
    MAX_TTL_SECONDS,
    BookingInProgress,
    CommandAlreadyOpen,
    CommandNotCancellable,
    CommandsUnavailable,
    QueueCommandInput,
    cancel_command,
    commands_enabled,
    open_commands,
    queue_command,
)
from core.agents.features.software.public import (
    PROTECTED_PACKAGES,
    SoftwareUnavailable,
    is_package_name,
    offered_releases,
)
from core.agents.models import (
    OPEN_COMMAND_STATUSES,
    AgentCommand,
    AgentCommandStatus,
    AgentIdentity,
    SoftwareBatch,
    SoftwareJob,
    SoftwareJobAction,
    SoftwareJobStatus,
    SoftwareRule,
    SoftwareRuleComputer,
)
from core.agents.queries import is_service_online, online_since
from core.common.domain.errors import DomainError, ValidationFailed
from core.labs.features.bench_bookings.public import in_progress_booking_on_computer

from .contracts import (
    MAX_CHANGES,
    MAX_COMPUTERS,
    MAX_JOBS,
    MAX_RULE_JOBS_AT_ONCE,
    MAX_WAIT_DAYS,
    MAX_WAITING_PER_OPERATOR,
    CreateSoftwareBatchInput,
    SoftwareChange,
)
from .exceptions import SoftwareBatchNotFound, SoftwareJobNotFound, TooManyWaitingJobs
from .queries import NEVER_COLLECTED, RULE_CHANGED

logger = logging.getLogger(__name__)

J = SoftwareJobStatus
START_BATCH = 200
TRIES_PER_RUN = 50  # jobs looked at in one transaction, which holds the computer's row; the schedule takes the rest
# After one of these the computer does not work through commands at all: the rest of the batch would only wait too.
_COMPUTER_GAVE_UP = (AgentCommandStatus.TIMED_OUT, AgentCommandStatus.REJECTED_BY_AGENT)
# Says nothing about this job; it keeps its place.
_TRY_AGAIN = (CommandAlreadyOpen, CommandsUnavailable, SoftwareUnavailable)
_WAITED_TOO_LONG = ("waited_too_long", f"The computer was offline or in use for {MAX_WAIT_DAYS} days.")


def create_software_batch(command: CreateSoftwareBatchInput, *, actor: Any) -> SoftwareBatch:
    """Put the changes in the queue of every computer. The first ones start after commit."""
    if not commands_enabled():
        raise CommandsUnavailable()
    changes = _validate(command)
    now = timezone.now()
    with transaction.atomic():
        waiting = SoftwareJob.objects.filter(
            batch__created_by=actor, batch__rule__isnull=True, status=J.WAITING
        ).count()
        if waiting + len(changes) * len(command.agent_ids) > MAX_WAITING_PER_OPERATOR:
            raise TooManyWaitingJobs()
        batch = SoftwareBatch.objects.create(
            override_active_session=command.override_active_session, reason=command.reason.strip(), created_by=actor
        )
        jobs = [
            SoftwareJob(
                batch=batch,
                agent_id=agent_id,
                position=position,
                action=change.action,
                package_name=change.package_name,
                version=change.version,
                created_at=now,
            )
            for agent_id in command.agent_ids
            for position, change in enumerate(changes)
        ]
        for job in jobs:
            job.request_mac = job_mac(job)
        SoftwareJob.objects.bulk_create(jobs)
        # Robust: the batch is stored, and the schedule starts it when the broker takes no message.
        transaction.on_commit(lambda: enqueue_next_jobs(command.agent_ids), robust=True)
    logger.info(
        "software_batch.created",
        extra={
            "batch_id": str(batch.pk),
            "actor_id": actor.pk,
            "agents": len(command.agent_ids),
            "changes": len(changes),
            "is_booking_override": batch.override_active_session,
        },
    )
    return batch


def enqueue_next_jobs(agent_ids: Iterable[int]) -> None:
    """Look for the next job of these computers in a worker, if they have one waiting."""
    from .tasks import start_next_jobs_task

    waiting = SoftwareJob.objects.filter(agent_id__in=list(agent_ids), status=J.WAITING)
    ids = sorted(set(waiting.order_by().values_list("agent_id", flat=True)))
    if ids:
        start_next_jobs_task.delay(ids)


def start_waiting_jobs() -> int:
    """Start the next job on every computer that is online, has one waiting and has no open command."""
    now = timezone.now()
    _put_back()
    _give_up_old_jobs(now)
    busy = open_commands().filter(agent_id=OuterRef("agent_id"))
    waiting = SoftwareJob.objects.filter(
        ~Exists(busy), status=J.WAITING, agent__service_last_seen_at__gte=online_since(now)
    ).order_by()
    # In no fixed order: with more computers than one run takes, those in use must not keep the others out.
    ids = sorted(set(waiting.values_list("agent_id", flat=True)))
    return start_next_jobs(random.sample(ids, min(len(ids), START_BATCH)))


@transaction.atomic
def _give_up_old_jobs(now: datetime) -> None:
    old = SoftwareJob.objects.select_for_update(skip_locked=True).filter(
        status=J.WAITING, created_at__lte=now - timedelta(days=MAX_WAIT_DAYS)
    )
    for job in old.order_by("pk")[:MAX_JOBS]:
        _end(job, now, *_WAITED_TOO_LONG)


@transaction.atomic
def _put_back(**only: Any) -> int:
    """Give jobs whose computer never collected the command their place in the queue again."""
    # Locked with the condition, so a job another worker has put back and started again meanwhile is not touched.
    started = SoftwareJob.objects.select_for_update(of=("self",), skip_locked=True).filter(
        NEVER_COLLECTED, status=J.STARTED, **only
    )
    ids = list(started.values_list("pk", flat=True))
    if not ids:
        return 0
    count = SoftwareJob.objects.filter(pk__in=ids).update(status=J.WAITING, command=None)
    logger.info("software_job.put_back", extra={"jobs": count})
    return count


def start_next_jobs(agent_ids: Sequence[int]) -> int:
    started = 0
    for agent_id in agent_ids:
        try:
            started += start_next_job(agent_id)
        except SoftTimeLimitExceeded:
            raise
        except Exception:  # one computer's problem must not stop the others; the schedule tries again
            logger.exception("software_job.start_failed", extra={"agent_id": agent_id})
    return started


@transaction.atomic
def start_next_job(agent_id: int, *, now: datetime | None = None) -> bool:
    """Queue the command of the computer's next job, unless it is offline or still has an open command.

    A job waits while the computer is in use, unless its request overrides that booking. A job that cannot start
    (computer not ready, package gone) ends as ``not_started`` with the reason, and the one behind it gets its turn.
    """
    now = now or timezone.now()
    agent = AgentIdentity.objects.select_for_update().filter(pk=agent_id).first()
    if agent is None or not is_service_online(agent, now=now):
        return False
    if open_commands().filter(agent_id=agent_id).exists():
        return False
    _put_back(agent_id=agent_id)
    booking = in_progress_booking_on_computer(computing_id=agent.equipment_id)
    waiting = (
        SoftwareJob.objects.select_for_update(of=("self",))
        .select_related("batch__created_by", "batch__rule")
        .filter(agent_id=agent_id, status=J.WAITING)
        .order_by("created_at", "batch_id", "position")
    )
    if booking is not None:  # only an override can go ahead; the others must not hide one behind them
        waiting = waiting.filter(batch__override_active_session=True)
    given_up: dict[UUID, bool] = {}
    for job in waiting[:TRIES_PER_RUN]:
        if not constant_time_compare(job.request_mac, job_mac(job)):
            _end(job, now, "not_requested_here", "Lab Mango did not write this job.")
            continue
        if job.created_at <= now - timedelta(days=MAX_WAIT_DAYS):
            _end(job, now, *_WAITED_TOO_LONG)
            continue
        if _has_lost_its_rule(job, agent):
            _end(job, now, RULE_CHANGED, "The rule that asked for it no longer does.")
            continue
        if _is_rule_at_its_limit(job):
            continue
        if job.batch_id not in given_up:
            given_up[job.batch_id] = _has_given_up(job)
        if given_up[job.batch_id]:
            _end(job, now, "computer_not_answering", "The computer did not finish an earlier job of this request.")
            continue
        # The operator could only decide about a booking that was there when they asked, not about one days later.
        is_override = booking is not None and (
            job.batch.override_active_session and booking.was_running_at(job.created_at)
        )
        if booking is not None and not is_override:
            continue
        try:
            command = queue_command(
                _command(job, is_override=is_override), actor=job.batch.created_by, is_rate_limited=False
            )
        except (*_TRY_AGAIN, BookingInProgress):
            return False
        except DomainError as error:
            _end(job, now, error.code, _explain(error))
            continue
        job.status, job.command = J.STARTED, command
        job.save(update_fields=["status", "command"])
        return True
    return False


@transaction.atomic
def cancel_software_job(job_id: UUID, *, actor: Any) -> SoftwareJob:
    """Cancel a job the computer has not begun. Cancelling a cancelled job is a no-op."""
    job = SoftwareJob.objects.select_for_update().filter(pk=job_id).first()
    if job is None:
        raise SoftwareJobNotFound()
    _lock_commands([job.pk])
    if job.status == J.STARTED and _put_back(pk=job.pk):
        job.refresh_from_db()
    if job.status == J.CANCELLED:
        return job
    if job.status == J.STARTED:
        assert job.command_id is not None  # software_job_started_iff_command
        cancel_command(agent_id=job.agent_id, command_id=job.command_id, actor=actor)
    elif job.status == J.WAITING:
        _cancel(job, actor)
    else:
        raise CommandNotCancellable("This job has already ended.")
    return job


@transaction.atomic
def cancel_software_batch(batch_id: UUID, *, actor: Any) -> SoftwareBatch:
    """Cancel every job of the batch that no computer has begun. What is being installed goes on."""
    batch = SoftwareBatch.objects.filter(pk=batch_id).first()
    if batch is None:
        raise SoftwareBatchNotFound()
    _cancel_jobs(actor, batch=batch)
    return batch


@transaction.atomic
def queue_rule_jobs(rule: SoftwareRule, *, agent_ids: Sequence[int], version: str) -> SoftwareBatch:
    """Queue the version a rule wants on these computers, as a request of the rule's author. For ``software_rules``."""
    batch = SoftwareBatch.objects.create(rule=rule, created_by=rule.created_by)
    now = timezone.now()
    jobs = [
        SoftwareJob(
            batch=batch,
            agent_id=agent_id,
            position=0,
            action=SoftwareJobAction.INSTALL_SOFTWARE,
            package_name=rule.package_name,
            version=version,
            created_at=now,
        )
        for agent_id in agent_ids
    ]
    for job in jobs:
        job.request_mac = job_mac(job)
    SoftwareJob.objects.bulk_create(jobs)
    transaction.on_commit(lambda: enqueue_next_jobs(agent_ids), robust=True)
    return batch


@transaction.atomic
def cancel_rule_jobs(rule_id: UUID, *, actor: Any) -> None:
    """Cancel every job of the rule that no computer has begun. For ``software_rules``."""
    _cancel_jobs(actor, batch__rule_id=rule_id)


@transaction.atomic
def cancel_other_rules_jobs(rule: SoftwareRule, *, equipment_ids: Sequence[int], actor: Any) -> None:
    """Cancel what other rules have queued for this package on these computers, now that ``rule`` names them."""
    _cancel_jobs(
        actor,
        batch__rule__isnull=False,
        agent__equipment_id__in=equipment_ids,
        package_name__iexact=rule.package_name,
    )


def _cancel_jobs(actor: Any, **which: Any) -> None:
    jobs = (
        SoftwareJob.objects.select_for_update(of=("self",))
        .filter(Q(status=J.WAITING) | Q(command__status__in=OPEN_COMMAND_STATUSES) | NEVER_COLLECTED, **which)
        .order_by("agent_id", "batch_id", "position")
    )
    # Twice: the first read waits for a job that is being started, but still judges it by the command it did not have.
    for _ in range(2):
        ids = list(jobs.values_list("pk", flat=True))
    # From here on no command of these jobs can expire or end for a booking, so each is either put back or open.
    _lock_commands(ids)
    _put_back(pk__in=ids)
    started = []
    for job in SoftwareJob.objects.filter(pk__in=ids):
        if job.status == J.WAITING:
            _cancel(job, actor)
        else:
            started.append(job.pk)
    not_begun = SoftwareJob.objects.filter(
        pk__in=started, command__status__in=(AgentCommandStatus.QUEUED, AgentCommandStatus.DISPATCHED)
    )
    for agent_id, command_id in list(not_begun.order_by("command_id").values_list("agent_id", "command_id")):
        cancel_command(agent_id=agent_id, command_id=command_id, actor=actor)


def _lock_commands(job_ids: Sequence[UUID]) -> None:
    commands = AgentCommand.objects.select_for_update(of=("self",)).filter(software_job__in=job_ids)
    list(commands.order_by("pk").values_list("pk"))


def _has_lost_its_rule(job: SoftwareJob, agent: AgentIdentity) -> bool:
    """Whether the rule behind a job has been paused or ended, or another rule names the computer by now."""
    rule = job.batch.rule
    if rule is None:
        return False
    named = SoftwareRuleComputer.objects.filter(
        equipment_id=agent.equipment_id, package_key=job.package_name.lower(), is_active=True
    )
    return rule.is_paused or rule.ended_at is not None or named.exclude(rule=rule).exists()


def _is_rule_at_its_limit(job: SoftwareJob) -> bool:
    """Counted when a job starts: computers that were off all night come back together. Workers that start jobs of
    one rule at the same moment may go over it by one each."""
    if job.batch.rule_id is None:
        return False
    return open_commands().filter(software_job__batch__rule_id=job.batch.rule_id).count() >= MAX_RULE_JOBS_AT_ONCE


def _cancel(job: SoftwareJob, actor: Any) -> None:
    job.status, job.cancelled_by, job.completed_at = J.CANCELLED, actor, timezone.now()
    job.result_code, job.request_mac = "cancelled_by_operator", ""
    job.save(update_fields=["status", "cancelled_by", "completed_at", "result_code", "request_mac"])
    logger.info(
        "software_job.cancelled", extra={"job_id": str(job.pk), "agent_id": job.agent_id, "actor_id": actor.pk}
    )


def _end(job: SoftwareJob, now: datetime, code: str, detail: str) -> None:
    job.status, job.completed_at, job.result_code, job.result_detail = J.NOT_STARTED, now, code[:64], detail[:1024]
    job.request_mac = ""
    job.save(update_fields=["status", "completed_at", "result_code", "result_detail", "request_mac"])
    logger.info(
        "software_job.not_started", extra={"job_id": str(job.pk), "agent_id": job.agent_id, "result_code": code}
    )


def _has_given_up(job: SoftwareJob) -> bool:
    return SoftwareJob.objects.filter(
        batch_id=job.batch_id, agent_id=job.agent_id, command__status__in=_COMPUTER_GAVE_UP
    ).exists()


def job_mac(job: SoftwareJob) -> str:
    """Proof that this application accepted the job, like ``request_mac`` of a command: whoever can only write to the
    database cannot make up a job or change one. A job that is cancelled or given up loses its proof; whoever kept a
    copy of the row can still put that back."""
    batch = job.batch
    value = [
        str(job.pk),
        str(job.batch_id),
        job.agent_id,
        job.position,
        job.action,
        job.package_name,
        job.version,
        batch.override_active_session,
        batch.reason,
        batch.created_by_id,
        job.created_at.astimezone(UTC).isoformat(),
    ]
    return salted_hmac("core.agents.software_jobs.request", json.dumps(value), algorithm="sha256").hexdigest()


def _command(job: SoftwareJob, *, is_override: bool) -> QueueCommandInput:
    return QueueCommandInput(
        agent_id=job.agent_id,
        action=job.action,
        package_name=job.package_name,
        version=job.version or None,
        ttl_seconds=MAX_TTL_SECONDS,
        override_active_session=is_override,
        reason=job.batch.reason,
    )


def _explain(error: DomainError) -> str:
    """The most specific text of an error: its field messages when it has some."""
    if isinstance(error, ValidationFailed) and error.details:
        return " ".join(str(value) for value in error.details.values())
    return error.message


def _validate(command: CreateSoftwareBatchInput) -> list[SoftwareChange]:
    """The changes, spelled as in the repository. Raises ``ValidationFailed`` with every problem at once."""
    errors: dict[str, Any] = {}
    agent_ids = command.agent_ids
    if not 1 <= len(agent_ids) <= MAX_COMPUTERS or len(set(agent_ids)) != len(agent_ids):
        errors["agent_ids"] = f"Choose 1 to {MAX_COMPUTERS} different computers."
    else:
        active = AgentIdentity.objects.filter(pk__in=agent_ids, state=AgentIdentity.State.ACTIVE)
        unknown = sorted(set(agent_ids) - set(active.values_list("pk", flat=True)))
        if unknown:
            errors["agent_ids"] = f"No active agent: {', '.join(map(str, unknown))}."
    if not 1 <= len(command.changes) <= MAX_CHANGES:
        errors["changes"] = f"Choose 1 to {MAX_CHANGES} packages."
    elif len(command.changes) * len(agent_ids) > MAX_JOBS:
        errors["changes"] = f"At most {MAX_JOBS} jobs at once (computers times packages)."
    reason = command.reason.strip()
    if command.override_active_session and not reason:
        errors["reason"] = "Required when is_booking_override is true."
    elif len(reason) > MAX_REASON:
        errors["reason"] = f"At most {MAX_REASON} characters."
    if errors:
        raise ValidationFailed(details=errors)

    installs = [item for item in command.changes if item.action == SoftwareJobAction.INSTALL_SOFTWARE]
    offered = offered_releases((item.package_name, item.version) for item in installs) if installs else {}
    changes, seen = [], set()
    for index, item in enumerate(command.changes):
        key = item.package_name.lower()
        problem: dict[str, str] = {}
        if item.action not in SoftwareJobAction.values:
            problem["action"] = "Unknown action."
        elif not is_package_name(item.package_name):
            problem["package_name"] = "Not a package name."
        elif key in PROTECTED_PACKAGES:
            problem["package_name"] = f"{item.package_name} cannot be changed here."
        elif key in seen:
            problem["package_name"] = f"{item.package_name} is in the list twice."
        elif item.action == SoftwareJobAction.REMOVE_SOFTWARE and item.version:
            problem["version"] = "A removal takes no version."
        elif item.action == SoftwareJobAction.INSTALL_SOFTWARE:
            release = offered.get((key, item.version.lower()))
            if release is None:
                problem["version"] = f"The repository has no {item.package_name} {item.version} that can be installed."
            else:
                item = SoftwareChange(item.action, *release)
        seen.add(key)
        if problem:
            errors[str(index)] = problem
        changes.append(item)
    if errors:
        raise ValidationFailed(details={"changes": errors})
    return changes


__all__ = [
    "cancel_rule_jobs",
    "cancel_software_batch",
    "cancel_software_job",
    "create_software_batch",
    "enqueue_next_jobs",
    "job_mac",
    "queue_rule_jobs",
    "start_next_job",
    "start_next_jobs",
    "start_waiting_jobs",
]
