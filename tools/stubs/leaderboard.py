"""Seed demo history for the leaderboards: users with distinct habits, benches, bookings and sessions.

Development only: refuses to run unless ``DEBUG`` is on. Touches only its own rows: users ``lbdemo.*``,
benches, computers and projects with SKU/code ``LBDEMO-``, and the bookings and session logs on those benches
(session logs also carry agent id ``lbdemo-agent``).

    python -m tools.stubs leaderboard seed               # last 60 days; safe to rerun
    python -m tools.stubs leaderboard seed --days 90 --seed 7
    python -m tools.stubs leaderboard clear              # delete the demo bookings and sessions only

``seed`` converges: users, benches, computers and projects are created once; the demo bookings and sessions
are deleted and generated again in one transaction, relative to today, so a rerun moves the history forward
instead of duplicating it. The same ``--seed`` gives the same pattern.

Why rows are written directly: the history is in the past, and no application command creates past bookings
or session logs (bookings are made through the API, sessions are reported by the agent). Like ``lab seed``,
users, equipment and projects are created the way ``tests/factories.py`` creates them; placing computers on
benches goes through ``place_equipment``. Demo users are not URS-managed (the URS sync leaves them alone),
have unusable passwords and no Entra binding, so nobody can sign in as them.
"""

from __future__ import annotations

import argparse
import random
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from tools.stubs.identities import setup_django

PREFIX = "LBDEMO-"
USER_PREFIX = "lbdemo."
AGENT_ID = "lbdemo-agent"
CATEGORY_KEY = "lbdemo-computing"
EVENT_NAMESPACE = uuid.UUID("5d1c7e1a-6a8e-4c43-9a51-1b0c2f7d9e10")

BENCHES = [
    ("A1", "Demo Bench A1 · Power electronics"),
    ("A2", "Demo Bench A2 · Power electronics"),
    ("B1", "Demo Bench B1 · Embedded"),
    ("B2", "Demo Bench B2 · Embedded"),
    ("C1", "Demo Bench C1 · RF"),
    ("C2", "Demo Bench C2 · Validation"),
]
PROJECTS = [("ORION", "Orion inverter"), ("VEGA", "Vega ECU"), ("LYRA", "Lyra RF front-end"), ("NOVA", "Nova BMS")]


@dataclass(frozen=True, slots=True)
class Habit:
    """How one demo person uses the lab. Probabilities are per day; hours are local time."""

    key: str
    name: str
    benches: tuple[str, ...]
    projects: tuple[str, ...]
    weekday: float  # chance of coming on a weekday
    weekend: float = 0.0
    start: tuple[float, float] = (8.0, 10.0)  # first session start, hours
    hours: tuple[float, float] = (2.0, 4.0)  # booked slot / ad hoc session length
    booked: float = 0.8  # share of visits made with a booking
    no_show: float = 0.03  # share of bookings never used
    cancel: float = 0.03  # share of bookings cancelled beforehand
    active: tuple[float, float] = (0.75, 0.9)  # active share of session time
    used: tuple[float, float] = (0.85, 1.0)  # share of the slot actually used
    early_login_min: tuple[int, int] = (0, 5)
    late_logout_min: tuple[int, int] = (0, 0)
    release: float = 0.5  # chance of completing the booking early when the slot was not used up
    split: float = 0.15  # chance of a break splitting the visit into two sessions


HABITS = [
    Habit(
        "an",
        "Nguyễn Văn An",
        ("A1", "A2", "B1"),
        ("ORION", "NOVA"),
        0.95,
        0.3,
        (7.5, 9.0),
        (3.0, 5.0),
        booked=0.85,
        active=(0.85, 0.95),
        used=(0.9, 1.0),
        release=0.9,
        split=0.4,
    ),
    Habit(
        "binh",
        "Trần Thị Bình",
        ("B1",),
        ("VEGA",),
        0.9,
        booked=0.95,
        no_show=0.0,
        active=(0.8, 0.9),
        used=(0.85, 0.98),
        release=0.8,
    ),
    Habit(
        "chi",
        "Lê Minh Chi",
        ("C1", "C2"),
        ("LYRA",),
        0.6,
        0.4,
        (20.0, 22.5),
        (2.0, 4.0),
        booked=0.4,
        active=(0.7, 0.85),
    ),
    Habit(
        "dung",
        "Phạm Quốc Dũng",
        ("A2", "C2"),
        ("ORION",),
        0.7,
        booked=0.95,
        no_show=0.45,
        cancel=0.1,
        used=(0.5, 0.8),
        release=0.1,
    ),
    Habit(
        "giang",
        "Hoàng Thu Giang",
        ("B2", "C1", "C2", "A1"),
        ("NOVA", "LYRA"),
        0.35,
        0.1,
        (9.0, 15.0),
        (0.5, 2.0),
        booked=0.05,
    ),
    Habit(
        "hoa",
        "Vũ Thanh Hoa",
        ("B2",),
        ("VEGA",),
        0.8,
        start=(8.0, 9.0),
        hours=(5.0, 7.0),
        booked=0.7,
        active=(0.25, 0.5),
        used=(0.9, 1.0),
        release=0.0,
    ),
    Habit(
        "khanh",
        "Đặng Gia Khánh",
        ("A1", "C1"),
        ("ORION", "LYRA"),
        0.75,
        booked=0.9,
        early_login_min=(20, 60),
        late_logout_min=(15, 60),
        used=(0.95, 1.0),
    ),
    Habit("linh", "Bùi Ngọc Linh", ("C2",), ("NOVA",), 0.15, booked=0.6),
    Habit(
        "minh",
        "Đỗ Đức Minh",
        ("B1", "B2"),
        ("VEGA", "NOVA"),
        0.7,
        booked=1.0,
        no_show=0.0,
        used=(0.3, 0.5),
        release=1.0,
    ),
    Habit(
        "nam",
        "Ngô Hải Nam",
        ("A2", "B2"),
        ("ORION", "VEGA"),
        0.7,
        booked=1.0,
        no_show=0.0,
        used=(0.3, 0.5),
        release=0.0,
    ),
]


@dataclass(slots=True)
class Plan:
    """Rows generated in memory before they are written."""

    bookings: list[dict] = field(default_factory=list)
    sessions: list[dict] = field(default_factory=list)


class SeedRefused(RuntimeError):
    pass


def require_debug() -> None:
    from django.conf import settings

    if not settings.DEBUG:
        raise SeedRefused("leaderboard demo data is for development only (DEBUG is off)")


def _sku(key: str) -> str:
    return f"{PREFIX}{key.upper()}"


def _ensure_master_data() -> tuple[dict, dict, dict, dict]:
    """Users, benches, computers on them and projects. Created once; returns lookups by key."""
    from django.contrib.auth import get_user_model

    from core.labs.features.equipment.public import (
        PlaceEquipmentInput,
        active_equipment_bench_assignment,
        place_equipment,
    )
    from core.labs.models import Bench, Equipment, EquipmentCategory, EquipmentKind, LabProject
    from core.labs.models.resource.equipment.computing import ComputingProfile

    User = get_user_model()
    users = {}
    for habit in HABITS:
        user = User.objects.filter(username__iexact=f"{USER_PREFIX}{habit.key}").first()
        if user is None:
            user = User(
                username=f"{USER_PREFIX}{habit.key}",
                email=f"{USER_PREFIX}{habit.key}@demo.labmango.test",
                display_name=habit.name,
                name=habit.name,
                is_urs_managed=False,
            )
            user.set_unusable_password()
            user.save()
        elif user.is_urs_managed:
            raise SeedRefused(f"{user.username} is URS-managed; demo data only touches demo users")
        users[habit.key] = user

    category, _ = EquipmentCategory.objects.get_or_create(
        key=CATEGORY_KEY,
        defaults={"name": "LBDEMO Computing", "definition": "Demo computers for leaderboard data", "monitored": True},
    )
    kind, _ = EquipmentKind.objects.get_or_create(category=category, name="LBDEMO Computer")
    benches, computers = {}, {}
    for key, name in BENCHES:
        bench, _ = Bench.objects.get_or_create(sku=_sku(key), defaults={"name": name})
        benches[key] = bench
        computer = Equipment.objects.filter(sku=_sku(f"PC-{key}"), deleted_at__isnull=True).first()
        if computer is None:
            computer = Equipment.objects.create(sku=_sku(f"PC-{key}"), name=f"lbdemo-pc-{key.lower()}", kind=kind)
        ComputingProfile.objects.get_or_create(
            equipment=computer, defaults={"os_name": "Windows 11", "hostname": f"lbdemo-pc-{key.lower()}"}
        )
        placement = active_equipment_bench_assignment(equipment_id=computer.pk)
        if placement is None or placement.bench_id != bench.pk:
            place_equipment(PlaceEquipmentInput(equipment_id=computer.pk, bench_id=bench.pk), actor=None)
        computers[key] = computer

    projects = {}
    for key, name in PROJECTS:
        project, _ = LabProject.objects.get_or_create(code=_sku(key), defaults={"project_name": name, "active": True})
        projects[key] = project
    return users, benches, computers, projects


def _at(day: date, hours: float, tz) -> datetime:
    return datetime.combine(day, time(0), tzinfo=tz) + timedelta(hours=hours)


def _free(schedule: list[tuple[datetime, datetime]], start: datetime, end: datetime) -> bool:
    return all(end <= s or start >= e for s, e in schedule)


def build_plan(*, days: int, seed: int, now: datetime, tz) -> Plan:
    """Generate bookings and sessions for ``days`` full days before today. Pure: no database access."""
    rng = random.Random(seed)
    plan = Plan()
    schedule: dict[str, list[tuple[datetime, datetime]]] = {key: [] for key, _ in BENCHES}
    today = now.astimezone(tz).date()
    for offset in range(days, 0, -1):
        day = today - timedelta(days=offset)
        weekend = day.weekday() >= 5
        for habit in rng.sample(HABITS, len(HABITS)):  # who books first changes from day to day
            if rng.random() >= (habit.weekend if weekend else habit.weekday):
                continue
            _plan_visit(plan, habit, day, rng, schedule, tz, now)
    return plan


def _plan_visit(plan: Plan, habit: Habit, day: date, rng: random.Random, schedule, tz, now: datetime) -> None:
    hours = round(rng.uniform(*habit.hours) * 2) / 2  # half-hour slots
    for _ in range(4):  # try a few benches / start times before giving up for the day
        bench = rng.choice(habit.benches)
        start = _at(day, round(rng.uniform(*habit.start) * 4) / 4, tz)
        end = start + timedelta(hours=hours)
        margin_before = timedelta(minutes=habit.early_login_min[1])
        margin_after = timedelta(minutes=habit.late_logout_min[1])
        if end + margin_after < now and _free(schedule[bench], start - margin_before, end + margin_after):
            break
    else:
        return
    schedule[bench].append((start - margin_before, end + margin_after))
    project = rng.choice(habit.projects)

    if rng.random() >= habit.booked:  # ad hoc visit: sessions only
        _plan_sessions(plan, habit, bench, start, end, rng, booking_index=None)
        return

    booking = {
        "index": len(plan.bookings),
        "habit": habit.key,
        "bench": bench,
        "project": project,
        "starts_at": start,
        "ends_at": end,
        "status": "completed",
        "completed_at": None,
        "cancellation_reason": "",
    }
    plan.bookings.append(booking)
    roll = rng.random()
    if roll < habit.cancel:
        booking.update(status="cancelled", cancellation_reason="Plan changed (demo data)")
        return
    if roll < habit.cancel + habit.no_show:
        booking["status"] = "expired"
        return

    used_until = start + (end - start) * rng.uniform(*habit.used)
    last_logout = _plan_sessions(plan, habit, bench, start, used_until, rng, booking_index=booking["index"])
    released = end - last_logout >= timedelta(minutes=15) and rng.random() < habit.release
    booking["completed_at"] = min(end, last_logout + timedelta(minutes=rng.randint(1, 5))) if released else end


def _plan_sessions(plan, habit, bench, start, end, rng, *, booking_index) -> datetime:
    """One or two sessions covering [start, end], with the habit's early login and late logout."""
    login = start - timedelta(minutes=rng.randint(*habit.early_login_min))
    logout = end + timedelta(minutes=rng.randint(*habit.late_logout_min))
    periods = [(login, logout)]
    if rng.random() < habit.split and logout - login > timedelta(hours=2):
        pause = login + (logout - login) * rng.uniform(0.4, 0.6)
        periods = [(login, pause - timedelta(minutes=rng.randint(15, 45))), (pause, logout)]
    for period_start, period_end in periods:
        plan.sessions.append(
            {
                "habit": habit.key,
                "bench": bench,
                "booking_index": booking_index,
                "login_time": period_start,
                "logout_time": period_end,
                "active_share": rng.uniform(*habit.active),
                "domain_login": rng.random() < 0.3,  # some agents report CORP\name
            }
        )
    return periods[-1][1]


def _delete_activity() -> tuple[int, int]:
    from core.labs.models import BenchBooking, LabSessionLog

    sessions, _ = LabSessionLog.objects.filter(agent_id=AGENT_ID, bench__sku__startswith=PREFIX).delete()
    bookings, _ = BenchBooking.objects.filter(bench__sku__startswith=PREFIX, booking_code__startswith=PREFIX).delete()
    return bookings, sessions


def seed(*, days: int = 60, seed_value: int = 2026) -> dict[str, int]:
    from zoneinfo import ZoneInfo

    from django.conf import settings
    from django.db import transaction
    from django.utils import timezone

    from core.labs.models import BenchBooking, LabSessionLog, SessionAccessType

    require_debug()
    if not 1 <= days <= 365:
        raise SeedRefused("--days must be between 1 and 365")
    tz = ZoneInfo(settings.TIME_ZONE)
    now = timezone.now()
    plan = build_plan(days=days, seed=seed_value, now=now, tz=tz)

    with transaction.atomic():
        users, benches, computers, projects = _ensure_master_data()
        _delete_activity()
        run = now.strftime("%y%m%d%H%M%S")  # booking codes are unique forever, even after a delete
        booking_rows = BenchBooking.objects.bulk_create(
            BenchBooking(
                booking_code=f"{PREFIX}{run}-{item['index']:05d}",
                bench=benches[item["bench"]],
                project=projects[item["project"]],
                requester=users[item["habit"]],
                creator=users[item["habit"]],
                starts_at=item["starts_at"],
                ends_at=item["ends_at"],
                status=item["status"],
                approval_status="approved",
                approved_at=item["starts_at"] - timedelta(days=1),
                completed_at=item["completed_at"],
                cancellation_reason=item["cancellation_reason"],
                reason="Demo data",
            )
            for item in plan.bookings
        )
        sessions = []
        for number, item in enumerate(plan.sessions):
            user = users[item["habit"]]
            booking = booking_rows[item["booking_index"]] if item["booking_index"] is not None else None
            wall = (item["logout_time"] - item["login_time"]).total_seconds()
            sessions.append(
                LabSessionLog(
                    agent_id=AGENT_ID,
                    event_id=uuid.uuid5(EVENT_NAMESPACE, f"{run}-{number}"),
                    reported_at=item["logout_time"],
                    computing_equipment=computers[item["bench"]],
                    bench=benches[item["bench"]],
                    host_name=computers[item["bench"]].name,
                    user=user,
                    remote_user=f"CORP\\{user.username}" if item["domain_login"] else user.username,
                    remote_user_display_name=user.display_name,
                    login_time=item["login_time"],
                    logout_time=item["logout_time"],
                    active_duration_seconds=round(wall * item["active_share"]),
                    access_type=SessionAccessType.BOOKED if booking else SessionAccessType.AD_HOC,
                    booking=booking,
                    booking_code=booking.booking_code if booking else None,
                    creator=user,
                )
            )
        LabSessionLog.objects.bulk_create(sessions)
    return {
        "users": len(users),
        "benches": len(benches),
        "bookings": len(booking_rows),
        "sessions": len(sessions),
        "days": days,
    }


def clear() -> tuple[int, int]:
    from django.db import transaction

    require_debug()
    with transaction.atomic():
        return _delete_activity()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.stubs leaderboard",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    seed_parser = commands.add_parser("seed", help="create or regenerate the demo history")
    seed_parser.add_argument("--days", type=int, default=60, help="days of history before today (default 60)")
    seed_parser.add_argument("--seed", type=int, default=2026, help="random seed; same seed, same pattern")
    commands.add_parser("clear", help="delete the demo bookings and sessions (users and benches stay)")
    args = parser.parse_args(argv)

    setup_django()
    try:
        if args.command == "seed":
            counts = seed(days=args.days, seed_value=args.seed)
            print(
                f"seeded {counts['bookings']} bookings and {counts['sessions']} sessions over {counts['days']} days "
                f"for {counts['users']} users on {counts['benches']} benches"
            )
        else:
            bookings, sessions = clear()
            print(f"deleted {bookings} booking rows and {sessions} session rows")
    except SeedRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
