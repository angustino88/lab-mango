"""Take a resource out of service through a ticket, record the repair, verify it, and put it back in use.

The resource's condition is the labs downtime window and the evidence is the labs service record; this module only
drives them through the labs public commands, in the ticket's transaction.
Lock order: ticket, outage, then whatever the labs command locks.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.labs.features.downtime.public import (
    DowntimeActionInput,
    DowntimeNotAllowed,
    ScheduleDowntimeInput,
    end_downtime,
    list_downtimes,
    schedule_downtime,
)
from core.labs.features.maintenance.public import RecordServiceInput, list_service_records, record_service
from core.service_desk.contracts import ActivityEventType, OutageStatus, ResourceType, SystemState
from core.service_desk.exceptions import (
    InvalidConfigurationError,
    InvalidFieldValueError,
    InvalidOutageTransitionError,
    PermissionDeniedError,
    RecordNotFoundError,
    ResourceAlreadyOutOfServiceError,
)
from core.service_desk.features.tickets.application.notifications import queue_ticket_notifications
from core.service_desk.features.tickets.application.policies import can_manage_outages
from core.service_desk.features.tickets.application.shared import actor_display_name, get_ticket_for_actor
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.outage import TicketResourceOutage
from core.service_desk.models.ticket import Ticket

#: Licenses have no condition; every other linked resource can be out of service.
OUTAGE_RESOURCE_TYPES = frozenset(t.value for t in ResourceType if t is not ResourceType.LICENSE)
_OPEN_CONSTRAINT = "one_open_outage_per_resource"


@dataclass(frozen=True, slots=True)
class StartOutageInput:
    ticket_key: str
    resource_type: str
    resource_id: str
    reason: str
    cancel_conflicting_bookings: bool = False


@dataclass(frozen=True, slots=True)
class RecordRepairInput:
    ticket_key: str
    outage_id: int
    notes: str


@dataclass(frozen=True, slots=True)
class VerifyRepairInput:
    ticket_key: str
    outage_id: int
    is_passed: bool
    notes: str = ""
    #: Labs service record written as evidence when the check passed.
    service_kind: str = "inspection"
    next_due_at: datetime | None = None
    certificate_no: str = ""


@dataclass(frozen=True, slots=True)
class CancelOutageInput:
    ticket_key: str
    outage_id: int
    reason: str


def _lock_ticket(ticket_key: str, actor: Any) -> Ticket:
    ticket = get_ticket_for_actor(
        ticket_key, actor, lock=True, select_related=("status", "team", "requester", "assignee")
    )
    if not can_manage_outages(actor):
        raise PermissionDeniedError("Only lab coordinators and administrators can take a resource out of service.")
    return ticket


def _lock_outage(ticket: Ticket, outage_id: int) -> TicketResourceOutage:
    outage = TicketResourceOutage.objects.select_for_update().filter(pk=outage_id, ticket=ticket).first()
    if outage is None:
        raise RecordNotFoundError(f"Outage {outage_id} not found.")
    return outage


def _record(
    ticket: Ticket, outage: TicketResourceOutage, event: ActivityEventType, actor: Any, **payload: Any
) -> None:
    """History row, plus the version bump that makes a concurrent resolve re-read the outage state."""
    Ticket.objects.filter(pk=ticket.pk).update(version=ticket.version + 1)
    ticket.version += 1
    TicketActivity.objects.create(
        ticket=ticket,
        event_type=event.value,
        actor=actor,
        actor_name=actor_display_name(actor),
        payload={
            "outage_id": outage.pk,
            "resource_type": outage.resource_type,
            "resource_id": outage.resource_id,
            **payload,
        },
    )


def _current_windows(resource_type: str, resource_id: str) -> Any:
    return list_downtimes(resource_type=resource_type, resource_id=int(resource_id), state="current")


def _window_end(outage: TicketResourceOutage) -> datetime:
    """When the labs window really ended; now when the window is gone."""
    now = timezone.now()
    window = list_downtimes().filter(pk=outage.downtime_id).first()
    if window is None:
        return now
    ends = [moment for moment in (window.ends_at, window.cancelled_at) if moment is not None]
    return max(outage.started_at, min([now, *ends]))


def _release_stale_outage(resource_type: str, resource_id: str, *, actor: Any) -> None:
    """Close an open outage whose downtime window was already ended on the labs screens; refuse a real one.

    The other ticket is locked without waiting, so two tickets can never wait for each other.
    """
    open_outage = TicketResourceOutage.objects.filter(
        resource_type=resource_type, resource_id=resource_id, ended_at__isnull=True
    ).first()
    if open_outage is None:
        return
    message = "This resource is already out of service through a ticket."
    if _current_windows(resource_type, resource_id).filter(pk=open_outage.downtime_id).exists():
        raise ResourceAlreadyOutOfServiceError(message)
    ticket = Ticket.objects.select_for_update(skip_locked=True).filter(pk=open_outage.ticket_id).first()
    if ticket is None:
        raise ResourceAlreadyOutOfServiceError(message)
    stale = _lock_outage(ticket, open_outage.pk)
    if stale.ended_at is not None:
        return
    stale.status = OutageStatus.RELEASED.value
    stale.ended_at = _window_end(stale)
    stale.save(update_fields=["status", "ended_at"])
    _record(ticket, stale, ActivityEventType.OUTAGE_RELEASED, actor)


def _end_window(downtime_id: int, *, actor: Any) -> None:
    """End the downtime window. Someone may already have ended, cancelled or removed it on the labs screens."""
    try:
        with transaction.atomic():
            end_downtime(DowntimeActionInput(downtime_id), actor=actor)
    except DowntimeNotAllowed, ObjectDoesNotExist:
        return


def start_outage(command: StartOutageInput, *, actor: Any) -> TicketResourceOutage:
    """Take a linked resource out of service now. Overlapping bookings are refused or cancelled (labs rule RS4)."""
    reason = command.reason.strip()
    if command.resource_type not in OUTAGE_RESOURCE_TYPES:
        raise InvalidFieldValueError("Only a room, station, bench or equipment unit can be out of service.")
    if not reason:
        raise InvalidFieldValueError("Describe the problem.")
    with transaction.atomic():
        ticket = _lock_ticket(command.ticket_key, actor)
        if ticket.status.system_state == SystemState.DONE.value:
            raise InvalidOutageTransitionError("Reopen the ticket before taking a resource out of service.")
        if not ticket.resource_links.filter(
            resource_type=command.resource_type, resource_id=command.resource_id, is_active=True
        ).exists():
            raise InvalidFieldValueError("Link the resource to the ticket first.")
        _release_stale_outage(command.resource_type, command.resource_id, actor=actor)
        window = schedule_downtime(
            ScheduleDowntimeInput(
                resource_type=command.resource_type,
                resource_id=int(command.resource_id),
                condition="out_of_service",
                reason="fault",
                notes=f"[{ticket.key}] {reason}",
                cancel_conflicting_bookings=command.cancel_conflicting_bookings,
            ),
            actor=actor,
        )
        try:
            with transaction.atomic():
                outage = TicketResourceOutage.objects.create(
                    ticket=ticket,
                    resource_type=command.resource_type,
                    resource_id=command.resource_id,
                    reason=reason,
                    downtime_id=window.pk,
                    started_at=window.starts_at,
                    started_by=actor,
                )
        except IntegrityError as error:
            if getattr(getattr(error.__cause__, "diag", None), "constraint_name", None) != _OPEN_CONSTRAINT:
                raise
            raise ResourceAlreadyOutOfServiceError(
                "This resource is already out of service through a ticket."
            ) from error
        _record(ticket, outage, ActivityEventType.OUTAGE_STARTED, actor, reason=reason)
    return outage


def record_repair(command: RecordRepairInput, *, actor: Any) -> TicketResourceOutage:
    """Mark the repair as finished. The resource stays out of service until someone verifies it."""
    notes = command.notes.strip()
    if not notes:
        raise InvalidFieldValueError("Describe what was repaired.")
    with transaction.atomic():
        ticket = _lock_ticket(command.ticket_key, actor)
        outage = _lock_outage(ticket, command.outage_id)
        if outage.status == OutageStatus.REPAIRED.value:
            return outage
        if outage.status != OutageStatus.OUT_OF_SERVICE.value:
            raise InvalidOutageTransitionError("This outage is finished.")
        outage.status = OutageStatus.REPAIRED.value
        outage.repaired_at = timezone.now()
        outage.repaired_by = actor
        outage.repair_notes = notes
        outage.save(update_fields=["status", "repaired_at", "repaired_by", "repair_notes"])
        _record(ticket, outage, ActivityEventType.OUTAGE_REPAIRED, actor, notes=notes)
        queue_ticket_notifications(ticket, "repair_ready", actor)
    return outage


def _next_due_at(command: VerifyRepairInput, outage: TicketResourceOutage, now: datetime) -> datetime | None:
    """Keep the resource's service schedule: the newest record of a kind decides when the next one is due."""
    if command.next_due_at is not None:
        return command.next_due_at
    latest = list_service_records(
        resource_type=outage.resource_type, resource_id=int(outage.resource_id), kind=command.service_kind
    ).first()
    due = latest.next_due_at if latest is not None else None
    if due is not None and due <= now:
        raise InvalidConfigurationError(
            "next_due_at",
            f"The {command.service_kind.replace('_', ' ')} of this resource is overdue. Enter its next due date.",
            detail_code="required",
        )
    return due


def verify_repair(command: VerifyRepairInput, *, actor: Any) -> TicketResourceOutage:
    """Passed: write the service record and put the resource back in use. Failed: back to repair, still out."""
    notes = command.notes.strip()
    if not command.is_passed and not notes:
        raise InvalidFieldValueError("Describe why the check failed.")
    with transaction.atomic():
        ticket = _lock_ticket(command.ticket_key, actor)
        outage = _lock_outage(ticket, command.outage_id)
        if command.is_passed and outage.status == OutageStatus.RETURNED.value:
            return outage
        if outage.status != OutageStatus.REPAIRED.value:
            raise InvalidOutageTransitionError("Record the repair before verifying it.")
        now = timezone.now()
        outage.verified_at = now
        outage.verified_by = actor
        outage.verification_notes = notes
        changed = ["status", "verified_at", "verified_by", "verification_notes"]
        if command.is_passed:
            record_service(
                RecordServiceInput(
                    resource_type=outage.resource_type,
                    resource_id=int(outage.resource_id),
                    kind=command.service_kind,
                    performed_at=now,
                    result="pass",
                    next_due_at=_next_due_at(command, outage, now),
                    certificate_no=command.certificate_no,
                    notes=f"[{ticket.key}] Repair: {outage.repair_notes}\nCheck: {notes or 'passed'}"[:2000],
                ),
                actor=actor,
            )
            _end_window(outage.downtime_id, actor=actor)
            if _current_windows(outage.resource_type, outage.resource_id).exists():
                raise InvalidOutageTransitionError(
                    "Another downtime on the lab screens still covers this resource. End that one first."
                )
            outage.status = OutageStatus.RETURNED.value
            outage.ended_at = now
            changed.append("ended_at")
        else:
            outage.status = OutageStatus.OUT_OF_SERVICE.value
        outage.save(update_fields=changed)
        _record(ticket, outage, ActivityEventType.OUTAGE_VERIFIED, actor, is_passed=command.is_passed, notes=notes)
        queue_ticket_notifications(ticket, "repair_verified", actor, {"is_passed": command.is_passed})
    return outage


def cancel_outage(command: CancelOutageInput, *, actor: Any) -> TicketResourceOutage:
    """The resource was never faulty: end the downtime without a repair record."""
    reason = command.reason.strip()
    if not reason:
        raise InvalidFieldValueError("Tell why the outage was a mistake.")
    with transaction.atomic():
        ticket = _lock_ticket(command.ticket_key, actor)
        outage = _lock_outage(ticket, command.outage_id)
        if outage.status == OutageStatus.CANCELLED.value:
            return outage
        if outage.ended_at is not None:
            raise InvalidOutageTransitionError("The resource is already back in use.")
        _end_window(outage.downtime_id, actor=actor)
        outage.status = OutageStatus.CANCELLED.value
        outage.ended_at = timezone.now()
        outage.save(update_fields=["status", "ended_at"])
        _record(ticket, outage, ActivityEventType.OUTAGE_CANCELLED, actor, reason=reason)
    return outage
