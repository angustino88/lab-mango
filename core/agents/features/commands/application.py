"""Agent command use cases (docs/proposals/agent-remote-restart.md).

Race guards (write-safety section 2):
- queue: ``agent_command_one_open_per_agent`` (partial unique index) maps to ``CommandAlreadyOpen``; the agent row
  is locked first so the booking check and the insert see one agent state. The per-operator rate limit is a soft
  limit (two concurrent requests at the edge may both pass); the one-open-command index is the hard limit.
- sign, dispatch, report, cancel, reconcile: the command row is locked (``select_for_update``) or the update is
  conditional on the current status, so a lost race is a ``409`` or a no-op, never a double transition.
- dispatch, report: the agent row is locked before the command row, as in queue, and must still have the key that
  signed the request (``lock_current_identity``); a request of a replaced key is a ``401`` and changes nothing.

The agent carries out a command only after the backend has accepted its ``acked`` report; a cancel that wins the
race therefore stops it (the ``acked`` report gets ``409``).

Actions are typed (``ACTION_RULES``): the agent runs only code built into it, with the parameters checked here.
"""

from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Case, DateTimeField, DurationField, ExpressionWrapper, F, IntegerField, Q, Value, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce
from django.utils import timezone
from rest_framework.exceptions import ErrorDetail

from core.agents.application import lock_current_identity
from core.agents.features.software.public import (
    MAX_FILES,
    PROTECTED_PACKAGES,
    DownloadAccess,
    download_access,
    ensure_ready,
    is_package_name,
    is_version,
    resolve_install,
)
from core.agents.models import AgentCommand, AgentCommandAction, AgentCommandStatus, AgentIdentity
from core.agents.models.agent_command import MAX_RESULT_CHARS
from core.common.db.transactions import atomic_command
from core.common.domain.errors import NotFound, ValidationFailed
from core.labs.features.bench_bookings.public import in_progress_booking_on_computer
from core.users.public import LabsPermission, has_permission

from . import signing
from .contracts import (
    DEFAULT_COMMAND_TIMEOUT_SECONDS,
    DEFAULT_DELAY_SECONDS,
    DEFAULT_LOG_LINES,
    DEFAULT_SHELL,
    MAX_COMMAND_LINE,
    MAX_COMMAND_TIMEOUT_SECONDS,
    MAX_DELAY_SECONDS,
    MAX_LOG_LINES,
    MAX_NOTIFY_MESSAGE,
    MAX_REASON,
    MAX_RESULT_DETAIL,
    MAX_TTL_SECONDS,
    MIN_COMMAND_TIMEOUT_SECONDS,
    MIN_DELAY_SECONDS,
    MIN_LOG_LINES,
    MIN_TTL_SECONDS,
    SHELLS,
    CommandReportInput,
    QueueCommandInput,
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
from .signals import command_finished

logger = logging.getLogger(__name__)

S = AgentCommandStatus
SIGNING_GRACE = timedelta(seconds=30)
RATE_LIMIT_COUNT = 20
RATE_LIMIT_WINDOW = timedelta(minutes=10)
DISPATCH_LEASE = timedelta(seconds=120)
REBOOT_SLA = timedelta(minutes=15)
# The agent gives one installation or removal 45 minutes (agent ``src/core/software``), download included; this leaves
# it time to stop the installer, list what is installed and report.
SOFTWARE_SLA = timedelta(minutes=60)
RECONCILE_BATCH = 500
PURGE_BATCH = 500
# The web host's clock (created_at, expires_at) may differ a little from the signer's.
SIGNER_CLOCK_TOLERANCE = timedelta(seconds=60)
# A shutdown is confirmed by silence: no heartbeat this long after the warning ran out.
SHUTDOWN_CONFIRM_AFTER = timedelta(minutes=3)
# Windows may let one last heartbeat through while it shuts down.
SHUTDOWN_HEARTBEAT_TOLERANCE = timedelta(seconds=30)

A = AgentCommandAction


@dataclass(frozen=True, slots=True)
class ActionRule:
    """What one action takes and how it is guarded and confirmed."""

    params: frozenset[str]
    affects_user: bool  # refused during an in-progress booking unless overridden with a reason (D5)
    reason_required: bool = False
    returns_result: bool = False  # succeeded carries ``result``
    result_on_failure: bool = False  # failed may carry ``result`` too (a command line that timed out)
    boot_time_on_success: bool = False  # succeeded carries the new boot time, after the one reported before


_WARNED = frozenset({"delay_seconds", "notify_message"})
ACTION_RULES: dict[str, ActionRule] = {
    A.RESTART: ActionRule(_WARNED, affects_user=True, boot_time_on_success=True),
    A.SHUTDOWN: ActionRule(_WARNED, affects_user=True, reason_required=True),
    A.LOGOFF: ActionRule(_WARNED, affects_user=True),
    A.LOCK: ActionRule(frozenset(), affects_user=True),
    A.RESTART_AGENT: ActionRule(frozenset(), affects_user=False),
    A.COLLECT_LOGS: ActionRule(frozenset({"lines"}), affects_user=False, returns_result=True),
    A.LIST_PROCESSES: ActionRule(frozenset(), affects_user=False, returns_result=True),
    # D13: free-form command line, run as the agent service (SYSTEM). No booking check; a reason is always kept.
    A.RUN_COMMAND: ActionRule(
        frozenset({"shell", "command_line", "timeout_seconds"}),
        affects_user=False,
        reason_required=True,
        returns_result=True,
        result_on_failure=True,
    ),
    # The operator names a package and a version; ``files`` (names, versions and SHA-512 of the package and its
    # dependencies) is added here from the software catalog and signed with them.
    A.INSTALL_SOFTWARE: ActionRule(
        frozenset({"package_name", "version", "files"}),
        affects_user=True,
        returns_result=True,
        result_on_failure=True,
    ),
    A.REMOVE_SOFTWARE: ActionRule(
        frozenset({"package_name"}), affects_user=True, returns_result=True, result_on_failure=True
    ),
}
SOFTWARE_ACTIONS = (A.INSTALL_SOFTWARE, A.REMOVE_SOFTWARE)
_SHA512 = re.compile(r"^[0-9a-f]{128}$")
_VERB: dict[str, str] = {
    A.RESTART: "restart",
    A.SHUTDOWN: "shut down",
    A.LOGOFF: "log off",
    A.LOCK: "lock",
    A.INSTALL_SOFTWARE: "install software",
    A.REMOVE_SOFTWARE: "remove software",
}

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
# Reports that would let the agent start (or claim it started) the restart; refused once the command has expired.
_STARTING = frozenset({S.ACKED, S.REBOOT_PENDING, S.SUCCEEDED})


def _log_transition(command: AgentCommand, previous: str, *, actor: Any = None) -> None:
    """One structured line per transition (design note "Observability"). Never logs the envelope."""
    logger.info(
        "agent_command.transition",
        extra={
            "command_id": str(command.pk),
            "agent_id": command.agent_id,
            "from_status": previous,
            "to_status": command.status,
            "actor_id": getattr(actor, "pk", None),
            "result_code": command.result_code,
        },
    )


@atomic_command(CommandAlreadyOpen, constraints={"agent_command_one_open_per_agent"})
def queue_command(command: QueueCommandInput, *, actor: Any, is_rate_limited: bool = True) -> AgentCommand:
    """Queue one typed action for one active agent; the signing worker signs it after commit.

    ``is_rate_limited=False`` is for software jobs: their batch has its own limits, and they do not count here.
    """
    if not signing.commands_enabled():
        raise CommandsUnavailable()
    rule, params = _validate_command(_with_files(command))
    agent = AgentIdentity.objects.select_for_update().filter(pk=command.agent_id).first()
    if agent is None:
        raise NotFound("No such agent.")
    if agent.state != AgentIdentity.State.ACTIVE:
        raise AgentNotActive()
    now = timezone.now()
    if is_rate_limited:
        # A job that is put back lets go of its command, which a booking ended; that one does not count either.
        recent = (
            AgentCommand.objects.filter(
                created_by=actor, created_at__gte=now - RATE_LIMIT_WINDOW, software_job__isnull=True
            )
            .exclude(result_code=BookingInProgress.code)
            .count()
        )
        if recent >= RATE_LIMIT_COUNT:
            raise RestartRateLimited()
    booking = None
    if rule.affects_user:
        booking = in_progress_booking_on_computer(computing_id=agent.equipment_id)
        is_override = command.override_active_session and (
            booking is None or command.override_booking_id in (None, booking.booking_id)
        )
        if booking is not None and not is_override:
            verb = _VERB.get(command.action, "run this on")
            raise BookingInProgress(
                f"Booking {booking.booking_code} by {booking.holder_display_name or 'a user'} is in progress until "
                f"{signing.wire_time(booking.ends_at)}. Send is_booking_override with a reason to {verb} anyway.",
                details={
                    "booking_code": [ErrorDetail(booking.booking_code, code="booking_in_progress")],
                    "holder": [ErrorDetail(booking.holder_display_name, code="booking_in_progress")],
                    "ends_at": [ErrorDetail(signing.wire_time(booking.ends_at), code="booking_in_progress")],
                },
            )
    created = AgentCommand(
        agent=agent,
        action=command.action,
        params=params,
        override_active_session=command.override_active_session,
        override_booking_id=booking.booking_id if booking else None,
        reason=command.reason.strip(),
        created_by=actor,
        # Whole seconds: the signed envelope carries seconds, so the agent and the backend expire it together.
        expires_at=now.replace(microsecond=0) + timedelta(seconds=command.ttl_seconds),
    )
    created.request_mac = signing.request_mac(created)
    created.save(force_insert=True)
    command_id = str(created.pk)
    transaction.on_commit(lambda: _enqueue_signing(command_id))
    _log_transition(created, "", actor=actor)
    return created


def _with_files(command: QueueCommandInput) -> QueueCommandInput:
    """The command with the files an installation needs. The operator never sends them."""
    command = replace(command, files=None)
    if command.action not in SOFTWARE_ACTIONS:
        return command
    # First what needs no lookup, so a malformed name gets the usual field error.
    _validate_command(replace(command, files=() if command.action == A.INSTALL_SOFTWARE else None), is_draft=True)
    if not AgentIdentity.objects.filter(pk=command.agent_id).exists():
        raise NotFound("No such agent.")
    if command.action == A.REMOVE_SOFTWARE:
        ensure_ready(command.agent_id)
        return command
    files = resolve_install(agent_id=command.agent_id, name=command.package_name or "", version=command.version or "")
    first = files[0]  # the requested package, spelled as in the repository
    return replace(
        command, package_name=first.name, version=first.version, files=tuple(item.as_params() for item in files)
    )


@transaction.atomic
def sign_command(command_id: UUID | str) -> bool:
    """Sign a queued, unsigned command; ``False`` when there is nothing to sign. Signing worker only."""
    command = (
        AgentCommand.objects.select_for_update(of=("self",))
        .select_related("agent")
        # An expired command is left for reconciliation to expire.
        .filter(pk=command_id, status=S.QUEUED, envelope__isnull=True, expires_at__gt=timezone.now())
        .first()
    )
    if command is None:
        return False
    refusal = _signing_refusal(command)
    if refusal is not None:
        # Fail closed: a row the API could not have written is never signed, so no agent ever runs it.
        logger.warning(
            "agent_command.signing_refused",
            extra={
                "command_id": str(command.pk),
                "agent_id": command.agent_id,
                "action": command.action,
                "reason": refusal,
            },
        )
        command.status = S.CANCELLED
        command.completed_at = timezone.now()
        command.result_code = "refused_at_signing"
        command.result_detail = refusal
        command.save(update_fields=["status", "completed_at", "result_code", "result_detail", "updated_at"])
        _log_transition(command, S.QUEUED)
        _announce_finished(command)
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
    Nothing is handed out while the feature is off, so turning it off also stops commands already signed.
    Software for a computer that got a booking since the request is not handed out either: the command ends.
    """
    if not signing.commands_enabled():
        return []
    lock_current_identity(identity)
    now = now or timezone.now()
    commands = AgentCommand.objects.select_for_update().filter(
        agent=identity, status__in=(S.QUEUED, S.DISPATCHED), envelope__isnull=False, expires_at__gt=now
    )
    envelopes = []
    for command in commands.order_by("created_at"):
        if command.status == S.QUEUED:
            if _end_for_booking(command, identity, now):
                continue
            command.status = S.DISPATCHED
            command.dispatched_at = now
            command.lease_expires_at = now + DISPATCH_LEASE
            command.save(update_fields=["status", "dispatched_at", "lease_expires_at", "updated_at"])
            _log_transition(command, S.QUEUED)
        if command.envelope is not None:
            envelopes.append(command.envelope)
    return envelopes


def _end_for_booking(command: AgentCommand, identity: AgentIdentity, now: datetime) -> bool:
    """End a software command, which may wait 30 minutes for its computer, if a booking has begun meanwhile.

    An override is only for the booking that was in progress when the command was made, not for another one.
    """
    if command.action not in SOFTWARE_ACTIONS:
        return False
    booking = in_progress_booking_on_computer(computing_id=identity.equipment_id)
    if booking is None or (command.override_active_session and command.override_booking_id == booking.booking_id):
        return False
    previous = command.status
    command.status, command.completed_at, command.result_code = S.CANCELLED, now, BookingInProgress.code
    command.result_detail = "A booking began before the computer collected this command."
    command.save(update_fields=["status", "completed_at", "result_code", "result_detail", "updated_at"])
    _log_transition(command, previous)
    _announce_finished(command)
    return True


@transaction.atomic
def report_command(identity: AgentIdentity, report: CommandReportInput) -> AgentCommand:
    """Record the agent's progress on its own command. Repeating the current status is a no-op."""
    lock_current_identity(identity)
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
    rule = ACTION_RULES[command.action]
    needs_boot_time = target == S.REBOOT_PENDING or (target == S.SUCCEEDED and rule.boot_time_on_success)
    if needs_boot_time and report.boot_time is None:
        raise ValidationFailed("boot_time is required for this report.", code="validation_failed")
    result = _validate_result(rule, command.action, target, report.result)
    now = timezone.now()
    if command.status == S.DISPATCHED and target in _STARTING and command.expires_at <= now:
        # Not yet acknowledged and past its signed expiry: the agent must not start it (reconcile expires it).
        raise IllegalCommandReport("The command has expired; do not run it.")
    if (
        target == S.SUCCEEDED
        and command.pre_boot_at is not None
        and report.boot_time is not None
        and report.boot_time <= command.pre_boot_at
    ):
        raise IllegalCommandReport("boot_time is not after the boot time reported before the restart.")

    previous = command.status
    command.status = target
    if target != S.REJECTED_BY_AGENT and command.acked_at is None:
        command.acked_at = now
    if target == S.REBOOT_PENDING:
        command.reboot_pending_at = now
        command.pre_boot_at = report.boot_time
    if target == S.SUCCEEDED:
        command.post_boot_at = report.boot_time
    if target in (S.SUCCEEDED, S.FAILED):
        command.result = result
    if target in _TERMINAL:
        command.completed_at = now
    command.lease_expires_at = None
    command.result_code = report.result_code[:64]
    command.result_detail = report.detail[:MAX_RESULT_DETAIL]
    command.save()
    _log_transition(command, previous)
    if target in _TERMINAL:
        _announce_finished(command)
    return command


def authorize_package_download(identity: AgentIdentity, command_id: UUID) -> DownloadAccess:
    """The addresses and the repository credential for an installation this agent is carrying out.

    Only between ``acked`` and the end of the command, only for the files that were signed into it. The credential is
    never stored or logged; that it was handed out is.
    """
    with transaction.atomic():
        lock_current_identity(identity)
        command = AgentCommand.objects.select_for_update().filter(pk=command_id, agent=identity).first()
        if command is None or command.action != A.INSTALL_SOFTWARE:
            raise AgentCommandNotFound()
        if command.status != S.ACKED:
            raise IllegalCommandReport("Only an acknowledged, unfinished installation may download files.")
        files = command.params["files"]
    access = download_access(files)
    logger.info(
        "agent_command.package_access_granted",
        extra={"command_id": str(command_id), "agent_id": identity.pk, "files": len(files)},
    )
    return access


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
    previous = command.status
    command.status = S.CANCELLED
    command.cancelled_by = actor
    command.completed_at = timezone.now()
    command.lease_expires_at = None
    command.result_code = "cancelled_by_operator"
    command.save()
    _log_transition(command, previous, actor=actor)
    _announce_finished(command)
    return command


def reconcile_commands(*, now: datetime | None = None) -> dict[str, int]:
    """Expire, re-queue, re-sign and time out commands. Conditional updates in bounded batches; safe to run twice.

    Counts are logged as one line per run (bulk updates have no per-row log line).
    """
    now = now or timezone.now()
    expired = _update_batch(
        Q(status__in=(S.QUEUED, S.DISPATCHED), expires_at__lte=now),
        status=S.EXPIRED,
        completed_at=now,
        lease_expires_at=None,
        result_code="expired",
        updated_at=now,
    )
    requeued = _update_batch(
        Q(status=S.DISPATCHED, lease_expires_at__lte=now, expires_at__gt=now),
        status=S.QUEUED,
        lease_expires_at=None,
        updated_at=now,
    )
    # A signing message lost by the broker or a down signer would block the agent until the TTL ends.
    unsigned = _batch(
        Q(status=S.QUEUED, envelope__isnull=True, created_at__lte=now - SIGNING_GRACE, expires_at__gt=now)
    )
    for command_id in unsigned:
        _enqueue_signing(str(command_id))
    shut_down = _confirm_shutdowns(now)
    # Due time (start + the command's own delay + SLA) is computed in SQL, so the batch holds only due rows and
    # never stalls behind open rows that are not yet due.
    due = (
        AgentCommand.objects.filter(status__in=(S.ACKED, S.REBOOT_PENDING))
        .annotate(
            due_at=ExpressionWrapper(
                Coalesce("reboot_pending_at", "acked_at")
                + _delay_seconds() * timedelta(seconds=1)
                + Case(
                    When(action__in=SOFTWARE_ACTIONS, then=Value(SOFTWARE_SLA)),
                    default=Value(REBOOT_SLA),
                    output_field=DurationField(),
                ),
                output_field=DateTimeField(),
            )
        )
        .filter(due_at__lte=now)
        .order_by("due_at", "pk")
        .values_list("pk", "status")[:RECONCILE_BATCH]
    )
    timed_out = 0
    for pk, status in list(due):
        timed_out += AgentCommand.objects.filter(pk=pk, status=status).update(
            status=S.TIMED_OUT, completed_at=now, result_code="no_report", updated_at=now
        )
    counts = {
        "expired": expired,
        "requeued": requeued,
        "resigned": len(unsigned),
        "shut_down": shut_down,
        "timed_out": timed_out,
    }
    if any(counts.values()):
        logger.info("agent_command.reconciled", extra=counts)
    return counts


def purge_command_results(*, now: datetime | None = None, batch_size: int = PURGE_BATCH) -> int:
    """Clear ``result`` (process lists, logs, command output) on commands finished more than
    ``AGENT_COMMAND_RESULT_RETENTION_DAYS`` ago; the row and its audit fields stay. Returns how many were cleared.

    Bounded batches on ``agent_command_result_age_idx``; a cleared row no longer matches, so it is safe to run twice
    or concurrently. A retention of 0 or less turns the purge off.
    """
    days = settings.AGENT_COMMAND_RESULT_RETENTION_DAYS
    if days <= 0:
        return 0
    now = now or timezone.now()
    cutoff = now - timedelta(days=days)
    cleared = 0
    while True:
        ids = list(
            AgentCommand.objects.filter(result__isnull=False, completed_at__lt=cutoff)
            .order_by("completed_at")
            .values_list("pk", flat=True)[:batch_size]
        )
        if not ids:
            break
        cleared += AgentCommand.objects.filter(pk__in=ids, result__isnull=False).update(result=None, updated_at=now)
        if len(ids) < batch_size:
            break
    if cleared:
        logger.info("agent_command.results_purged", extra={"cleared": cleared, "retention_days": days})
    return cleared


def _delay_seconds():
    """The command's warning delay in SQL; 0 for actions without one."""
    return Coalesce(Cast(KeyTextTransform("delay_seconds", "params"), IntegerField()), Value(0))


def _confirm_shutdowns(now: datetime) -> int:
    """Shutdowns whose agent went quiet after the warning ran out: the computer is off, so they succeeded.

    A computer that keeps sending heartbeats is left to the agent's own ``failed`` report or the timeout.
    """
    deadline = ExpressionWrapper(
        F("reboot_pending_at") + _delay_seconds() * timedelta(seconds=1), output_field=DateTimeField()
    )
    due = list(
        AgentCommand.objects.filter(action=A.SHUTDOWN, status=S.REBOOT_PENDING)
        .annotate(deadline=deadline)
        .filter(deadline__lte=now - SHUTDOWN_CONFIRM_AFTER)
        .filter(
            Q(agent__last_seen_at__isnull=True)
            | Q(agent__last_seen_at__lte=F("deadline") + SHUTDOWN_HEARTBEAT_TOLERANCE)
        )
        .order_by("deadline", "pk")
        .values_list("pk", flat=True)[:RECONCILE_BATCH]
    )
    confirmed = 0
    for pk in due:
        confirmed += AgentCommand.objects.filter(pk=pk, status=S.REBOOT_PENDING).update(
            status=S.SUCCEEDED, completed_at=now, result_code="went_offline", updated_at=now
        )
    return confirmed


def _batch(condition: Q) -> list[UUID]:
    return list(AgentCommand.objects.filter(condition).order_by("pk").values_list("pk", flat=True)[:RECONCILE_BATCH])


@transaction.atomic
def _update_batch(condition: Q, **values: Any) -> int:
    """Update a batch of commands. It never waits for a row lock, so it cannot deadlock with the cancellation of a
    software batch, which holds several; a command that is locked now is left for the next run."""
    rows = AgentCommand.objects.select_for_update(skip_locked=True).filter(condition).order_by("pk")
    ids = list(rows.values_list("pk", flat=True)[:RECONCILE_BATCH])
    return AgentCommand.objects.filter(pk__in=ids).update(**values)


def _validate_command(command: QueueCommandInput, *, is_draft: bool = False) -> tuple[ActionRule, dict[str, Any]]:
    """Check the action and its parameters; return its rule and the parameters to sign (defaults filled in).

    ``is_draft``: the files of an installation have not been looked up yet.
    """
    rule = ACTION_RULES.get(command.action)
    if rule is None:
        raise ValidationFailed("One or more fields are invalid.", details={"action": "Unknown action."})
    errors: dict[str, str] = {}
    given = {
        name
        for name, value in (
            ("delay_seconds", command.delay_seconds),
            ("notify_message", command.notify_message),
            ("lines", command.lines),
            ("shell", command.shell),
            ("command_line", command.command_line),
            ("timeout_seconds", command.timeout_seconds),
            ("package_name", command.package_name),
            ("version", command.version),
            ("files", command.files),
        )
        if value is not None
    }
    for name in sorted(given - rule.params):
        errors[name] = f"Not a parameter of {command.action}."
    params: dict[str, Any] = {}
    if "delay_seconds" in rule.params:
        delay = DEFAULT_DELAY_SECONDS if command.delay_seconds is None else command.delay_seconds
        if not MIN_DELAY_SECONDS <= delay <= MAX_DELAY_SECONDS:
            errors["delay_seconds"] = f"Must be between {MIN_DELAY_SECONDS} and {MAX_DELAY_SECONDS}."
        params["delay_seconds"] = delay
    if "notify_message" in rule.params and command.notify_message:
        if len(command.notify_message) > MAX_NOTIFY_MESSAGE:
            errors["notify_message"] = f"At most {MAX_NOTIFY_MESSAGE} characters."
        params["notify_message"] = command.notify_message
    if "lines" in rule.params:
        lines = DEFAULT_LOG_LINES if command.lines is None else command.lines
        if not MIN_LOG_LINES <= lines <= MAX_LOG_LINES:
            errors["lines"] = f"Must be between {MIN_LOG_LINES} and {MAX_LOG_LINES}."
        params["lines"] = lines
    if "shell" in rule.params:
        shell = DEFAULT_SHELL if command.shell is None else command.shell
        if shell not in SHELLS:
            errors["shell"] = f"Must be one of: {', '.join(SHELLS)}."
        params["shell"] = shell
    if "command_line" in rule.params:
        line = command.command_line or ""
        if not line.strip():
            errors["command_line"] = "Required."
        elif len(line) > MAX_COMMAND_LINE:
            errors["command_line"] = f"At most {MAX_COMMAND_LINE} characters."
        elif "\x00" in line:
            errors["command_line"] = "Must not contain NUL characters."
        params["command_line"] = line
    if "timeout_seconds" in rule.params:
        timeout = DEFAULT_COMMAND_TIMEOUT_SECONDS if command.timeout_seconds is None else command.timeout_seconds
        if not MIN_COMMAND_TIMEOUT_SECONDS <= timeout <= MAX_COMMAND_TIMEOUT_SECONDS:
            errors["timeout_seconds"] = (
                f"Must be between {MIN_COMMAND_TIMEOUT_SECONDS} and {MAX_COMMAND_TIMEOUT_SECONDS}."
            )
        params["timeout_seconds"] = timeout
    if "package_name" in rule.params:
        name = command.package_name or ""
        if not is_package_name(name):
            errors["package_name"] = "Required: a package name from the repository."
        elif name.lower() in PROTECTED_PACKAGES:
            errors["package_name"] = f"{name} keeps this computer connected to Lab Mango and cannot be changed here."
        params["package_name"] = name
    if "version" in rule.params:
        if not is_version(command.version or ""):
            errors["version"] = "Required: a version from the repository."
        params["version"] = command.version
    if "files" in rule.params and not is_draft:
        params["files"] = list(command.files or ())
        if not _are_package_files(params["files"], params["package_name"], params["version"]):
            errors["package_name"] = "The files of this package cannot be determined."
    if not MIN_TTL_SECONDS <= command.ttl_seconds <= MAX_TTL_SECONDS:
        errors["ttl_seconds"] = f"Must be between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS}."
    reason = command.reason.strip()
    if command.override_active_session and not rule.affects_user:
        errors["is_booking_override"] = f"{command.action} does not affect the signed-in user; no override needed."
    elif command.override_active_session and not reason:
        errors["reason"] = "Required when is_booking_override is true."
    if rule.reason_required and not reason:
        errors["reason"] = f"Required for {command.action}."
    if len(command.reason) > MAX_REASON:
        errors["reason"] = f"At most {MAX_REASON} characters."
    if errors:
        raise ValidationFailed("One or more fields are invalid.", details=errors)
    return rule, params


def _are_package_files(files: list[Any], name: str, version: str | None) -> bool:
    """Whether ``files`` is what the software catalog makes: the requested package first, then its dependencies."""
    if not 1 <= len(files) <= MAX_FILES:
        return False
    for item in files:
        if not isinstance(item, dict) or set(item) != {"name", "version", "sha512"}:
            return False
        if not all(isinstance(value, str) for value in item.values()):
            return False
        if not is_package_name(item["name"]) or item["name"].lower() in PROTECTED_PACKAGES:
            return False
        if not is_version(item["version"]) or not _SHA512.fullmatch(item["sha512"]):
            return False
    if len({item["name"].lower() for item in files}) != len(files):
        return False
    return files[0]["name"] == name and files[0]["version"] == version


_RESULT_SHAPE: dict[str, dict[str, tuple[type, ...]]] = {
    A.COLLECT_LOGS: {"lines": (list,)},
    A.LIST_PROCESSES: {"processes": (list,)},
    A.RUN_COMMAND: {"stdout": (str,), "stderr": (str,), "exit_code": (int, type(None))},
    A.INSTALL_SOFTWARE: {"output": (str,), "exit_code": (int, type(None))},
    A.REMOVE_SOFTWARE: {"output": (str,), "exit_code": (int, type(None))},
}


# Everything else in a result is dropped.
_OPTIONAL_RESULT_KEYS = frozenset({"is_truncated", "is_timed_out", "is_reboot_required", "duration_ms"})


def _signing_refusal(command: AgentCommand) -> str | None:
    """Why the signer must not sign this row, or None. Re-checks what the API checked when it was queued.

    ``request_mac`` proves the application wrote the row, so database access alone is not enough to get a command
    signed. The other checks catch application bugs and changes since then (agent suspended, permission removed).
    """
    if not signing.request_mac_is_valid(command):
        return "row was not written by the API"
    now = timezone.now()
    if command.created_at > now + SIGNER_CLOCK_TOLERANCE:
        return "created in the future"
    if command.expires_at > now + timedelta(seconds=MAX_TTL_SECONDS) + SIGNER_CLOCK_TOLERANCE:
        return "expires too late"
    rule = ACTION_RULES.get(command.action)
    if rule is None:
        return "unknown action"
    params = command.params if isinstance(command.params, dict) else None
    if params is None or set(params) - rule.params:
        return "parameters the action does not take"
    try:
        _, expected = _validate_command(
            QueueCommandInput(
                agent_id=command.agent_id,
                action=command.action,
                delay_seconds=params.get("delay_seconds"),
                notify_message=params.get("notify_message"),
                lines=params.get("lines"),
                shell=params.get("shell"),
                command_line=params.get("command_line"),
                timeout_seconds=params.get("timeout_seconds"),
                package_name=params.get("package_name"),
                version=params.get("version"),
                files=_stored_files(params),
                ttl_seconds=_requested_ttl(command),
                override_active_session=command.override_active_session,
                reason=command.reason,
            )
        )
    except ValidationFailed:
        return "parameters or reason fail the action's rules"
    if expected != params:
        return "parameters differ from what the API would sign"
    if command.agent.state != AgentIdentity.State.ACTIVE:
        return "agent is not active"
    author = command.created_by
    if author is None or not author.is_active or not has_permission(author, LabsPermission.AGENT_MANAGE):
        return "author does not hold agent.manage"
    return None


def _stored_files(params: dict[str, Any]) -> tuple[Any, ...] | None:
    files = params.get("files")
    if files is None:
        return None
    return tuple(files) if isinstance(files, list) else ()


def _requested_ttl(command: AgentCommand) -> int:
    """The TTL the API was asked for. ``expires_at`` counts from the request's whole second, ``created_at`` is set
    a moment later (with microseconds, perhaps in the next second), so up to 2 s are missing: round up into range."""
    seconds = math.ceil((command.expires_at - command.created_at).total_seconds())
    return MIN_TTL_SECONDS if MIN_TTL_SECONDS - 2 <= seconds < MIN_TTL_SECONDS else seconds


def _storable(value: Any) -> Any:
    """``value`` without NUL characters, which ``jsonb`` cannot store. (The request parser has already refused lone
    surrogates and deep nesting.)"""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_storable(item) for item in value]
    if isinstance(value, dict):
        return {_storable(key): _storable(item) for key, item in value.items()}
    return value


def _validate_result(
    rule: ActionRule, action: str, target: str, result: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The result to store. A read action's ``succeeded`` carries one (a command line's ``failed`` may too); no
    other report does. Shape checks only; size measured as PostgreSQL does (``agent_command_result_bounded``).
    """
    allowed = rule.returns_result and (target == S.SUCCEEDED or (target == S.FAILED and rule.result_on_failure))
    if not allowed:
        if result is not None:
            raise ValidationFailed("This report does not carry a result.", code="validation_failed")
        return None
    if result is None and target == S.FAILED:
        return None
    if not isinstance(result, dict):
        raise ValidationFailed("result is required for this report.", code="validation_failed")
    kept = _OPTIONAL_RESULT_KEYS | _RESULT_SHAPE[action].keys()
    result = _storable({key: value for key, value in result.items() if key in kept})
    try:
        # Default separators: jsonb::text also puts a space after each "," and ":".
        size = len(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except ValueError as error:  # Infinity (also from 1e999) and NaN are not JSON; jsonb refuses them
        raise ValidationFailed("result holds a number that cannot be stored.", code="validation_failed") from error
    if size > MAX_RESULT_CHARS:
        raise ValidationFailed(f"result is larger than {MAX_RESULT_CHARS} characters.", code="validation_failed")
    for key, kinds in _RESULT_SHAPE[action].items():
        value = result.get(key)
        if key not in result or not isinstance(value, kinds) or isinstance(value, bool):
            raise ValidationFailed(f"result.{key} has the wrong type.", code="validation_failed")
    return result


def _announce_finished(command: AgentCommand) -> None:
    """Tell the features that wait for this computer, after commit. Best effort: they also check by themselves."""
    agent_id = command.agent_id
    transaction.on_commit(lambda: command_finished.send_robust(sender=AgentCommand, agent_id=agent_id))


def _enqueue_signing(command_id: str) -> None:
    from .tasks import sign_command_task

    sign_command_task.apply_async(args=[command_id], queue=settings.AGENT_COMMAND_SIGNER_QUEUE)


__all__ = [
    "REPORTABLE_STATUSES",
    "SOFTWARE_ACTIONS",
    "authorize_package_download",
    "cancel_command",
    "dispatch_pending_commands",
    "ACTION_RULES",
    "queue_command",
    "reconcile_commands",
    "report_command",
    "sign_command",
]
