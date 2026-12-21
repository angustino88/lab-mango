"""Agent command use cases (docs/proposals/agent-remote-restart.md).

Race guards (write-safety section 2):
- queue: ``agent_command_one_open_per_agent`` (partial unique index) maps to ``CommandAlreadyOpen``; the agent row
  is locked first so the booking check and the insert see one agent state. The per-operator rate limit is a soft
  limit (two concurrent requests at the edge may both pass); the one-open-command index is the hard limit.
- sign, dispatch, report, cancel, reconcile: the command row is locked (``select_for_update``) or the update is
  conditional on the current status, so a lost race is a ``409`` or a no-op, never a double transition.

The agent carries out a command only after the backend has accepted its ``acked`` report; a cancel that wins the
race therefore stops the restart (the ``acked`` report gets ``409``).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ErrorDetail

from core.agents.models import AgentCommand, AgentCommandAction, AgentCommandStatus, AgentIdentity
from core.common.db.transactions import atomic_command
from core.common.domain.errors import NotFound, ValidationFailed
from core.labs.features.bench_bookings.public import in_progress_booking_on_computer

from . import signing
from .contracts import (
    MAX_DELAY_SECONDS,
    MAX_NOTIFY_MESSAGE,
    MAX_RESULT_DETAIL,
    MAX_TTL_SECONDS,
    MIN_DELAY_SECONDS,
    MIN_TTL_SECONDS,
    CommandReportInput,
    QueueRestartInput,
)
from .exceptions import (
    AgentCommandNotFound,
    AgentNotActive,
    BookingInProgress,
    CommandAlreadyOpen,
    CommandNotCancellable,
    CommandsUnavailable,
    IllegalCommandReport,
    RestartRateLimited,
)

S = AgentCommandStatus
RATE_LIMIT_COUNT = 20
RATE_LIMIT_WINDOW = timedelta(minutes=10)
DISPATCH_LEASE = timedelta(seconds=120)
REBOOT_SLA = timedelta(minutes=15)
RECONCILE_BATCH = 500

# Agent reports: target status -> statuses it may follow. A repeat of the current status is a no-op.
_REPORT_PREDECESSORS: dict[str, frozenset[str]] = {
    S.ACKED: frozenset({S.DISPATCHED}),
    S.REBOOT_PENDING: frozenset({S.DISPATCHED, S.ACKED}),
    S.SUCCEEDED: frozenset({S.DISPATCHED, S.ACKED, S.REBOOT_PENDING}),
    S.FAILED: frozenset({S.DISPATCHED, S.ACKED, S.REBOOT_PENDING}),
    S.REJECTED_BY_AGENT: frozenset({S.DISPATCHED}),
}
REPORTABLE_STATUSES = tuple(_REPORT_PREDECESSORS)
_TERMINAL = frozenset({S.SUCCEEDED, S.FAILED, S.TIMED_OUT, S.EXPIRED, S.CANCELLED, S.REJECTED_BY_AGENT})


@atomic_command(CommandAlreadyOpen, constraints={"agent_command_one_open_per_agent"})
def queue_restart(command: QueueRestartInput, *, actor: Any) -> AgentCommand:
    """Queue a restart for one active agent; the signing worker signs it after commit."""
    if not signing.commands_enabled():
        raise CommandsUnavailable()
    _validate_restart(command)
    agent = AgentIdentity.objects.select_for_update().filter(pk=command.agent_id).first()
    if agent is None:
        raise NotFound("No such agent.")
    if agent.state != AgentIdentity.State.ACTIVE:
        raise AgentNotActive()
    now = timezone.now()
    recent = AgentCommand.objects.filter(created_by=actor, created_at__gte=now - RATE_LIMIT_WINDOW).count()
    if recent >= RATE_LIMIT_COUNT:
        raise RestartRateLimited()
    booking = in_progress_booking_on_computer(computing_id=agent.equipment_id)
    if booking is not None and not command.override_active_session:
        raise BookingInProgress(
            f"Booking {booking.booking_code} by {booking.holder_display_name or 'a user'} is in progress until "
            f"{signing.wire_time(booking.ends_at)}. Send is_booking_override with a reason to restart anyway.",
            details={
                "booking_code": [ErrorDetail(booking.booking_code, code="booking_in_progress")],
                "holder": [ErrorDetail(booking.holder_display_name, code="booking_in_progress")],
                "ends_at": [ErrorDetail(signing.wire_time(booking.ends_at), code="booking_in_progress")],
            },
        )
    params: dict[str, Any] = {"delay_seconds": command.delay_seconds}
    if command.notify_message:
        params["notify_message"] = command.notify_message
    created = AgentCommand.objects.create(
        agent=agent,
        action=AgentCommandAction.RESTART,
        params=params,
        override_active_session=command.override_active_session,
        reason=command.reason,
        created_by=actor,
        # Whole seconds: the signed envelope carries seconds, so the agent and the backend expire it together.
        expires_at=now.replace(microsecond=0) + timedelta(seconds=command.ttl_seconds),
    )
    command_id = str(created.pk)
    transaction.on_commit(lambda: _enqueue_signing(command_id))
    return created


@transaction.atomic
def sign_command(command_id: UUID | str) -> bool:
    """Sign a queued, unsigned command; ``False`` when there is nothing to sign. Signing worker only."""
    command = (
        AgentCommand.objects.select_for_update()
        .select_related("agent")
        .filter(pk=command_id, status=S.QUEUED, envelope__isnull=True)
        .first()
    )
    if command is None:
        return False
    fields = {
        "backend_key": settings.BACKEND_ID,
        "agent_uid": str(command.agent.agent_uid),
        "command_id": str(command.pk),
        "action": command.action,
        "params": command.params,
        "issued_at": signing.wire_time(command.created_at),
        "expires_at": signing.wire_time(command.expires_at),
    }
    key_id, signature = signing.sign(signing.command_message(**fields))
    command.envelope = {"v": signing.ENVELOPE_VERSION, **fields, "key_id": key_id, "sig": signature}
    command.save(update_fields=["envelope", "updated_at"])
    return True


@transaction.atomic
def dispatch_pending_commands(identity: AgentIdentity, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Signed, unexpired open commands for this agent; queued ones become dispatched with a lease.

    A command still dispatched within its lease is returned again (same envelope), so a lost response is safe.
    """
    now = now or timezone.now()
    commands = list(
        AgentCommand.objects.select_for_update()
        .filter(agent=identity, status__in=(S.QUEUED, S.DISPATCHED), envelope__isnull=False, expires_at__gt=now)
        .order_by("created_at")
    )
    for command in commands:
        if command.status == S.QUEUED:
            command.status = S.DISPATCHED
            command.dispatched_at = now
            command.lease_expires_at = now + DISPATCH_LEASE
            command.save(update_fields=["status", "dispatched_at", "lease_expires_at", "updated_at"])
    return [command.envelope for command in commands if command.envelope is not None]


@transaction.atomic
def report_command(identity: AgentIdentity, report: CommandReportInput) -> AgentCommand:
    """Record the agent's progress on its own command. Repeating the current status is a no-op."""
    command = AgentCommand.objects.select_for_update().filter(pk=report.command_id, agent=identity).first()
    if command is None:
        raise AgentCommandNotFound()
    target = report.status
    if target not in _REPORT_PREDECESSORS:
        raise ValidationFailed("Unknown report status.", code="validation_failed")
    if command.status == target:
        return command
    if command.status not in _REPORT_PREDECESSORS[target]:
        raise IllegalCommandReport(f"A command that is {command.status} cannot become {target}.")
    if target in (S.REBOOT_PENDING, S.SUCCEEDED) and report.boot_time is None:
        raise ValidationFailed("boot_time is required for this report.", code="validation_failed")

    now = timezone.now()
    command.status = target
    if target != S.REJECTED_BY_AGENT and command.acked_at is None:
        command.acked_at = now
    if target == S.REBOOT_PENDING:
        command.reboot_pending_at = now
        command.pre_boot_at = report.boot_time
    if target == S.SUCCEEDED:
        command.post_boot_at = report.boot_time
    if target in _TERMINAL:
        command.completed_at = now
    command.lease_expires_at = None
    command.result_code = report.result_code[:64]
    command.result_detail = report.detail[:MAX_RESULT_DETAIL]
    command.save()
    return command


@transaction.atomic
def cancel_command(*, agent_id: int, command_id: UUID, actor: Any) -> AgentCommand:
    """Cancel a command the agent has not acknowledged. Cancelling a cancelled command is a no-op."""
    command = AgentCommand.objects.select_for_update().filter(pk=command_id, agent_id=agent_id).first()
    if command is None:
        raise AgentCommandNotFound()
    if command.status == S.CANCELLED:
        return command
    if command.status not in (S.QUEUED, S.DISPATCHED):
        raise CommandNotCancellable()
    command.status = S.CANCELLED
    command.completed_at = timezone.now()
    command.lease_expires_at = None
    command.result_code = "cancelled_by_operator"
    command.save()
    return command


def reconcile_commands(*, now: datetime | None = None) -> dict[str, int]:
    """Expire, re-queue and time out commands. Conditional updates in bounded batches; safe to run twice."""
    now = now or timezone.now()
    expired = (
        AgentCommand.objects.filter(pk__in=_batch(Q(status__in=(S.QUEUED, S.DISPATCHED), expires_at__lte=now)))
        .filter(status__in=(S.QUEUED, S.DISPATCHED), expires_at__lte=now)
        .update(status=S.EXPIRED, completed_at=now, lease_expires_at=None, result_code="expired", updated_at=now)
    )
    requeued = (
        AgentCommand.objects.filter(
            pk__in=_batch(Q(status=S.DISPATCHED, lease_expires_at__lte=now, expires_at__gt=now))
        )
        .filter(status=S.DISPATCHED, lease_expires_at__lte=now)
        .update(status=S.QUEUED, lease_expires_at=None, updated_at=now)
    )
    timed_out = 0
    for command in AgentCommand.objects.filter(status__in=(S.ACKED, S.REBOOT_PENDING)).order_by("acked_at")[
        :RECONCILE_BATCH
    ]:
        started = command.reboot_pending_at or command.acked_at
        delay = timedelta(seconds=int(command.params.get("delay_seconds", 0)))
        if started is not None and started + delay + REBOOT_SLA <= now:
            timed_out += AgentCommand.objects.filter(pk=command.pk, status=command.status).update(
                status=S.TIMED_OUT, completed_at=now, result_code="no_report", updated_at=now
            )
    return {"expired": expired, "requeued": requeued, "timed_out": timed_out}


def _batch(condition: Q) -> list[UUID]:
    return list(AgentCommand.objects.filter(condition).order_by("pk").values_list("pk", flat=True)[:RECONCILE_BATCH])


def _validate_restart(command: QueueRestartInput) -> None:
    errors: dict[str, str] = {}
    if not MIN_DELAY_SECONDS <= command.delay_seconds <= MAX_DELAY_SECONDS:
        errors["delay_seconds"] = f"Must be between {MIN_DELAY_SECONDS} and {MAX_DELAY_SECONDS}."
    if not MIN_TTL_SECONDS <= command.ttl_seconds <= MAX_TTL_SECONDS:
        errors["ttl_seconds"] = f"Must be between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS}."
    if len(command.notify_message) > MAX_NOTIFY_MESSAGE:
        errors["notify_message"] = f"At most {MAX_NOTIFY_MESSAGE} characters."
    if command.override_active_session and not command.reason.strip():
        errors["reason"] = "Required when is_booking_override is true."
    if len(command.reason) > 500:
        errors["reason"] = "At most 500 characters."
    if errors:
        raise ValidationFailed("One or more fields are invalid.", details=errors)


def _enqueue_signing(command_id: str) -> None:
    from .tasks import sign_command_task

    sign_command_task.apply_async(args=[command_id], queue=settings.AGENT_COMMAND_SIGNER_QUEUE)


__all__ = [
    "REPORTABLE_STATUSES",
    "cancel_command",
    "dispatch_pending_commands",
    "queue_restart",
    "reconcile_commands",
    "report_command",
    "sign_command",
]
