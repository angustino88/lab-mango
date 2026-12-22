"""Daily fix reminders (spec "Async and integration", I11): due tomorrow or overdue, one row per owner per day.

Each owner gets at most one in-app reminder a day (the link carries the date, so a second run that day finds it).
On Mondays, owners of rooms, stations and benches with overdue fixes also get a weekly Teams digest, keyed by the
ISO week so it is queued once.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from core.labs.features.five_s_audit.application.notifications import notify, target_name
from core.labs.models.auditing.five_s import FiveSFix, FiveSFixStatus
from core.websocket.models import Notification
from core.websocket.public import queue_teams_message

MAX_FIXES_PER_RUN = 2000


@dataclass(frozen=True, slots=True)
class FixReminderResult:
    owners_reminded: int
    digests_queued: int


def reminder_path(today: date) -> str:
    return f"/five-s/fixes?mine=1&on={today.isoformat()}"


def _owner_line(due_tomorrow: int, overdue: int) -> str:
    parts = []
    if overdue:
        parts.append(f"{overdue} overdue")
    if due_tomorrow:
        parts.append(f"{due_tomorrow} due tomorrow")
    return " and ".join(parts)


def remind_fixes(*, today: date | None = None) -> FixReminderResult:
    today = today or timezone.localdate()
    tomorrow = today + timedelta(days=1)
    fixes = list(
        FiveSFix.objects.select_related("audit__target_room", "audit__target_station", "audit__target_bench")
        .filter(status=FiveSFixStatus.OPEN, due_date__lte=tomorrow)
        .order_by("due_date", "id")[:MAX_FIXES_PER_RUN]
    )
    by_owner: dict[int, list[FiveSFix]] = defaultdict(list)
    for fix in fixes:
        by_owner[fix.owner_id].append(fix)

    reminded = 0
    path = reminder_path(today)
    with transaction.atomic():
        already = set(
            Notification.objects.filter(target_user_id__in=list(by_owner), action_path=path).values_list(
                "target_user_id", flat=True
            )
        )
        for owner_id, owned in by_owner.items():
            if owner_id in already:
                continue
            overdue = sum(1 for fix in owned if fix.due_date < today)
            due_tomorrow = len(owned) - overdue
            notify(
                [owner_id],
                actor_id=None,
                message=f"5S fixes for you: {_owner_line(due_tomorrow, overdue)}",
                details=owned[0].title,
                action_path=path,
                message_type=Notification.WARNING if overdue else Notification.INFO,
            )
            reminded += 1

        digests = 0
        if today.weekday() == 0:
            digests = _queue_weekly_digests([fix for fix in fixes if fix.due_date < today], today=today)
    return FixReminderResult(owners_reminded=reminded, digests_queued=digests)


def _queue_weekly_digests(overdue: list[FiveSFix], *, today: date) -> int:
    by_target_owner: dict[int, list[FiveSFix]] = defaultdict(list)
    for fix in overdue:
        target = fix.audit.target
        owner_id = getattr(target, "owner_id", None) if target is not None else None
        if owner_id is not None:
            by_target_owner[owner_id].append(fix)
    year, week, _ = today.isocalendar()
    queued = 0
    for owner_id, owned in by_target_owner.items():
        places = sorted({target_name(fix.audit) for fix in owned})
        queued += queue_teams_message(
            event_type="five_s.fixes_overdue",
            title=f"{len(owned)} overdue 5S {'fix' if len(owned) == 1 else 'fixes'} in places you own",
            summary=", ".join(places[:5]) + ("…" if len(places) > 5 else ""),
            tone="warning",
            facts=[("Overdue", str(len(owned))), ("Oldest due", f"{owned[0].due_date:%d %b %Y}")],
            action=("Open fixes", "/five-s/fixes?overdue=1"),
            data={"overdue": len(owned), "places": places[:20]},
            recipient_ids=[owner_id],
            event_key=f"{owner_id}:{year}-W{week:02d}",
        )
    return queued


__all__ = ["FixReminderResult", "remind_fixes", "reminder_path"]
