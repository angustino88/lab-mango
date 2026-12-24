"""How the benches are used: bookings, approvals, cancellations, check-ins, session logs and the daily figures.

``plan`` draws each bench's day from ``data/bookings.json`` with a random generator seeded by the day and the bench,
so every run plans the same bookings and a later run adds only the days since.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from random import Random
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from django.utils import timezone

from tools.stubs.demo.inventory import Inventory
from tools.stubs.demo.people import People, colleague_keys
from tools.stubs.demo.timeline import Calendar, Event, load, moment

AGENT_ID = "demo-agent"
AGENT_VERSION = "2.6.1"
CLOSING_HOUR = 23.5  # when a day's figures are taken
VISIT_PREFIX = "demo-"
LEAD_DAYS = (1, 1, 2, 3, 4, 5, 7, 9, 12)  # how long ahead people book
LONG_BOOKING_HOURS = 4  # longer bookings wait for approval

ATTENDED, NO_SHOW, CANCELLED = "attended", "no_show", "cancelled"


@dataclass(frozen=True, slots=True)
class Slot:
    """One planned booking and what became of it."""

    bench: str
    by: str
    starts_at: datetime
    ends_at: datetime
    booked_at: datetime
    reason: str
    outcome: str = ATTENDED
    outcome_note: str = ""
    decision: str = ""  # approved, rejected, or "" for one that waits (or needs no approval)
    decided_at: datetime | None = None
    login_at: datetime | None = None
    logout_at: datetime | None = None
    active_share: float = 0.8
    in_series: bool = False


@dataclass(frozen=True, slots=True)
class Walkup:
    """Someone used a free bench without a (valid) booking."""

    bench: str
    by: str
    login_at: datetime
    logout_at: datetime
    booking_code: str | None


def event_id(*parts: object) -> UUID:
    return uuid5(NAMESPACE_URL, "labmango-demo:" + ":".join(map(str, parts)))


class Bookings:
    def __init__(self, calendar: Calendar, people: People, inventory: Inventory) -> None:
        self.calendar = calendar
        self.people = people
        self.inventory = inventory
        self.spec = load("bookings")
        if self.spec["ahead_days"] < max(LEAD_DAYS):
            # A later run plans the days that came into view; their bookings must not lie before what was replayed.
            raise ValueError(f"ahead_days must be at least {max(LEAD_DAYS)}, the longest lead time of a booking.")
        self.first_day = calendar.day(-self.spec["history_days"])
        # Today plus the booking horizon: a later run also plans the days that have come into view since.
        self.last_day = calendar.now.astimezone(moment(calendar.anchor, 0).tzinfo).date() + timedelta(
            days=self.spec["ahead_days"]
        )

    @cached_property
    def computers(self) -> dict[str, Any]:
        """The bench computers. Read once: every one of them is in place before the first booking."""
        return self.inventory.computers()

    # Plan -------------------------------------------------------------------------------------------------

    def plan(self) -> Iterator[Slot | Walkup]:
        for item in self.spec["named"]:
            yield self._named(item)
        named_days = {(item["bench"], self.calendar.workday(item["days"])) for item in self.spec["named"]}
        day = self.first_day
        while day <= self.last_day:
            for bench in self.inventory.bench_specs:
                if (bench, day) not in named_days:
                    yield from self._bench_day(bench, day)
            day += timedelta(days=1)

    def _series_on(self, bench: str, day: date) -> dict[str, Any] | None:
        for item in self.spec["series"]:
            if item["bench"] == bench and day.isoweekday() in item["weekdays"] and day <= self._series_end():
                return item
        return None

    def _series_end(self) -> date:
        return self.calendar.day(self.spec["ahead_days"])

    def _bench_day(self, bench: str, day: date) -> Iterator[Slot | Walkup]:
        spec = self.inventory.bench_specs[bench]
        rng = Random(f"{day.isoformat()}:{spec['sku']}")
        weekend = day.weekday() >= 5
        busy = spec["busy"] * (0.12 if weekend else 1)
        series = self._series_on(bench, day)
        team = self.spec["teams"][spec["group"]]
        hour = rng.choice((8.0, 8.5, 9.0, 9.0, 9.5, 10.0))
        while hour < 18:
            if series and hour < series["to"] and hour + 1 > series["from"]:
                yield self._slot(rng, spec, day, series["from"], series["to"], series["by"], series=series)
                hour, series = series["to"], None
                continue
            limit = series["from"] if series and hour < series["from"] else 20
            length = rng.choice((1, 1.5, 2, 2, 2.5, 3, 3, 4, 4, 7))
            if hour + length > limit:
                length = min(length, limit - hour)
            if length >= 1 and rng.random() < busy:
                yield self._slot(rng, spec, day, hour, hour + length, rng.choice(team))
                hour += length + rng.choice((0, 0, 0.5, 0.5, 1))
            else:
                hour += rng.choice((1, 1.5, 2))
        if rng.random() < (0.03 if weekend else 0.14):
            start = moment(day, rng.choice((20.25, 20.5, 21)) + rng.random() / 4)
            # Most of these never booked; now and then someone types a code that is not theirs.
            code = f"{spec['sku']}-{rng.randrange(16**6):06X}" if rng.random() < 0.2 else None
            yield Walkup(bench, rng.choice(team), start, start + timedelta(minutes=rng.randint(20, 95)), code)

    def _slot(
        self,
        rng: Random,
        bench: dict[str, Any],
        day: date,
        start_hour: float,
        end_hour: float,
        by: str,
        *,
        series: dict[str, Any] | None = None,
    ) -> Slot:
        starts_at, ends_at = moment(day, start_hour), moment(day, end_hour)
        if rng.random() < 0.25:
            booked_at = starts_at - timedelta(minutes=rng.randint(12, 90))
        else:
            booked_day = day - timedelta(days=rng.choice(LEAD_DAYS))
            booked_at = moment(booked_day, rng.uniform(8.5, 18))
        draw = rng.random()
        outcome = CANCELLED if draw < 0.08 else NO_SHOW if draw < 0.15 else ATTENDED
        decision, decided_at = "", None
        if end_hour - start_hour > LONG_BOOKING_HOURS and starts_at - booked_at > timedelta(hours=4):
            decision = "rejected" if rng.random() < 0.2 else "approved"
            decided_at = booked_at + timedelta(minutes=rng.randint(15, 200))
        length = ends_at - starts_at
        login_at = starts_at + timedelta(minutes=rng.uniform(0.5, 8))
        # Every tenth session ends early and frees the bench; the others stop close to the booked end.
        share = rng.uniform(0.45, 0.75) if rng.random() < 0.1 else rng.uniform(0.9, 0.995)
        note = rng.choice(self.spec["cancel_reasons"] if outcome == CANCELLED else self.spec["reject_reasons"])
        return Slot(
            bench=bench["key"],
            by=by,
            starts_at=starts_at,
            ends_at=ends_at,
            booked_at=booked_at,
            reason=series["reason"] if series else rng.choice(self.spec["reasons"][bench["bench_group"]]),
            outcome=outcome,
            outcome_note=note,
            decision=decision,
            decided_at=decided_at,
            login_at=login_at,
            logout_at=max(login_at + timedelta(minutes=10), starts_at + length * share),
            active_share=rng.uniform(0.55, 0.96),
            in_series=series is not None,
        )

    def _named(self, item: dict[str, Any]) -> Slot:
        day = self.calendar.workday(item["days"])
        booked_at = self.calendar.at(item["booked"], 15)
        return Slot(
            bench=item["bench"],
            by=item["by"],
            starts_at=moment(day, item["from"]),
            ends_at=moment(day, item["to"]),
            booked_at=booked_at,
            reason=item["reason"],
            outcome=NO_SHOW,  # nobody plans what happens to these; the presenter decides
            outcome_note=self.spec["reject_reasons"][0],
            decision=item.get("decision", ""),
            decided_at=booked_at + timedelta(hours=2),
        )

    # Events -----------------------------------------------------------------------------------------------

    def events(self) -> list[Event]:
        events = [
            Event(self.calendar.at(-self.spec["history_days"] - 1, 8), "booking series", self._series(item))
            for item in self.spec["series"]
        ]
        visitors: dict[date, set[str]] = {}
        for item in self.plan():
            if isinstance(item, Walkup):
                events.append(Event(item.logout_at + timedelta(minutes=1), "session logs", self._walkup(item)))
                visitors.setdefault(item.login_at.date(), set()).add(item.by)
                continue
            events += self._slot_events(item)
            if item.outcome == ATTENDED:
                visitors.setdefault(item.starts_at.date(), set()).add(item.by)
        for day in sorted(visitors):
            events.append(
                Event(moment(day, CLOSING_HOUR), "daily figures", self._close_day(day, sorted(visitors[day])))
            )
        return events

    def _slot_events(self, slot: Slot) -> Iterator[Event]:
        if not slot.in_series:
            yield Event(slot.booked_at, "bookings", self._create(slot))
        if slot.decision and slot.decided_at:
            yield Event(slot.decided_at, "booking approvals", self._decide(slot))
        if slot.outcome == CANCELLED:
            halfway = max(slot.booked_at, slot.starts_at - timedelta(days=1))
            yield Event(halfway + (slot.starts_at - halfway) * 0.8, "cancellations", self._cancel(slot))
        elif slot.outcome == ATTENDED and slot.login_at and slot.logout_at:
            yield Event(slot.login_at, "check-ins", self._check_in(slot))
            yield Event(slot.logout_at + timedelta(minutes=1), "session logs", self._check_out(slot))

    def _booking(self, slot: Slot) -> Any | None:
        from core.labs.models import BenchBooking

        return BenchBooking.objects.filter(
            bench=self.inventory.benches[slot.bench], starts_at=slot.starts_at, creator=self.people[slot.by]
        ).first()

    def project_id(self, bench: str) -> int:
        """The project most work on this bench belongs to."""
        from core.labs.models import LabProject

        spec = self.inventory.bench_specs[bench]
        return LabProject.objects.values_list("pk", flat=True).get(
            code=spec.get("project") or self.spec["projects"][spec["bench_group"]]
        )

    def _series(self, item: dict[str, Any]) -> Any:
        from core.labs.features.bench_bookings.application.series import (
            BenchBookingSeriesRule,
            create_bench_booking_series,
        )
        from core.labs.models import BenchBookingSeries

        def run() -> bool:
            bench = self.inventory.benches[item["bench"]]
            actor = self.people[item["by"]]
            if BenchBookingSeries.objects.filter(bench=bench, creator=actor, reason=item["reason"]).exists():
                return False
            create_bench_booking_series(
                actor=actor,
                rule=BenchBookingSeriesRule(
                    bench_id=bench.pk,
                    project_id=self.project_id(item["bench"]),
                    reason=item["reason"],
                    weekdays=tuple(item["weekdays"]),
                    starts_on=self.first_day,
                    start_time=moment(self.first_day, item["from"]).time(),
                    end_time=moment(self.first_day, item["to"]).time(),
                    ends_on=self._series_end(),
                ),
                skip_unavailable=True,
            )
            return True

        return run

    def _create(self, slot: Slot) -> Any:
        from core.labs.features.bench_bookings.public import CreateBenchBookingInput, create_bench_booking

        def run() -> bool:
            if self._booking(slot) is not None:
                return False
            return book(
                lambda: create_bench_booking(
                    actor=self.people[slot.by],
                    data=CreateBenchBookingInput(
                        bench_id=self.inventory.benches[slot.bench].pk,
                        starts_at=slot.starts_at,
                        ends_at=slot.ends_at,
                        reason=slot.reason,
                        project_id=self.project_id(slot.bench),
                    ),
                )
            )

        return run

    def _decide(self, slot: Slot) -> Any:
        from core.labs.features.bench_bookings.application.decide_booking_approval import (
            DecideBenchBookingApprovalInput,
            decide_bench_booking_approval,
        )

        def run() -> bool:
            booking = self._booking(slot)
            if booking is None or booking.approval_status != "pending" or booking.status != "reserved":
                return False
            decide_bench_booking_approval(
                actor=self.people["carol"],
                data=DecideBenchBookingApprovalInput(
                    booking_id=booking.pk,
                    decision=slot.decision,
                    idempotency_key=str(event_id("decision", booking.pk)),
                    rejection_reason=slot.outcome_note if slot.decision == "rejected" else "",
                ),
                project_response=lambda decided: {"id": decided.pk},
            )
            return True

        return run

    def _cancel(self, slot: Slot) -> Any:
        def run() -> bool:
            booking = self._booking(slot)
            if booking is None or booking.status != "reserved":
                return False
            self._update(slot, booking, status="cancelled", cancellation_reason=slot.outcome_note)
            return True

        return run

    def _update(self, slot: Slot, booking: Any, **fields: Any) -> None:
        from core.labs.features.bench_bookings.public import UpdateBenchBookingInput, update_bench_booking

        update_bench_booking(
            actor=self.people[slot.by], data=UpdateBenchBookingInput(booking_id=booking.pk, fields=fields)
        )

    def _check_in(self, slot: Slot) -> Any:
        from core.labs.features.bench_bookings.public import activate_bench_bookings

        def run() -> bool:
            booking = self._booking(slot)
            return booking is not None and bool(
                activate_bench_bookings(
                    bench_id=booking.bench_id, booking_code=booking.booking_code, now=timezone.now()
                )
            )

        return run

    def _check_out(self, slot: Slot) -> Any:
        def run() -> bool:
            booking = self._booking(slot)
            if booking is None or booking.status != "in_progress" or not (slot.login_at and slot.logout_at):
                return False
            logged = self.log_session(
                bench=slot.bench,
                by=slot.by,
                login_at=slot.login_at,
                logout_at=slot.logout_at,
                active_share=slot.active_share,
                booking_code=booking.booking_code,
            )
            ends_early = slot.ends_at - slot.logout_at > timedelta(minutes=20)
            if ends_early:
                self._update(slot, booking, status="completed")
            return logged or ends_early

        return run

    def _walkup(self, item: Walkup) -> Any:
        def run() -> bool:
            return self.log_session(
                bench=item.bench,
                by=item.by,
                login_at=item.login_at,
                logout_at=item.logout_at,
                active_share=0.7,
                booking_code=item.booking_code,
            )

        return run

    def log_session(
        self,
        *,
        bench: str,
        by: str,
        login_at: datetime,
        logout_at: datetime,
        active_share: float,
        booking_code: str | None,
    ) -> bool:
        """Report a finished session the way the agent on the bench computer does."""
        from core.labs.features.lab_sessions.public import RecordSessionLogInput, record_session_log

        computer = self.computers.get(bench)
        if computer is None:
            return False
        login_at, logout_at = login_at.replace(microsecond=0), logout_at.replace(microsecond=0)
        seconds = round((logout_at - login_at).total_seconds() * active_share)
        host, address = workplace(by)
        record = record_session_log(
            RecordSessionLogInput(
                equipment_id=computer.pk,
                agent_id=AGENT_ID,
                event_id=event_id("session", bench, login_at.isoformat()),
                login_time=login_at,
                logout_time=logout_at,
                active_duration_seconds=seconds,
                remote_user=self.people[by].get_username(),
                remote_ip=address,
                remote_host=host,
                booking_code=booking_code,
                agent_version=AGENT_VERSION,
            ),
            actor=None,
        )
        return record.created

    def log_ended_sessions(self, now: datetime) -> int:
        """Log the sessions ``Live`` started once their bookings have ended. The planned ones log their own."""
        from core.labs.models import BenchBooking

        keys = {self.people[key].pk: key for key in colleague_keys()}
        benches = {bench.pk: key for key, bench in self.inventory.benches.items()}
        # The agent may report a session for seven days; an older one stays without a log.
        ended = BenchBooking.objects.filter(
            bench__in=benches,
            creator__in=keys,
            status__in=("in_progress", "completed"),
            starts_at__gt=now - timedelta(days=6),
            ends_at__lte=now,
            session_logs__isnull=True,
        )
        return sum(
            self.log_session(
                bench=benches[booking.bench_id],
                by=keys[booking.creator_id],
                login_at=booking.starts_at + timedelta(minutes=1),
                logout_at=booking.ends_at - timedelta(minutes=2),
                active_share=0.8,
                booking_code=booking.booking_code,
            )
            for booking in ended
        )

    def replayed_until(self) -> datetime | None:
        """When the last day was closed. Events run in time order, so everything before it has been replayed."""
        from core.labs.models import LaboratoryVisitEvent

        last = (
            LaboratoryVisitEvent.objects.filter(external_reference__startswith=VISIT_PREFIX)
            .order_by("-occurred_at")
            .first()
        )
        return moment(timezone.localdate(last.occurred_at), CLOSING_HOUR) if last else None

    # Daily figures ----------------------------------------------------------------------------------------

    def _close_day(self, day: date, visitors: list[str]) -> Any:
        """What the nightly jobs do: settle bookings, count the day and report the storage used."""
        from core.labs.features.analytics.public import (
            RecordFacilityVisitInput,
            record_facility_visit,
            snapshot_daily_booking_volume,
            snapshot_daily_facility_visitors,
        )
        from core.labs.features.bench_bookings.public import reconcile_bench_booking_statuses
        from core.labs.models import LaboratoryVisitEvent

        def run() -> bool:
            self.log_ended_sessions(timezone.now())
            reconcile_bench_booking_statuses(now=timezone.now())
            if LaboratoryVisitEvent.objects.filter(external_reference__startswith=f"{VISIT_PREFIX}{day}-").exists():
                return False
            for index, key in enumerate(visitors):
                record_facility_visit(
                    RecordFacilityVisitInput(
                        facility_identifier="HCM-A3" if index % 4 else "DAD-1",
                        occurred_at=moment(day, 8 + index * 0.35),
                        external_reference=f"{VISIT_PREFIX}{day}-{key}",
                    ),
                    actor=self.people[key],
                )
            snapshot_daily_booking_volume(day.isoformat())
            snapshot_daily_facility_visitors(day.isoformat())
            self._report_storage(day)
            return True

        return run

    def _report_storage(self, day: date) -> None:
        from core.labs.features.analytics.public import (
            RecordStorageQuotaBatchInput,
            StorageQuotaMeasurementItem,
            record_storage_quota_batch,
        )
        from core.labs.models import ComputingProfile

        weeks = (day - self.first_day).days / 7
        hosts = dict(
            ComputingProfile.objects.filter(equipment__in=self.computers.values()).values_list(
                "equipment__sku", "hostname"
            )
        )
        for number, (_, host) in enumerate(sorted(hosts.items())[:4]):
            bench = next(item for item in self.inventory.bench_specs.values() if host.startswith(item["sku"]))
            measurements = []
            for index, key in enumerate(self.spec["teams"][bench["group"]]):
                used = min(116, 30 + index * 8 + number * 4 + weeks * (3.4 if index == number else 0.8))
                measurements.append(
                    StorageQuotaMeasurementItem(
                        account_identifier=self.people[key].get_username(),
                        account_display_name=self.people[key].display_name,
                        used_gibibytes=_gibibytes(used),
                        quota_gibibytes=_gibibytes(120),
                    )
                )
            record_storage_quota_batch(
                RecordStorageQuotaBatchInput(
                    computer_identifier=host, measured_at=moment(day, 23), measurements=tuple(measurements)
                )
            )


def _gibibytes(value: float) -> Any:
    from decimal import Decimal

    return Decimal(str(round(value, 2)))


def workplace(key: str) -> tuple[str, str]:
    """The office computer and address someone connects from."""
    number = Random(f"workplace:{key}").randint(20, 230)
    return f"OFFICE-{key.upper()}", f"10.40.8.{number}"


def book(create: Any) -> bool:
    """Book unless the bench is taken or closed by then; the plan does not know what else was booked."""
    from core.labs.features.bench_bookings.public import BenchBookingConflict

    try:
        create()
    except BenchBookingConflict:
        return False
    return True
