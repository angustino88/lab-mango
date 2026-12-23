"""What is going on in the lab right now: who is on which bench, at whatever hour the demo is given."""

from __future__ import annotations

from datetime import timedelta
from random import Random
from typing import Any

from tools.stubs.demo.bookings import Bookings, book, workplace
from tools.stubs.demo.inventory import Inventory
from tools.stubs.demo.people import People, colleague_keys
from tools.stubs.demo.timeline import Calendar, Report

BUSY_BENCHES = 5  # at least this many benches are in use when the demo starts
OFFLINE_BENCH = "ivi3"


class Live:
    def __init__(self, calendar: Calendar, people: People, inventory: Inventory, bookings: Bookings) -> None:
        self.now = calendar.now
        self.people = people
        self.inventory = inventory
        self.bookings = bookings
        self.colleagues = colleague_keys()

    def _in_progress(self) -> Any:
        from core.labs.models import BenchBooking

        return (
            BenchBooking.objects.filter(bench__in=self.inventory.benches.values(), status="in_progress")
            .select_related("creator", "bench")
            .order_by("starts_at", "pk")
        )

    def settle(self, report: Report) -> None:
        """Close what was live at an earlier run: log the colleagues' sessions, then finish the bookings."""
        from core.labs.features.bench_bookings.public import reconcile_bench_booking_statuses
        from core.labs.models import LabSessionLog

        keys = {self.people[key].pk: key for key in self.colleagues}
        benches = {bench.pk: key for key, bench in self.inventory.benches.items()}
        # The agent may report a session for seven days; an older one stays without a log.
        ended = self._in_progress().filter(ends_at__lte=self.now, starts_at__gt=self.now - timedelta(days=6))
        for booking in ended.filter(creator__in=keys):
            if LabSessionLog.objects.filter(booking=booking).exists():
                continue
            logged = self.bookings.log_session(
                bench=benches[booking.bench_id],
                by=keys[booking.creator_id],
                login_at=booking.starts_at + timedelta(minutes=1),
                logout_at=booking.ends_at - timedelta(minutes=2),
                active_share=0.8,
                booking_code=booking.booking_code,
            )
            report.note("session logs", logged)
        reconcile_bench_booking_statuses(now=self.now)

    def start(self, report: Report) -> None:
        """Fill up to ``BUSY_BENCHES`` benches and report the state of every bench computer."""
        rng = Random(f"live:{self.now:%Y-%m-%dT%H}")
        busy = {booking.bench_id for booking in self._in_progress()}
        working = {booking.creator_id for booking in self._in_progress()}
        for key, bench in self.inventory.benches.items():
            if len(busy) >= BUSY_BENCHES:
                break
            if bench.pk in busy or key == OFFLINE_BENCH:
                continue
            team = self.bookings.spec["teams"][self.inventory.bench_specs[key]["group"]]
            free = [name for name in team if name in self.colleagues and self.people[name].pk not in working]
            if free and self._sit_down(key, rng.choice(free), hours=rng.choice((1.5, 2, 2.5, 3))):
                busy.add(bench.pk)
                working = {booking.creator_id for booking in self._in_progress()}
                report.note("live sessions", True)
        self._report_computers()

    def _sit_down(self, bench: str, by: str, *, hours: float) -> bool:
        """Book a free bench from now and check in, shortening the booking when the next one is close."""
        from core.labs.features.bench_bookings.public import (
            CreateBenchBookingInput,
            activate_bench_bookings,
            create_bench_booking,
        )
        from core.labs.models import BenchBooking

        starts_at = self.now.replace(second=0, microsecond=0)
        spec = self.inventory.bench_specs[bench]
        bench_id = self.inventory.benches[bench].pk
        reasons = self.bookings.spec["reasons"][spec["bench_group"]]
        for length in (hours, 1, 0.5):
            booked = book(
                lambda: create_bench_booking(
                    actor=self.people[by],
                    data=CreateBenchBookingInput(
                        bench_id=bench_id,
                        starts_at=starts_at,
                        ends_at=starts_at + timedelta(hours=length),  # noqa: B023 - called before the next turn
                        reason=reasons[starts_at.hour % len(reasons)],
                        project_id=self.bookings.project_id(bench),
                    ),
                )
            )
            if booked:
                booking = BenchBooking.objects.get(
                    bench_id=bench_id, starts_at=starts_at, creator=self.people[by], status="reserved"
                )
                return bool(
                    activate_bench_bookings(bench_id=bench_id, booking_code=booking.booking_code, now=self.now)
                )
        return False

    def _report_computers(self) -> None:
        """Set each bench computer's state from its booking.

        Written as the coordinator, not as an agent: a computer whose agent reported once counts as offline ten
        minutes later, and the demo has no agents to keep reporting.
        """
        from core.labs.features.equipment.public import SyncComputingActivityInput, sync_computing_activity

        by_bench = {booking.bench_id: booking for booking in self._in_progress()}
        idle_bench = next(reversed(by_bench), None) if len(by_bench) > 2 else None
        for key, computer in self.inventory.computers().items():
            booking = by_bench.get(self.inventory.benches[key].pk)
            fields: dict[str, Any] = {
                "status": "offline" if key == OFFLINE_BENCH else "free",
                "remote_user": "",
                "remote_user_display_name": "",
                "remote_computer": "",
                "remote_ip": None,
                "booking_code": "",
            }
            if booking is not None:
                username = booking.creator.get_username()
                host, address = workplace(username.removeprefix("stub."))
                fields = {
                    "status": "inactive" if booking.bench_id == idle_bench else "active",
                    "remote_user": username,
                    "remote_user_display_name": booking.creator.display_name,
                    "remote_computer": host,
                    "remote_ip": address,
                    "booking_code": booking.booking_code,
                }
            sync_computing_activity(
                SyncComputingActivityInput(computing_id=computer.pk, fields=tuple(fields.items())),
                actor=self.people["carol"],
            )
