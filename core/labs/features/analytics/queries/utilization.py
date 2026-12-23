"""Read-only queries for laboratory utilization, equipment efficiency, and consumption."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from django.db.models import Count, Q
from django.utils import timezone

from core.labs.features.equipment.public import get_equipment_status_summary
from core.labs.models import (
    Bench,
    BenchBooking,
    BenchGroup,
    LabSessionLog,
    ProjectUsageObservation,
)

from .calculations import (
    SLOT_LABELS,
    calculate_official_working_hours,
    calculate_timeslot_distribution,
    overlap_seconds,
    share_in_window,
)


def get_bench_group_distribution() -> list[dict[str, Any]]:
    """Return distribution of benches grouped by bench groups in a single query."""
    groups = BenchGroup.objects.annotate(
        total_benches=Count("benches", filter=Q(benches__deleted_at__isnull=True))
    ).order_by("name", "pk")
    results = [
        {
            "id": bg.pk,
            "name": bg.name,
            "bench_group_name": bg.name,
            "total_benches": bg.total_benches,
            "active_benches": bg.total_benches,
            "entries": bg.total_benches,
        }
        for bg in groups
    ]

    if not results:
        total_benches = Bench.objects.filter(deleted_at__isnull=True).count()
        if total_benches > 0:
            results.append({
                "id": 1,
                "name": "Default Group",
                "bench_group_name": "Default Group",
                "total_benches": total_benches,
                "active_benches": total_benches,
                "entries": total_benches,
            })
    return results


def get_equipment_status_distribution() -> list[dict[str, Any]]:
    """Number of non-deleted equipment items per computed display status (equipment owns the rule)."""
    summary = get_equipment_status_summary()
    return [
        {"status": row["status"]["value"], "count": row["resource_count"], "entries": row["resource_count"]}
        for row in summary["statuses"]
    ]


def _session_share(log: LabSessionLog, window_start: datetime, window_end: datetime) -> float:
    """Share of a closed session inside the window; the queries below only match closed sessions."""
    if log.login_time is None or log.logout_time is None:
        return 0.0
    return share_in_window(log.login_time, log.logout_time, window_start, window_end)


def get_bench_efficiency_rankings(
    *,
    window_start: datetime,
    window_end: datetime,
    sort_order: str = "desc",
    top_n: int | None = None,
) -> list[dict[str, Any]]:
    """Calculate asset efficiency over official laboratory operating hours.

    Only the part of each session inside the window counts: its stored duration is scaled by that share.
    """
    working_hours = calculate_official_working_hours(timezone.localtime(window_start), timezone.localtime(window_end))
    logs = LabSessionLog.objects.filter(
        login_time__lt=window_end,
        logout_time__gte=window_start,
    ).select_related("computing_equipment", "bench")

    durations: dict[tuple[str, str], float] = defaultdict(float)
    bookings: dict[tuple[str, str], set[str]] = defaultdict(set)

    for log in logs:
        share = _session_share(log, window_start, window_end)
        if share <= 0:
            continue  # only touches the window: no time inside it, so neither hours nor its booking count
        eq_name = getattr(log.computing_equipment, "name", None) or log.host_name or "N/A"
        # The bench the computer stood on at login (resolved when the session was stored).
        bench_name = (log.bench.name or log.bench.sku) if log.bench is not None else "No bench"
        key = (bench_name, eq_name)
        if log.booking_code:
            bookings[key].add(log.booking_code)
        durations[key] += (log.duration_minutes or 0.0) * share / 60.0

    data = []
    for (bench_name, eq_name), hours in durations.items():
        efficiency = round(min(hours / working_hours, 1.0), 2) if working_hours > 0 else 0.0
        data.append({
            "name": bench_name,
            "lab_name": bench_name,
            "computer_name": eq_name,
            "efficiency": efficiency,
            "duration": round(hours, 2),
            "booking": len(bookings.get((bench_name, eq_name), set())),
        })

    data.sort(key=lambda x: x["efficiency"], reverse=(sort_order == "desc"))
    if top_n is not None and top_n > 0:
        data = data[:top_n]
    return data


def get_project_utilization(
    *,
    window_start: datetime,
    window_end: datetime,
    sort_order: str = "desc",
    top_n: int | None = 5,
) -> list[dict[str, Any]]:
    """Aggregate utilization duration by project, counting only the part of each period inside the window."""
    usage_by_project: dict[str, float] = defaultdict(float)

    observations = ProjectUsageObservation.objects.filter(
        period_start__lt=window_end,
        period_end__gte=window_start,
    ).select_related("project")

    for obs in observations:
        share = share_in_window(obs.period_start, obs.period_end, window_start, window_end)
        if share <= 0:
            continue
        name = obs.project.name if obs.project else obs.project_identifier or "Unassigned"
        usage_by_project[name] += obs.booked_seconds * share / 3600.0

    bookings = BenchBooking.objects.filter(
        starts_at__lt=window_end,
        ends_at__gte=window_start,
    ).select_related("project")

    for b in bookings:
        seconds = overlap_seconds(b.starts_at, b.ends_at, window_start, window_end)
        if seconds <= 0:
            continue
        proj_name = b.project.name if b.project else "Unassigned"
        usage_by_project[proj_name] += seconds / 3600.0

    data = [{"project_name": name, "usage": round(usage, 2)} for name, usage in usage_by_project.items()]
    data.sort(key=lambda x: x["usage"], reverse=(sort_order == "desc"))
    if top_n is not None and top_n > 0:
        data = data[:top_n]
    return data


def get_user_utilization(
    *,
    window_start: datetime,
    window_end: datetime,
    sort_order: str = "desc",
    top_n: int | None = 5,
) -> list[dict[str, Any]]:
    """Aggregate logged usage by user, counting only the part of each session inside the window."""
    logs = LabSessionLog.objects.filter(
        login_time__lt=window_end,
        logout_time__gte=window_start,
    )

    usage_by_user: dict[str, float] = defaultdict(float)
    display_names: dict[str, str] = {}

    for log in logs:
        share = _session_share(log, window_start, window_end)
        if share <= 0:
            continue
        user = log.remote_user or "anonymous"
        display_names[user] = log.remote_user_display_name or user
        usage_by_user[user] += (log.duration_minutes or 0.0) * share / 60.0

    data = [
        {
            "remote_user": user,
            "usage": round(duration, 2),
            "remote_user_displayname": display_names.get(user, user),
        }
        for user, duration in usage_by_user.items()
    ]
    data.sort(key=lambda x: x["usage"], reverse=(sort_order == "desc"))
    if top_n is not None and top_n > 0:
        data = data[:top_n]
    return data


def get_user_booking_compliance(
    *,
    window_start: datetime,
    window_end: datetime,
    sort_order: str = "desc",
    top_n: int | None = 5,
) -> list[dict[str, Any]]:
    """Compare user active session usage to reserved booking duration, both counted inside the window only."""
    bookings = BenchBooking.objects.filter(
        starts_at__lt=window_end,
        ends_at__gte=window_start,
    ).select_related("creator")

    booked_hours: dict[str, float] = defaultdict(float)
    for b in bookings:
        seconds = overlap_seconds(b.starts_at, b.ends_at, window_start, window_end)
        if seconds <= 0:
            continue
        username = b.creator.username if b.creator else "anonymous"
        booked_hours[username] += seconds / 3600.0

    logs = LabSessionLog.objects.filter(
        login_time__lt=window_end,
        logout_time__gte=window_start,
    )

    used_hours: dict[str, float] = defaultdict(float)
    display_names: dict[str, str] = {}
    for log in logs:
        share = _session_share(log, window_start, window_end)
        if share <= 0:
            continue
        user = log.remote_user or "anonymous"
        display_names[user] = log.remote_user_display_name or user
        used_hours[user] += (log.duration_minutes or 0.0) * share / 60.0

    all_users = set(booked_hours.keys()) | set(used_hours.keys())
    data = []
    for user in all_users:
        booked = booked_hours.get(user, 0.0)
        used = used_hours.get(user, 0.0)
        eff = round(min(used / booked, 1.0), 2) if booked > 0 else 0.0
        data.append({
            "remote_user": user,
            "efficiency": eff,
            "remote_user_displayname": display_names.get(user, user),
        })

    data.sort(key=lambda x: x["efficiency"], reverse=(sort_order == "desc"))
    if top_n is not None and top_n > 0:
        data = data[:top_n]
    return data


def get_timeframe_utilization(
    *,
    window_start: datetime,
    window_end: datetime,
) -> list[dict[str, Any]]:
    """Partition the weekday session time inside the window into two-hour slots of the lab's day (``TIME_ZONE``)."""
    lab_time = timezone.get_default_timezone()
    usage = [0.0] * 12
    logs = LabSessionLog.objects.filter(
        login_time__lt=window_end,
        logout_time__gte=window_start,
    ).values("login_time", "logout_time")

    for log in logs:
        login = log["login_time"]
        logout = log["logout_time"]
        if not login or not logout:
            continue
        # The slot and the weekday are read from the wall clock, so it must be the lab's: the database returns UTC,
        # and the bounds arrive in whatever offset the client sent.
        start = timezone.localtime(max(login, window_start), lab_time)
        end = timezone.localtime(min(logout, window_end), lab_time)
        slots = calculate_timeslot_distribution(start, end)
        for i, hours in enumerate(slots):
            usage[i] += hours

    return [{"timeslot": SLOT_LABELS[i], "usage": round(usage[i], 2)} for i in range(12)]


__all__ = [
    "get_bench_efficiency_rankings",
    "get_bench_group_distribution",
    "get_equipment_status_distribution",
    "get_project_utilization",
    "get_timeframe_utilization",
    "get_user_booking_compliance",
    "get_user_utilization",
]
