"""Read-only selectors for computing leaderboard rankings and operational analytics."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Min, Q
from django.db.models.functions import Lower
from django.utils import timezone

from core.labs.features.analytics.public import official_hours_in_window
from core.labs.features.equipment.public import get_equipment_status_summary
from core.labs.models import (
    Bench,
    BenchBooking,
    BookingApprovalStatus,
    BookingStatus,
    LabSessionLog,
    ResourceDowntime,
)

from ..exceptions import ResourceNotFoundError
from ..helpers import (
    MAX_WINDOW,
    calculate_extended_hours_rate_from_tuples,
    clamp,
    count_weekdays,
)
from .scorecard import (
    BENCH_KPIS,
    MEMBER_KPIS,
    AccessLocation,
    access_location,
    apply_scores,
    has_bench_evidence,
    has_member_evidence,
    session_hours_target,
)


# Bookings a person was expected to attend: approved, not cancelled, already started (the KPI window
# never counts future bookings). Expired bookings stay in: they are the no-shows.
def _attendable_bookings(window_start: datetime, window_end: datetime):
    return BenchBooking.objects.filter(
        starts_at__gte=window_start,
        starts_at__lt=window_end,
        starts_at__lte=timezone.now(),
        approval_status=BookingApprovalStatus.APPROVED,
    ).exclude(status=BookingStatus.CANCELLED)


def _login_key(name: str | None) -> str:
    """Login name as the session log resolves it: case ignored, Windows ``DOMAIN\\`` prefix dropped."""
    return (name or "").strip().rsplit("\\", 1)[-1].strip().lower()


def _seconds(start: datetime, end: datetime) -> float:
    return max(0.0, (end - start).total_seconds())


def _active_seconds(row: dict[str, Any]) -> float:
    """Active time the agent reported, else the whole session (rows stored before it was reported)."""
    wall = _seconds(row["login_time"], row["logout_time"])
    active = row.get("active_duration_seconds")
    return min(wall, max(0.0, float(active))) if active is not None else wall


def _ratio(part: float, whole: float) -> float | None:
    """Rounded ``part / whole`` in [0, 1], or None when there is nothing to measure against."""
    return round(clamp(part / whole), 2) if whole > 0 else None


Interval = tuple[datetime, datetime]

# Unused booked time after the last session shorter than this is not counted for early release:
# finishing a few minutes before the slot ends is not idle reserved time.
EARLY_RELEASE_MIN_SECONDS = 15 * 60


def _merge(intervals: list[Interval]) -> list[Interval]:
    """Union of intervals: concurrent or overlapping sessions on one booking count once."""
    merged: list[Interval] = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _length(intervals: list[Interval]) -> float:
    return sum(_seconds(start, end) for start, end in intervals)


def _clip(intervals: list[Interval], start: datetime, end: datetime) -> list[Interval]:
    return [(max(s, start), min(e, end)) for s, e in intervals if min(e, end) > max(s, start)]


def _booking_usage(bookings: list[dict[str, Any]]) -> dict[int, dict[str, float]]:
    """Per booking, over all its linked sessions merged into one timeline (seconds).

    ``in_slot``: session time inside the booked slot. ``total``: all session time. ``attended``: 1 when
    any session is linked. ``unused_tail``: booked time after the last session ended (counted only
    from ``EARLY_RELEASE_MIN_SECONDS``). ``released``: the part of that tail freed by completing the
    booking before its end. ``held``: time the booking held the bench (to completion, if earlier, and
    never past now). ``held_used``: session time inside the hold. ``finished``: 1 once the slot is over
    or the booking was completed.
    """
    now = timezone.now()
    sessions: dict[int, list[Interval]] = defaultdict(list)
    linked = LabSessionLog.objects.filter(
        booking_id__in=[b["id"] for b in bookings], login_time__isnull=False, logout_time__isnull=False
    ).values("booking_id", "login_time", "logout_time")
    for row in linked:
        sessions[row["booking_id"]].append((row["login_time"], row["logout_time"]))

    usage: dict[int, dict[str, float]] = {}
    for b in bookings:
        start, end = b["starts_at"], b["ends_at"]
        completed_at = b.get("completed_at")
        merged = _merge(sessions.get(b["id"], []))
        hold_end = min(completed_at if completed_at is not None and completed_at < end else end, now)
        entry = {
            "in_slot": 0.0,
            "total": 0.0,
            "attended": 0.0,
            "unused_tail": 0.0,
            "released": 0.0,
            "held": _seconds(start, hold_end),
            "held_used": _length(_clip(merged, start, hold_end)) if hold_end > start else 0.0,
            "finished": 1.0 if end <= now or completed_at is not None else 0.0,
        }
        if merged:
            entry["attended"] = 1.0
            entry["in_slot"] = _length(_clip(merged, start, end))
            entry["total"] = _length(merged)
            last_use = min(max(merged[-1][1], start), end)
            tail = _seconds(last_use, end)
            if tail >= EARLY_RELEASE_MIN_SECONDS:
                entry["unused_tail"] = tail
                if completed_at is not None and completed_at < end:
                    entry["released"] = min(tail, _seconds(max(completed_at, last_use), end))
        usage[b["id"]] = entry
    return usage


def _booking_kpis(bookings: list[dict[str, Any]], usage: dict[int, dict[str, float]]) -> dict[str, Any]:
    """Attendance, booking utilization, slot adherence, release and hold figures over a set of bookings."""
    total = len(bookings)
    attended = sum(1 for b in bookings if usage[b["id"]]["attended"])
    resolved = [b for b in bookings if usage[b["id"]]["finished"]]
    attended_in_slot = sum(1 for b in resolved if usage[b["id"]]["in_slot"] > 0)
    booked = sum(_seconds(b["starts_at"], b["ends_at"]) for b in bookings)
    in_slot = sum(usage[b["id"]]["in_slot"] for b in bookings)
    session_time = sum(usage[b["id"]]["total"] for b in bookings)
    unused_tail = sum(usage[b["id"]]["unused_tail"] for b in bookings)
    released = sum(usage[b["id"]]["released"] for b in bookings)
    held = sum(usage[b["id"]]["held"] for b in bookings)
    held_used = sum(usage[b["id"]]["held_used"] for b in bookings)
    return {
        "total_bookings": total,
        "no_show_bookings": total - attended,
        "resolved_bookings": len(resolved),
        "attended_bookings": attended_in_slot,
        "booking_attendance": _ratio(attended_in_slot, len(resolved)),
        "booking_utilization": _ratio(in_slot, booked),
        "slot_adherence": _ratio(in_slot, session_time),
        "early_release_rate": _ratio(released, unused_tail),
        "released_hours": round(released / 3600, 2),
        "idle_reserved_minutes": round((unused_tail - released) / 60, 2),
        "booked_minutes": booked / 60,
        "held_minutes": held / 60,
        "reserved_unused_minutes": round(max(0.0, held - held_used) / 60, 2),
        "reserved_unused_rate": _ratio(held - held_used, held),
    }


def _top_projects(bookings: list[dict[str, Any]]) -> list[str]:
    counts: dict[str, int] = defaultdict(int)
    for b in bookings:
        if b["project__project_name"]:
            counts[b["project__project_name"]] += 1
    return [name for name, _ in sorted(counts.items(), key=lambda item: item[1], reverse=True)[:3]]


def _access_mix(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Share of sessions from the office, from home and of unknown origin; the main known origin."""
    counts = {location: 0 for location in AccessLocation.values}
    for row in rows:
        counts[access_location(row.get("remote_host"), row.get("remote_ip"))] += 1
    total = len(rows)
    office, home = counts[AccessLocation.OFFICE], counts[AccessLocation.HOME]
    main = AccessLocation.UNKNOWN
    if office or home:
        main = AccessLocation.OFFICE if office >= home else AccessLocation.HOME
    return {
        "office_session_rate": _ratio(office, total),
        "home_session_rate": _ratio(home, total),
        "unknown_location_rate": _ratio(counts[AccessLocation.UNKNOWN], total),
        "access_location": main,
    }


def get_all_time_window() -> tuple[datetime, datetime]:
    """The window from the day of the lab's first recorded session until now, at most ``MAX_WINDOW`` long.

    Starting at the first session keeps the time before the lab had data out of the capacity figures.
    Without any session it is the default window, the last 30 days.
    """
    now = timezone.now().astimezone(ZoneInfo(settings.TIME_ZONE))
    first_login = _window_sessions(now - MAX_WINDOW, now).aggregate(first=Min("login_time"))["first"]
    if first_login is None:
        return now - timedelta(days=30), now
    first_day = first_login.astimezone(now.tzinfo).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(first_day, now - MAX_WINDOW), now


def _window_days(window_start: datetime, window_end: datetime) -> float:
    return max(1.0, (window_end - window_start).total_seconds() / 86400)


def compute_leaderboard_persona(
    window_start: datetime,
    window_end: datetime,
    *,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """Member scorecard per user for the date window, ranked by score (docs/proposed-kpi-catalogue.md).

    Sessions count for the app user the session log resolved; rows stored before that link existed
    fall back to the login name. Bookings count for the person they are for (requester, else creator).
    The Session Hours target depends on every member (the lab median), so ``user_id`` filters the full
    ranking: the row is the same as in the ranking.
    """
    sessions = list(
        LabSessionLog.objects.filter(
            login_time__gte=window_start,
            login_time__lt=window_end,
            login_time__isnull=False,
            logout_time__isnull=False,
        ).values(
            "user_id",
            "remote_user",
            "remote_host",
            "remote_ip",
            "login_time",
            "logout_time",
            "active_duration_seconds",
            "computing_equipment_id",
            "booking_id",
        )
    )
    bookings = list(
        _attendable_bookings(window_start, window_end).values(
            "id", "requester_id", "creator_id", "starts_at", "ends_at", "completed_at", "project__project_name"
        )
    )

    User = get_user_model()
    user_ids = {row["user_id"] for row in sessions if row["user_id"]}
    user_ids |= {b["requester_id"] or b["creator_id"] for b in bookings if b["requester_id"] or b["creator_id"]}
    login_names = {_login_key(row["remote_user"]) for row in sessions if not row["user_id"]} - {""}
    users = {
        user.pk: user
        for user in User.objects.annotate(login_key=Lower("username"))
        .filter(is_active=True)
        .filter(Q(pk__in=user_ids) | Q(login_key__in=login_names))
        .only("id", "username", "display_name", "first_name", "last_name", "avatar")
    }
    by_login: dict[str, list[int]] = defaultdict(list)
    for user in users.values():
        by_login[user.username.lower()].append(user.pk)

    sessions_by_user: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in sessions:
        owner = row["user_id"]
        if owner is None:
            matches = by_login.get(_login_key(row["remote_user"]), [])
            owner = matches[0] if len(matches) == 1 else None  # never attribute to a guessed person
        if owner in users:
            sessions_by_user[owner].append(row)

    bookings_by_user: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for b in bookings:
        owner = b["requester_id"] or b["creator_id"]
        if owner in users:
            bookings_by_user[owner].append(b)
    usage = _booking_usage(bookings)

    result: list[dict[str, Any]] = []

    for pk, user in users.items():
        rows = sessions_by_user.get(pk, [])
        user_bookings = bookings_by_user.get(pk, [])
        if not rows and not user_bookings:
            continue
        total_sessions = len(rows)
        intervals = [(r["login_time"], r["logout_time"]) for r in rows]
        wall_seconds = [_seconds(start, end) for start, end in intervals]
        total_dur_min = sum(wall_seconds) / 60
        active_min = sum(_active_seconds(r) for r in rows) / 60
        booking = _booking_kpis(user_bookings, usage)
        access = _access_mix(rows)

        display_name = getattr(user, "display_name", None) or user.get_full_name() or user.username
        result.append(
            {
                "id": pk,
                "username": user.username,
                "display_name": display_name,
                "avatar": getattr(user, "avatar_url", None),
                # Headline KPIs (scored).
                "booking_attendance": booking["booking_attendance"],
                "booking_utilization": booking["booking_utilization"],
                "early_release_rate": booking["early_release_rate"],
                # Concurrent sessions of one member count once.
                "session_hours": round(_length(_merge(intervals)) / 3600, 2),
                # Behind the headline KPIs.
                "resolved_bookings": booking["resolved_bookings"],
                "attended_bookings": booking["attended_bookings"],
                "released_hours": booking["released_hours"],
                # Context (not scored).
                **access,
                "extended_hours_rate": calculate_extended_hours_rate_from_tuples(intervals),
                "slot_adherence": booking["slot_adherence"],
                "ad_hoc_rate": _ratio(sum(1 for r in rows if not r["booking_id"]), total_sessions),
                "active_rate": _ratio(active_min, total_dur_min),
                "idle_reserved_minutes": booking["idle_reserved_minutes"],
                "no_show_bookings": booking["no_show_bookings"],
                "last_remote": max((r["login_time"] for r in rows), default=None),
                "labs_accessed": len({r["computing_equipment_id"] for r in rows if r["computing_equipment_id"]}),
                "total_bookings": booking["total_bookings"],
                "total_sessions": total_sessions,
                "total_usage_minutes": round(total_dur_min, 2),
                "active_usage_minutes": round(active_min, 2),
                "avg_session_minutes": round(total_dur_min / total_sessions, 2) if total_sessions else 0.0,
                "longest_session_minutes": round(max(wall_seconds, default=0.0) / 60, 2),
                "top_projects": _top_projects(user_bookings),
            }
        )

    target = session_hours_target(
        [r["session_hours"] for r in result],
        setting="LEADERBOARD_MEMBER_SESSION_HOURS_TARGET",
        window_days=_window_days(window_start, window_end),
    )
    apply_scores(result, MEMBER_KPIS, target=target, has_evidence=has_member_evidence)
    if user_id is not None:
        result = [row for row in result if row["id"] == user_id]
    return result


def _bench_downtime(bench_ids: list[int], start: datetime, end: datetime) -> dict[int, float]:
    """Seconds of recorded (not cancelled) bench downtime inside ``[start, end)``, overlaps counted once."""
    windows: dict[int, list[Interval]] = defaultdict(list)
    if end <= start:
        return {}
    for row in (
        ResourceDowntime.objects.for_resources(Bench, bench_ids)
        .overlapping(start, end)
        .values("resource_object_id", "starts_at", "ends_at")
    ):
        windows[int(row["resource_object_id"])].append((max(row["starts_at"], start), min(row["ends_at"] or end, end)))
    return {bench: _length(_merge(intervals)) for bench, intervals in windows.items()}


def compute_leaderboard_lab(
    window_start: datetime,
    window_end: datetime,
    *,
    bench_id: int | None = None,
) -> list[dict[str, Any]]:
    """Bench scorecard per bench for the date window, ranked by score.

    Sessions count for the bench the computer stood on at login (``LabSessionLog.bench``), so moving a
    computer later does not move its history. Nominal capacity is 8 hours per weekday; recorded downtime
    takes its share of the window off it. Utilization counts only official working hours, as the Bench utilization
    report does (``analytics``); the other figures are not limited to them. Five queries in total, whatever the
    number of benches.
    """
    benches = list(Bench.objects.filter(deleted_at__isnull=True).values("id", "name"))
    sessions_by_bench: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in LabSessionLog.objects.filter(
        bench_id__isnull=False,
        login_time__gte=window_start,
        login_time__lt=window_end,
        login_time__isnull=False,
        logout_time__isnull=False,
    ).values("bench_id", "user_id", "remote_user", "login_time", "logout_time", "active_duration_seconds"):
        sessions_by_bench[row["bench_id"]].append(row)

    bookings = list(
        _attendable_bookings(window_start, window_end).values(
            "id", "bench_id", "starts_at", "ends_at", "completed_at", "project__project_name"
        )
    )
    bookings_by_bench: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for b in bookings:
        bookings_by_bench[b["bench_id"]].append(b)
    usage = _booking_usage(bookings)

    # Downtime and availability are measured up to now; the rest of the window has not happened yet.
    measured_until = min(window_end, timezone.now())
    window_seconds = _seconds(window_start, measured_until)
    downtime = _bench_downtime([b["id"] for b in benches], window_start, measured_until)
    nominal_min = max(1, count_weekdays(window_start, window_end)) * 480
    result = []
    for bench in benches:
        rows = sessions_by_bench.get(bench["id"], [])
        bench_bookings = bookings_by_bench.get(bench["id"], [])
        intervals = [(r["login_time"], r["logout_time"]) for r in rows]
        occupied = _clip(_merge(intervals), window_start, window_end)  # concurrent sessions occupy the bench once
        official_hours = sum(official_hours_in_window(start, end) for start, end in occupied)
        active_min = sum(_active_seconds(r) for r in rows) / 60
        users = {r["user_id"] or _login_key(r["remote_user"]) for r in rows} - {""}
        booking = _booking_kpis(bench_bookings, usage)
        down_seconds = downtime.get(bench["id"], 0.0)
        availability = round(clamp(1 - down_seconds / window_seconds), 2) if window_seconds > 0 else None
        available_min = nominal_min * (availability if availability is not None else 1.0)

        result.append(
            {
                "id": bench["id"],
                "name": bench["name"],
                # Headline KPIs (scored).
                "availability": availability,
                "utilization_rate": _ratio(official_hours * 60, available_min),
                "booking_fill": _ratio(booking["held_minutes"], available_min),
                "reserved_unused_rate": booking["reserved_unused_rate"],
                # Concurrent sessions by different members each count: the work run on the bench.
                "session_hours": round(sum(_seconds(s, e) for s, e in intervals) / 3600, 2),
                # Behind the headline KPIs.
                "nominal_minutes": float(nominal_min),
                "available_minutes": round(available_min, 2),
                "downtime_minutes": round(down_seconds / 60, 2),
                "held_minutes": round(booking["held_minutes"], 2),
                "reserved_unused_minutes": booking["reserved_unused_minutes"],
                # Context (not scored).
                "total_sessions": len(rows),
                "active_users": len(users),
                "last_remote": max((r["login_time"] for r in rows), default=None),
                "total_usage_minutes": round(active_min, 2),
                "total_bookings": booking["total_bookings"],
                "no_show_bookings": booking["no_show_bookings"],
                "resolved_bookings": booking["resolved_bookings"],
                "booking_attendance": booking["booking_attendance"],
                "booking_utilization": booking["booking_utilization"],
                "early_release_rate": booking["early_release_rate"],
                "idle_reserved_minutes": booking["idle_reserved_minutes"],
                "top_projects": _top_projects(bench_bookings),
            }
        )

    target = session_hours_target(
        [r["session_hours"] for r in result],
        setting="LEADERBOARD_BENCH_SESSION_HOURS_TARGET",
        window_days=_window_days(window_start, window_end),
    )
    apply_scores(result, BENCH_KPIS, target=target, has_evidence=has_bench_evidence)
    if bench_id is not None:
        result = [row for row in result if row["id"] == bench_id]
    return result


def get_lab_profile(pk: int, window_start: datetime, window_end: datetime) -> dict[str, Any]:
    """Profile of one bench for the window: the figures of its leaderboard row."""
    bench = Bench.objects.filter(pk=pk, deleted_at__isnull=True).values("id", "name", "sku").first()
    if not bench:
        raise ResourceNotFoundError(f"Bench {pk} not found")
    row = next(iter(compute_leaderboard_lab(window_start, window_end, bench_id=pk)), {})
    return {
        **bench,
        "total_sessions": row.get("total_sessions", 0),
        "active_users": row.get("active_users", 0),
        "top_projects": row.get("top_projects", []),
    }


def _weekly_usage(intervals: list[Interval]) -> list[dict[str, Any]]:
    """Session minutes per weekday and hour (lab time zone); ``day`` 0 is Sunday, as the heatmap expects."""
    tz = ZoneInfo(settings.TIME_ZONE)
    minutes: dict[tuple[int, int], float] = defaultdict(float)
    for start, end in intervals:
        cursor = start.astimezone(tz)
        stop = end.astimezone(tz)
        while cursor < stop:
            next_hour = (cursor + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
            chunk_end = min(next_hour, stop)
            minutes[((cursor.weekday() + 1) % 7, cursor.hour)] += (chunk_end - cursor).total_seconds() / 60
            cursor = chunk_end
    return [
        {"day": day, "hour": hour, "usage": round(minutes.get((day, hour), 0.0), 2)}
        for day in range(7)
        for hour in range(24)
    ]


def _window_sessions(window_start: datetime, window_end: datetime):
    return LabSessionLog.objects.filter(
        login_time__gte=window_start,
        login_time__lt=window_end,
        login_time__isnull=False,
        logout_time__isnull=False,
    )


def get_lab_weekly_usage(pk: int, window_start: datetime, window_end: datetime) -> list[dict[str, Any]]:
    """Session minutes on one bench per weekday and hour over the window (168 slots)."""
    if not Bench.objects.filter(pk=pk, deleted_at__isnull=True).exists():
        raise ResourceNotFoundError(f"Bench {pk} not found")
    rows = _window_sessions(window_start, window_end).filter(bench_id=pk).values_list("login_time", "logout_time")
    return _weekly_usage(list(rows))


def get_user_profile(pk: int, window_start: datetime, window_end: datetime) -> dict[str, Any]:
    """Profile of one active user for the window: the figures of their leaderboard row."""
    User = get_user_model()
    user = User.objects.filter(pk=pk, is_active=True).first()
    if not user:
        raise ResourceNotFoundError(f"User {pk} not found")
    row = next(iter(compute_leaderboard_persona(window_start, window_end, user_id=pk)), {})
    return {
        "id": user.pk,
        "username": user.username,
        "display_name": getattr(user, "display_name", "") or user.username,
        "total_sessions": row.get("total_sessions", 0),
        "score": row.get("score"),
        "top_projects": row.get("top_projects", []),
    }


def get_user_weekly_usage(pk: int, window_start: datetime, window_end: datetime) -> list[dict[str, Any]]:
    """Session minutes of one user per weekday and hour over the window (168 slots).

    Sessions count for the user as on the leaderboard: the resolved user, else an exact login-name match.
    """
    User = get_user_model()
    user = User.objects.filter(pk=pk, is_active=True).first()
    if not user:
        raise ResourceNotFoundError(f"User {pk} not found")
    key = user.username.lower()
    rows = _window_sessions(window_start, window_end).filter(
        Q(user_id=pk) | Q(user_id__isnull=True, remote_user__icontains=user.username)
    )
    intervals = [
        (r["login_time"], r["logout_time"])
        for r in rows.values("user_id", "remote_user", "login_time", "logout_time")
        if r["user_id"] == pk or _login_key(r["remote_user"]) == key
    ]
    return _weekly_usage(intervals)


def get_dashboard_summary() -> dict[str, Any]:
    """Return dashboard summary with total equipment and current status counts.

    Each non-deleted unit is counted once, under its latest recorded status (equipment owns
    that rule). ``total`` is the number of non-deleted units, including units with no status yet.
    """
    summary = get_equipment_status_summary()
    status_counts = {row["status"]["value"]: row["resource_count"] for row in summary["statuses"]}
    return {"total": summary["total_count"], "status": status_counts}


def get_dashboard_labs() -> list[dict[str, Any]]:
    """Return summary list of laboratory benches for dashboard view."""
    benches = Bench.objects.filter(deleted_at__isnull=True)
    return [{"id": b.pk, "name": b.name, "sku": b.sku, "status": "available"} for b in benches]


__all__ = [
    "compute_leaderboard_lab",
    "compute_leaderboard_persona",
    "get_dashboard_labs",
    "get_dashboard_summary",
    "get_lab_profile",
    "get_lab_weekly_usage",
    "get_user_profile",
    "get_user_weekly_usage",
]
