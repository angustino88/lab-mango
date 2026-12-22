"""Working-hours arithmetic (no database)."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from core.service_desk.features.tickets.application.business_time import (
    ALWAYS_OPEN,
    WorkCalendar,
    parse_holidays,
    parse_timezone,
    parse_windows,
)

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
WEEK = WorkCalendar(
    windows={day: ((time(8), time(12)), (time(13), time(17))) for day in range(5)},
    holidays=parse_holidays([{"holiday_date": "2027-01-01", "name": "New Year"}]),
    tz=TZ,
)


def at(day: int, hour: int, minute: int = 0, month: int = 1) -> datetime:
    """January 2027: the 1st (holiday) is a Friday, the 4th a Monday."""
    return datetime(2027, month, day, hour, minute, tzinfo=TZ)


@pytest.mark.parametrize(
    ("start", "hours", "expected"),
    [
        (at(4, 9), 2, at(4, 11)),
        (at(4, 11), 2, at(4, 14)),  # lunch break
        (at(4, 16), 2, at(5, 9)),  # overnight
        (at(8, 16), 2, at(11, 9)),  # weekend
        (at(2, 10), 1, at(4, 9)),  # starts on Saturday
        (at(4, 9), 3, at(4, 12)),  # ends exactly when the window closes
        (datetime(2026, 12, 31, 16, tzinfo=TZ), 2, at(4, 9)),  # holiday, then weekend
    ],
)
def test_add_counts_only_working_time(start, hours, expected):
    assert WEEK.add(start, timedelta(hours=hours)) == expected


def test_subtract_and_elapsed_mirror_add():
    start, end = at(4, 11), at(12, 10)
    worked = WEEK.elapsed(start, end)
    assert worked == timedelta(hours=5 + 8 * 5 + 2 - 0)
    assert WEEK.add(start, worked) == end
    assert WEEK.subtract(end, worked) == start
    assert WEEK.elapsed(end, start) == timedelta(0)


def test_nights_and_weekends_cost_nothing():
    assert WEEK.elapsed(at(8, 17), at(11, 8)) == timedelta(0)


def test_window_until_midnight():
    calendar = WorkCalendar(windows={0: ((time(22), time(0)),)}, tz=TZ)
    assert calendar.elapsed(at(4, 21), at(5, 3)) == timedelta(hours=2)


def test_daylight_saving_keeps_opening_hours():
    berlin = ZoneInfo("Europe/Berlin")
    calendar = WorkCalendar(windows={day: ((time(8), time(16)),) for day in range(7)}, tz=berlin)
    start = datetime(2027, 3, 27, 15, tzinfo=berlin)  # clocks change on the 28th
    assert calendar.add(start, timedelta(hours=2)) == datetime(2027, 3, 28, 9, tzinfo=berlin)


def test_always_open_is_plain_arithmetic():
    start = datetime(2027, 1, 2, tzinfo=UTC)
    assert ALWAYS_OPEN.add(start, timedelta(days=3)) == start + timedelta(days=3)
    assert ALWAYS_OPEN.subtract(start, timedelta(days=3)) == start - timedelta(days=3)
    assert ALWAYS_OPEN.elapsed(start, start + timedelta(days=3)) == timedelta(days=3)


@pytest.mark.parametrize(
    "rows",
    [
        [],
        "x",
        [{"weekday": 7, "open_time": "08:00", "close_time": "17:00"}],
        [{"weekday": True, "open_time": "08:00", "close_time": "17:00"}],
        [{"weekday": 0, "open_time": "8", "close_time": "17:00"}],
        [{"weekday": 0, "open_time": "17:00", "close_time": "08:00"}],
        [
            {"weekday": 0, "open_time": "08:00", "close_time": "12:00"},
            {"weekday": 0, "open_time": "11:00", "close_time": "17:00"},
        ],
        [{"weekday": 0, "open_time": "08:00"}],
    ],
)
def test_invalid_windows_are_refused(rows):
    with pytest.raises(ValueError):
        parse_windows(rows)


def test_invalid_holidays_and_zones_are_refused():
    for rows in ("x", [{"holiday_date": "01/01/2027"}], [{"name": "x"}], [{"holiday_date": 5}]):
        with pytest.raises(ValueError):
            parse_holidays(rows)
    for name in ("Mars/Base", "", "../etc/passwd"):
        with pytest.raises(ValueError):
            parse_timezone(name)
