"""Working-hours arithmetic for the SLA clocks (pure functions, no queries).

A ``WorkCalendar`` answers three questions: when a duration of working time after a moment ends (``add``), when it
started before a moment (``subtract``), and how much working time lies between two moments (``elapsed``). Without
windows it is a 24/7 calendar and equals plain ``timedelta`` arithmetic. Windows are local wall-clock times, converted
per day, so daylight-saving changes do not shift opening hours.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ZERO = timedelta(0)
_DAY = timedelta(days=1)
MAX_WINDOWS = 21
#: Keeps deadlines computable: the longest target (a year) then ends within a few decades.
MIN_WEEKLY_MINUTES = 8 * 60
MAX_HOLIDAYS = 366


@dataclass(frozen=True, slots=True)
class WorkCalendar:
    windows: Mapping[int, tuple[tuple[time, time], ...]] = field(default_factory=dict)
    holidays: frozenset[date] = frozenset()
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))

    @property
    def is_always_open(self) -> bool:
        return not self.windows

    def _day(self, day: date) -> list[tuple[datetime, datetime]]:
        """Working intervals that start on ``day``, in UTC. A close time of 00:00 means the end of the day."""
        if day in self.holidays:
            return []
        result = []
        for opens, closes in self.windows.get(day.weekday(), ()):
            end_day = day + _DAY if closes == time(0) else day
            start = datetime.combine(day, opens, self.tz).astimezone(UTC)
            end = datetime.combine(end_day, closes, self.tz).astimezone(UTC)
            if end > start:
                result.append((start, end))
        return result

    def _forward(self, start: datetime) -> Iterator[tuple[datetime, datetime]]:
        day = start.astimezone(self.tz).date()
        while True:
            for opens, closes in self._day(day):
                if closes > start:
                    yield max(opens, start), closes
            day += _DAY

    def _backward(self, end: datetime) -> Iterator[tuple[datetime, datetime]]:
        day = end.astimezone(self.tz).date()
        while True:
            for opens, closes in reversed(self._day(day)):
                if opens < end:
                    yield opens, min(closes, end)
            day -= _DAY

    def add(self, start: datetime, duration: timedelta) -> datetime:
        if self.is_always_open or duration <= ZERO:
            return start + duration
        left = duration
        for opens, closes in self._forward(start):
            if closes - opens >= left:
                return opens + left
            left -= closes - opens
        raise AssertionError("unreachable: a calendar has at least one window")

    def subtract(self, end: datetime, duration: timedelta) -> datetime:
        if self.is_always_open or duration <= ZERO:
            return end - duration
        left = duration
        for opens, closes in self._backward(end):
            if closes - opens >= left:
                return closes - left
            left -= closes - opens
        raise AssertionError("unreachable: a calendar has at least one window")

    def elapsed(self, start: datetime, end: datetime) -> timedelta:
        """Working time from ``start`` to ``end``; zero when ``end`` is not later."""
        if end <= start:
            return ZERO
        if self.is_always_open:
            return end - start
        total = ZERO
        for opens, closes in self._forward(start):
            if opens >= end:
                break
            total += min(closes, end) - opens
        return total


ALWAYS_OPEN = WorkCalendar()


def _parse_time(value: Any) -> time:
    if not isinstance(value, str) or len(value) != 5:
        raise ValueError("Use HH:MM.")
    return datetime.strptime(value, "%H:%M").time()


def parse_timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise ValueError(f"'{name}' is not a known time zone.") from error


def parse_windows(rows: Any) -> dict[int, tuple[tuple[time, time], ...]]:
    """Validate and group working windows; raises ``ValueError`` with a message for the administrator."""
    if not isinstance(rows, list | tuple) or not rows:
        raise ValueError("Add at least one working window.")
    if len(rows) > MAX_WINDOWS:
        raise ValueError(f"Use at most {MAX_WINDOWS} working windows.")
    grouped: dict[int, list[tuple[time, time]]] = {}
    for row in rows:
        if not isinstance(row, Mapping) or set(row) != {"weekday", "open_time", "close_time"}:
            raise ValueError("Each working window needs weekday, open_time and close_time.")
        weekday = row["weekday"]
        if isinstance(weekday, bool) or not isinstance(weekday, int) or not 0 <= weekday <= 6:
            raise ValueError("weekday runs from 0 (Monday) to 6 (Sunday).")
        try:
            opens, closes = _parse_time(row["open_time"]), _parse_time(row["close_time"])
        except ValueError as error:
            raise ValueError("Working hours use HH:MM, for example 08:00.") from error
        if closes != time(0) and closes <= opens:
            raise ValueError("A working window must close after it opens.")
        grouped.setdefault(weekday, []).append((opens, closes))
    for windows in grouped.values():
        windows.sort()
        for (_, closes), (opens, _) in zip(windows, windows[1:], strict=False):
            if closes == time(0) or opens < closes:
                raise ValueError("Working windows of one day must not overlap.")
    weekly = sum(
        (closes.hour or (24 if closes == time(0) else 0)) * 60 + closes.minute - opens.hour * 60 - opens.minute
        for windows in grouped.values()
        for opens, closes in windows
    )
    if weekly < MIN_WEEKLY_MINUTES:
        raise ValueError(f"Set at least {MIN_WEEKLY_MINUTES // 60} working hours a week.")
    return {day: tuple(windows) for day, windows in grouped.items()}


def parse_holidays(rows: Any) -> frozenset[date]:
    if not isinstance(rows, list | tuple):
        raise ValueError("Holidays are a list.")
    if len(rows) > MAX_HOLIDAYS:
        raise ValueError(f"Use at most {MAX_HOLIDAYS} holidays.")
    days = set()
    for row in rows:
        if not isinstance(row, Mapping) or not set(row) <= {"holiday_date", "name"} or "holiday_date" not in row:
            raise ValueError("Each holiday needs holiday_date and may have a name.")
        try:
            days.add(date.fromisoformat(row["holiday_date"]))
        except (TypeError, ValueError) as error:
            raise ValueError("Holidays use YYYY-MM-DD.") from error
    return frozenset(days)


def work_calendar(settings: Any) -> WorkCalendar:
    """The calendar of clocks that start now: working hours, or 24/7 while they are switched off."""
    return configured_calendar(settings) if settings.business_hours_enabled else ALWAYS_OPEN


def configured_calendar(settings: Any) -> WorkCalendar:
    """The configured working hours, whether or not new clocks use them."""
    return WorkCalendar(
        windows=parse_windows(settings.business_hours),
        holidays=parse_holidays(settings.holidays),
        tz=parse_timezone(settings.business_timezone),
    )
