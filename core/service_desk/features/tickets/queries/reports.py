"""Management report of the service desk: SLA compliance, reopen rate, backlog age and problem resources."""

from datetime import timedelta
from typing import Any

from django.db.models import Count, F, Max, Q, Sum, Value
from django.db.models.functions import Coalesce, Greatest, Now, TruncWeek
from django.utils import timezone

from core.service_desk.contracts import NON_SLA_TICKET_TYPES, OutageStatus, SystemState
from core.service_desk.models.outage import TicketResourceOutage
from core.service_desk.models.resource_link import TicketResourceLink
from core.service_desk.models.ticket import Ticket

TOP_ROWS = 10
#: (code, label, youngest day, first day of the next bucket)
AGE_BUCKETS = (
    ("under_2_days", "Under 2 days", 0, 2),
    ("2_to_7_days", "2 to 7 days", 2, 7),
    ("7_to_30_days", "7 to 30 days", 7, 30),
    ("over_30_days", "Over 30 days", 30, None),
)


def _percent(part: int, whole: int) -> float | None:
    return round(part / whole * 100, 1) if whole else None


def _compliance(met: int, total: int) -> dict[str, Any]:
    return {"total": total, "met": met, "breached": total - met, "compliance_percent": _percent(met, total)}


def _sla(tickets: Any, *, done_field: str, due_field: str, breached_field: str, since: Any) -> dict[str, Any]:
    met = Q(**{f"{done_field}__lte": F(due_field), f"{breached_field}__isnull": True})
    row = (
        tickets.exclude(ticket_type__in=NON_SLA_TICKET_TYPES)
        .filter(
            Q(**{f"{done_field}__gte": since}) | Q(**{f"{done_field}__isnull": True, f"{breached_field}__gte": since}),
            **{f"{due_field}__isnull": False},
        )
        .aggregate(total=Count("id"), met=Count("id", filter=met))
    )
    return _compliance(row["met"], row["total"])


def get_service_desk_report(*, days: int = 90, team_id: int | None = None) -> dict[str, Any]:
    """Aggregates over the last ``days`` days; a fixed number of queries. The caller restricts it to agents."""
    now = timezone.now()
    since = now - timedelta(days=days)
    tickets = Ticket.objects.all()
    if team_id is not None:
        tickets = tickets.filter(team_id=team_id)

    resolved = tickets.filter(resolved_at__gte=since).aggregate(
        total=Count("id"), reopened=Count("id", filter=Q(reopen_count__gt=0))
    )
    backlog_qs = tickets.exclude(status__system_state=SystemState.DONE.value)
    counts = backlog_qs.aggregate(
        **{
            f"bucket_{index}": Count(
                "id",
                filter=Q(created_at__lte=now - timedelta(days=youngest))
                & (Q(created_at__gt=now - timedelta(days=limit)) if limit else Q()),
            )
            for index, (_, _, youngest, limit) in enumerate(AGE_BUCKETS)
        },
        total=Count("id"),
    )

    created_by_week = dict(
        tickets.filter(created_at__gte=since)
        .annotate(week=TruncWeek("created_at"))
        .values_list("week")
        .annotate(n=Count("id"))
        .order_by("week")
    )
    resolved_by_week = dict(
        tickets.filter(resolved_at__gte=since)
        .annotate(week=TruncWeek("resolved_at"))
        .values_list("week")
        .annotate(n=Count("id"))
        .order_by("week")
    )
    first_day = timezone.localdate(since)
    first_week = first_day - timedelta(days=first_day.weekday())
    created = {timezone.localtime(week).date(): n for week, n in created_by_week.items()}
    done = {timezone.localtime(week).date(): n for week, n in resolved_by_week.items()}
    weeks = []
    week = first_week
    while week <= timezone.localdate(now):
        weeks.append({"week_start_date": week, "created": created.get(week, 0), "resolved": done.get(week, 0)})
        week += timedelta(days=7)

    by_category = list(
        tickets.filter(created_at__gte=since)
        .values("category_id", "category__name")
        .annotate(count=Count("id"))
        .order_by("-count", "category__name")[:TOP_ROWS]
    )

    return {
        "window_days": days,
        "response_sla": _sla(
            tickets,
            done_field="first_response_at",
            due_field="response_due_at",
            breached_field="response_breached_at",
            since=since,
        ),
        "resolution_sla": _sla(
            tickets,
            done_field="resolved_at",
            due_field="resolution_due_at",
            breached_field="resolution_breached_at",
            since=since,
        ),
        "resolved_count": resolved["total"],
        "reopened_count": resolved["reopened"],
        "reopen_rate_percent": _percent(resolved["reopened"], resolved["total"]),
        "backlog_count": counts["total"],
        "backlog_age": [
            {"code": code, "label": label, "count": counts[f"bucket_{index}"]}
            for index, (code, label, _, _) in enumerate(AGE_BUCKETS)
        ],
        "weeks": weeks,
        "by_category": [
            {"category_id": row["category_id"], "name": row["category__name"], "count": row["count"]}
            for row in by_category
        ],
        "problem_resources": _problem_resources(tickets, since=since),
    }


def _problem_resources(tickets: Any, *, since: Any) -> list[dict[str, Any]]:
    """Resources with the most tickets in the window, with their outages and hours out of service."""
    links = list(
        TicketResourceLink.objects.filter(is_active=True, ticket__in=tickets.filter(created_at__gte=since))
        .values("resource_type", "resource_id")
        .annotate(ticket_count=Count("ticket_id", distinct=True), newest_link=Max("id"))
        .order_by("-ticket_count", "resource_type", "resource_id")[:TOP_ROWS]
    )
    if not links:
        return []
    names = dict(
        TicketResourceLink.objects.filter(pk__in=[row["newest_link"] for row in links]).values_list(
            "pk", "snapshot__name"
        )
    )
    wanted = Q()
    for row in links:
        wanted |= Q(resource_type=row["resource_type"], resource_id=row["resource_id"])
    still_out_in_window = Q(ended_at__isnull=True) | Q(ended_at__gt=since)
    outages = {
        (row["resource_type"], row["resource_id"]): row
        for row in TicketResourceOutage.objects.filter(wanted, still_out_in_window, ticket__in=tickets)
        .exclude(status=OutageStatus.CANCELLED.value)
        .values("resource_type", "resource_id")
        .annotate(
            outage_count=Count("id"), out_for=Sum(Coalesce("ended_at", Now()) - Greatest("started_at", Value(since)))
        )
        .order_by()
    }
    result = []
    for row in links:
        outage = outages.get((row["resource_type"], row["resource_id"]))
        result.append(
            {
                "resource_type": row["resource_type"],
                "resource_id": row["resource_id"],
                "name": names.get(row["newest_link"]) or f"{row['resource_type']} #{row['resource_id']}",
                "ticket_count": row["ticket_count"],
                "outage_count": outage["outage_count"] if outage else 0,
                "out_of_service_hours": round(outage["out_for"].total_seconds() / 3600, 1) if outage else 0.0,
            }
        )
    return result
