"""The story's calendar, and the replay of its events in time order.

Story times are days relative to the *anchor*, the day the demo was first seeded. The anchor is read back from the
first demo room, so a later run gives every past event the same time and only adds what has happened since.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"
FIRST_DAY = -400  # the day the labs are set up; everything else happens later


def load(name: str) -> dict[str, Any]:
    return json.loads((DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))


@dataclass(frozen=True, slots=True)
class Calendar:
    anchor: date
    now: datetime  # the real time of this run

    def day(self, offset: int) -> date:
        return self.anchor + timedelta(days=offset)

    def workday(self, offset: int) -> date:
        """The day at ``offset``, or the Friday before it when that is a weekend."""
        day = self.day(offset)
        return day - timedelta(days=max(0, day.weekday() - 4))

    def workdays_after(self, offset: int, count: int) -> date:
        """The working day ``count`` working days after the one at ``offset``."""
        weeks, rest = divmod(self.workday(offset).weekday() + count, 5)
        monday = self.workday(offset) - timedelta(days=self.workday(offset).weekday())
        return monday + timedelta(weeks=weeks, days=rest)

    def at(self, offset: int, hour: float = 9.0) -> datetime:
        """Local time on the working day at ``offset``."""
        return moment(self.workday(offset), hour)


def moment(day: date, hour: float) -> datetime:
    from django.utils import timezone

    return timezone.make_aware(datetime.combine(day, time.min) + timedelta(hours=hour))


@dataclass(frozen=True, slots=True)
class Event:
    """One thing that happened. ``run`` does it unless it is already done, and says whether it did anything."""

    at: datetime
    area: str
    run: Callable[[], bool]


def refusals() -> tuple[type[Exception], ...]:
    """How the app says no: a business rule, a validation, or a row that is gone.

    On an untouched demo lab nothing is refused. Afterwards people change it (a bench is retired, a booking limit is
    set), and the steps that no longer fit are skipped and reported.
    """
    from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError

    from core.common.domain.errors import DomainError

    return DomainError, ValidationError, PermissionDenied, ObjectDoesNotExist


@dataclass
class Report:
    done: Counter[str] = field(default_factory=Counter)
    unchanged: Counter[str] = field(default_factory=Counter)
    refused: Counter[str] = field(default_factory=Counter)  # "area: why" -> how often

    def note(self, area: str, changed: bool) -> None:
        (self.done if changed else self.unchanged)[area] += 1

    def note_refusal(self, area: str, why: Exception) -> None:
        self.refused[f"{area}: {type(why).__name__}: {why}"] += 1


def replay(events: Iterable[Event], calendar: Calendar, report: Report, *, since: datetime | None = None) -> None:
    """Run every event that is due, oldest first, with the clock at the time it happened.

    ``since`` is how far an earlier run got; what happened up to then is in the database already.

    An event later than now is left for a later run. Each event is its own transaction, so a run that stops halfway
    is continued by the next one. An event the app refuses is reported and left out; any other error stops the run.
    """
    from django.db import transaction
    from freezegun import freeze_time

    due = sorted(
        (event for event in events if event.at <= calendar.now and (since is None or event.at > since)),
        key=lambda event: event.at,
    )
    if not due:
        return
    refused = refusals()
    # One freeze for the whole replay: starting it scans every loaded module, moving it does not.
    with freeze_time(due[0].at) as clock:
        for event in due:
            clock.move_to(event.at)
            try:
                with transaction.atomic():
                    changed = event.run()
            except refused as exc:
                report.note_refusal(event.area, exc)
            else:
                report.note(event.area, changed)
