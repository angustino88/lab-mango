"""SLA engine: deadline computation, clock pause/resume, and live SLA state.

Clocks count the time of the desk's ``WorkCalendar``: working hours when they are switched on, else 24/7. A status with
``pauses_sla=True`` (e.g. *Waiting for Customer*) or a missing approval freezes the clocks; on resume every pending
deadline is pushed out by the paused (working) time, so ``response_due_at`` / ``resolution_due_at`` always hold the
*effective* deadline.
"""

from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone

from core.service_desk.contracts import NON_SLA_TICKET_TYPES, SlaState, SystemState
from core.service_desk.features.tickets.application.business_time import (
    ALWAYS_OPEN,
    ZERO,
    WorkCalendar,
    configured_calendar,
    work_calendar,
)
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.ticket import Ticket


def ticket_calendar(ticket: Ticket, working_hours: WorkCalendar | None = None) -> WorkCalendar:
    """The calendar the ticket's clocks were started with, so switching working hours on or off never distorts them.

    ``working_hours`` is ``configured_calendar(settings)`` when the caller already has it.
    """
    if not ticket.is_sla_in_working_hours:
        return ALWAYS_OPEN
    return working_hours if working_hours is not None else configured_calendar(ServiceDeskSettings.get_solo())


def sla_applies(ticket_type: str, *, app_settings: ServiceDeskSettings | None = None) -> bool:
    """True when tickets of ``ticket_type`` run SLA clocks (SLA switched on and not a feedback-style type)."""
    if ticket_type in NON_SLA_TICKET_TYPES:
        return False
    return (app_settings or ServiceDeskSettings.get_solo()).sla_enabled


def compute_deadlines(
    priority: TicketPriority,
    *,
    start: datetime,
    paused_seconds: int = 0,
    enabled: bool | None = None,
    calendar: WorkCalendar | None = None,
) -> dict[str, datetime | None]:
    """Return ``{"response_due_at", "resolution_due_at"}`` for ``priority`` measured from ``start``."""
    if enabled is None or calendar is None:
        app_settings = ServiceDeskSettings.get_solo()
        enabled = app_settings.sla_enabled if enabled is None else enabled
        calendar = work_calendar(app_settings) if calendar is None else calendar
    if not enabled:
        return {"response_due_at": None, "resolution_due_at": None}

    def due(minutes: int | None) -> datetime | None:
        return calendar.add(start, timedelta(minutes=minutes, seconds=paused_seconds)) if minutes else None

    return {
        "response_due_at": due(priority.response_target_minutes),
        "resolution_due_at": due(priority.resolution_target_minutes),
    }


def resume_clock_updates(ticket: Ticket, *, now: datetime, calendar: WorkCalendar | None = None) -> dict[str, Any]:
    """Columns that restart a paused ticket's clocks: pending deadlines move out by the paused working time."""
    if ticket.sla_paused_at is None:
        return {}
    calendar = ticket_calendar(ticket, calendar)
    paused_for = calendar.elapsed(ticket.sla_paused_at, now)
    updates: dict[str, Any] = {
        "sla_paused_at": None,
        "sla_paused_seconds": ticket.sla_paused_seconds + int(paused_for.total_seconds()),
    }
    if ticket.response_due_at and ticket.first_response_at is None:
        updates["response_due_at"] = calendar.add(ticket.response_due_at, paused_for)
    if ticket.resolution_due_at:
        updates["resolution_due_at"] = calendar.add(ticket.resolution_due_at, paused_for)
    return updates


def apply_status_sla_transition(
    ticket: Ticket,
    from_status: TicketStatus,
    to_status: TicketStatus,
    *,
    now: datetime,
    calendar: WorkCalendar | None = None,
    hold: bool = False,
) -> tuple[dict[str, Any], str | None]:
    """Compute ticket column updates needed when moving between statuses.

    ``hold`` keeps the clocks frozen for a reason other than the status (approval not granted).
    Returns ``(updates, event)`` where ``event`` is ``"paused"``, ``"resumed"`` or ``None``.
    """
    updates: dict[str, Any] = {}
    if ticket.ticket_type in NON_SLA_TICKET_TYPES:
        # No clocks to pause or resume; leave the pause columns empty so stats and activity stay clean.
        return updates, None
    if to_status.pauses_sla and not from_status.pauses_sla and ticket.sla_paused_at is None:
        updates["sla_paused_at"] = now
        return updates, "paused"

    if not to_status.pauses_sla and not hold and ticket.sla_paused_at is not None:
        return resume_clock_updates(ticket, now=now, calendar=calendar), "resumed"
    return updates, None


def used_percent(
    *, base: datetime, due: datetime, paused_seconds: int, now: datetime, calendar: WorkCalendar
) -> float:
    """Share of the current clock's allowed time that is used, in percent.

    ``due = base + target + paused time``, so the target is recovered from the stored deadline. ``base`` is the clock's
    origin (creation, reopen or reclassification), which keeps a reopened ticket at 0 %.
    """
    target = calendar.elapsed(base, due) - timedelta(seconds=paused_seconds)
    if target <= ZERO and not calendar.is_always_open:
        # The working hours changed since and leave this clock none: measure it as plain time.
        return used_percent(base=base, due=due, paused_seconds=paused_seconds, now=now, calendar=ALWAYS_OPEN)
    if target <= ZERO:
        return 100.0
    return (target - calendar.elapsed(now, due)) / target * 100


def _window_state(
    *,
    base: datetime,
    paused_seconds: int,
    calendar: WorkCalendar,
    due: datetime | None,
    done_at: datetime | None,
    breached_at: datetime | None,
    paused_at: datetime | None,
    now: datetime,
    at_risk_percent: int,
) -> SlaState:
    if due is None:
        return SlaState.NONE
    if done_at is not None:
        return SlaState.BREACHED if (breached_at or done_at > due) else SlaState.MET
    if breached_at is not None or (paused_at or now) > due:
        return SlaState.BREACHED
    if paused_at is not None:
        return SlaState.PAUSED
    used = used_percent(base=base, due=due, paused_seconds=paused_seconds, now=now, calendar=calendar)
    if used >= at_risk_percent:
        return SlaState.AT_RISK
    return SlaState.OK


def sla_summary(
    ticket: Ticket,
    *,
    now: datetime | None = None,
    at_risk_percent: int | None = None,
    calendar: WorkCalendar | None = None,
) -> dict[str, Any]:
    """Live SLA health of a ticket (pure read, safe for serializers that pass both settings values)."""
    now = now or timezone.now()
    if at_risk_percent is None:
        at_risk_percent = ServiceDeskSettings.get_solo().sla_at_risk_percent
    calendar = ticket_calendar(ticket, calendar)
    paused = ticket.sla_paused_at is not None and ticket.ticket_type not in NON_SLA_TICKET_TYPES
    is_done = ticket.status.system_state == SystemState.DONE.value
    resolved_marker = ticket.resolved_at or (ticket.closed_at if is_done else None)

    response = _window_state(
        base=ticket.response_clock_base_at or ticket.created_at,
        paused_seconds=ticket.sla_paused_seconds,
        calendar=calendar,
        due=ticket.response_due_at,
        done_at=ticket.first_response_at,
        breached_at=ticket.response_breached_at,
        paused_at=ticket.sla_paused_at if paused else None,
        now=now,
        at_risk_percent=at_risk_percent,
    )
    resolution = _window_state(
        base=ticket.resolution_clock_base_at or ticket.created_at,
        paused_seconds=ticket.sla_paused_seconds,
        calendar=calendar,
        due=ticket.resolution_due_at,
        done_at=resolved_marker,
        breached_at=ticket.resolution_breached_at,
        paused_at=ticket.sla_paused_at if paused else None,
        now=now,
        at_risk_percent=at_risk_percent,
    )
    severity = [SlaState.BREACHED, SlaState.AT_RISK, SlaState.PAUSED, SlaState.OK, SlaState.MET, SlaState.NONE]
    overall = next((state for state in severity if state in (response, resolution)), SlaState.NONE)
    return {
        "state": overall.value,
        "response": {
            "state": response.value,
            "due_at": ticket.response_due_at,
            "breached_at": ticket.response_breached_at,
        },
        "resolution": {
            "state": resolution.value,
            "due_at": ticket.resolution_due_at,
            "breached_at": ticket.resolution_breached_at,
        },
        "paused": paused,
    }
