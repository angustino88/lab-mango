"""Read-only selectors for the monitoring event feature."""
from __future__ import annotations

from datetime import datetime

from django.db.models import Prefetch, QuerySet

from core.labs.features.monitoring.exceptions import MonitoringEventNotFound, MonitoringExportTooLarge
from core.labs.models import MonitoringEvent
from core.labs.models.resource.equipment.assignment import EquipmentAssignment

# Most events one export returns; a larger match is refused (PRF-3), never cut short.
MAX_EXPORT_EVENTS = 10_000
# The computer and what ``technical_user`` reads from its computing profile.
EVENT_RELATIONS = "computer__computing_profile__technical_user"


def _events() -> QuerySet[MonitoringEvent]:
    """Load what the event representation reads, so a page or an export is a fixed number of queries."""
    return MonitoringEvent.objects.select_related(EVENT_RELATIONS).prefetch_related(
        Prefetch(
            "computer__bench_assignments",
            queryset=EquipmentAssignment.objects.filter(unassigned_at__isnull=True).select_related("bench"),
            to_attr="current_bench_assignments",
        )
    )


def list_monitoring_events(
    *,
    computer_id: int | None = None,
    computer_sku: str | None = None,
    action: str | None = None,
    subject_type: str | None = None,
    bench_id: int | None = None,
    occurred_after: datetime | None = None,
    occurred_before: datetime | None = None,
    from_date: datetime | str | None = None,
    to_date: datetime | str | None = None,
) -> QuerySet[MonitoringEvent]:
    """Query list of MonitoringEvent records with optional filters.

    ``occurred_after`` is inclusive and ``occurred_before`` exclusive. ``from_date`` and ``to_date`` are the
    deprecated inclusive pair, kept for one release.
    """
    qs = _events()

    if computer_id is not None:
        qs = qs.filter(computer_id=computer_id)
    if computer_sku:
        qs = qs.filter(computer__sku=computer_sku)
    if action:
        qs = qs.filter(action=action)
    if subject_type:
        qs = qs.filter(subject_type=subject_type)
    if bench_id is not None:
        qs = qs.filter(
            computer__bench_assignments__bench_id=bench_id,
            computer__bench_assignments__unassigned_at__isnull=True,
        )
    if occurred_after is not None:
        qs = qs.filter(occurred_at__gte=occurred_after)
    if occurred_before is not None:
        qs = qs.filter(occurred_at__lt=occurred_before)
    if from_date:
        qs = qs.filter(occurred_at__gte=from_date)
    if to_date:
        qs = qs.filter(occurred_at__lte=to_date)

    return qs.order_by("-occurred_at", "-id")


def export_monitoring_events(**filters) -> list[MonitoringEvent]:
    """The events ``list_monitoring_events`` matches, at most ``MAX_EXPORT_EVENTS`` of them.

    Raises ``MonitoringExportTooLarge`` (422) when more match, so a spreadsheet never misses rows silently.
    """
    events = list(list_monitoring_events(**filters)[: MAX_EXPORT_EVENTS + 1])
    if len(events) > MAX_EXPORT_EVENTS:
        raise MonitoringExportTooLarge(
            f"This export holds more than {MAX_EXPORT_EVENTS} events. Narrow the period, computer or bench."
        )
    return events


def get_monitoring_event(*, event_id: int) -> MonitoringEvent:
    """Retrieve a single MonitoringEvent by ID."""
    event = _events().filter(pk=event_id).first()
    if not event:
        raise MonitoringEventNotFound(f"Monitoring event with ID {event_id} not found.")
    return event


__all__ = ["MAX_EXPORT_EVENTS", "export_monitoring_events", "get_monitoring_event", "list_monitoring_events"]
