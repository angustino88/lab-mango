"""Fill the local database with a demo lab: a year of purchases and costs, 90 days of bookings and sessions, tickets.

Runs inside Django with the same guard as the other stubs (``ENTRA_STUB_ISSUER_ENABLED`` in DEBUG). It adds its own
rooms, benches, equipment and colleagues beside the ``STUB-`` lab and never deletes anything.

    python -m tools.stubs demo seed     # safe to rerun: adds only what has happened since the last run
    python -m tools.stubs demo status   # what is there

``python -m tools.stubs dev up --demo`` runs ``demo seed`` for you.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager

from tools.stubs.demo.timeline import FIRST_DAY, Calendar, Report, load, replay
from tools.stubs.identities import setup_django

SEED_LOCK = 0x4C4D_4445_4D4F  # "LMDEMO", the PostgreSQL advisory lock of a running seed


def _calendar() -> Calendar:
    """Today's calendar; the anchor is counted back from the first demo room when there is one."""
    from datetime import timedelta

    from django.utils import timezone

    from core.labs.models import Room

    now = timezone.now()
    room = Room.objects.filter(sku=load("inventory")["rooms"][0]["sku"]).order_by("created").first()
    if room is None:
        return Calendar(anchor=timezone.localdate(now), now=now)
    return Calendar(anchor=timezone.localdate(room.created) - timedelta(days=FIRST_DAY), now=now)


@contextmanager
def _only_one() -> Iterator[None]:
    """Two seeds at once would create the same rows twice; the second is turned away. Held for the whole run."""
    from django.db import connection

    from tools.stubs.demo.people import DemoUnavailable

    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [SEED_LOCK])
        if not cursor.fetchone()[0]:
            raise DemoUnavailable("another demo seed is running on this database.")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [SEED_LOCK])


def seed() -> Report:
    """Replay the story up to now, then set the live state. Idempotent, and only one runs at a time."""
    from tools.stubs.lab import require_stub_mode

    require_stub_mode()
    with _only_one():
        return _seed()


def _seed() -> Report:
    from tools.stubs.demo.bookings import Bookings
    from tools.stubs.demo.connections import Connections
    from tools.stubs.demo.finance import Finance
    from tools.stubs.demo.inventory import Inventory
    from tools.stubs.demo.live import Live
    from tools.stubs.demo.people import ensure_people
    from tools.stubs.demo.procurement import Procurement
    from tools.stubs.demo.service_desk import ServiceDesk

    report = Report()
    people = ensure_people()
    calendar = _calendar()
    inventory = Inventory(calendar, people)
    bookings = Bookings(calendar, people, inventory)
    parts = (
        inventory,
        Procurement(calendar, people, inventory),
        Connections(calendar, people, inventory),
        Finance(calendar, people, inventory),
        ServiceDesk(calendar, people, inventory),
        bookings,
    )
    replay([event for part in parts for event in part.events()], calendar, report, since=bookings.replayed_until())
    live = Live(calendar, people, inventory, bookings)
    live.settle(report)
    live.start(report)
    return report


def status() -> list[tuple[str, int]]:
    from core.labs import models as labs
    from core.service_desk.models import Ticket
    from tools.stubs.lab import require_stub_mode

    require_stub_mode()
    spec = load("inventory")
    benches = labs.Bench.objects.filter(sku__in=[item["sku"] for item in spec["benches"]], deleted_at__isnull=True)
    return [
        ("demo benches", benches.count()),
        ("bookings on them", labs.BenchBooking.objects.filter(bench__in=benches).count()),
        ("session logs on them", labs.LabSessionLog.objects.filter(bench__in=benches).count()),
        ("equipment (all)", labs.Equipment.objects.filter(deleted_at__isnull=True).count()),
        ("connections (all)", labs.EquipmentConnection.objects.filter(disconnected_at__isnull=True).count()),
        ("requisitions (all)", labs.Requisition.objects.count()),
        ("expenses (all)", labs.Expense.objects.count()),
        ("tickets (all)", Ticket.objects.count()),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.stubs demo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="build the demo lab, or bring it up to today")
    commands.add_parser("status", help="count what is there")
    args = parser.parse_args(argv)

    setup_django()
    from core.users.public import StubIdentitiesDisabled
    from tools.stubs.demo.people import DemoUnavailable

    try:
        if args.command == "seed":
            started = time.monotonic()
            print("Building the demo lab; the first run replays a year, which takes a minute or two ...", flush=True)
            report = seed()
            for area, count in sorted(report.done.items()):
                print(f"  {area:<20} {count}")
            if report.refused:
                print("Skipped, because the lab was changed since the last run:")
                for why, count in sorted(report.refused.items()):
                    print(f"  {count} x {why}")
            print(f"{sum(report.done.values())} added in {time.monotonic() - started:.0f} s")
        else:
            for name, count in status():
                print(f"{name:<22} {count}")
    except (StubIdentitiesDisabled, DemoUnavailable) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
