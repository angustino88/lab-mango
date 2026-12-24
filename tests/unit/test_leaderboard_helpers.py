"""Unit tests for leaderboard helper functions — pure logic, no DB access."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.labs.features.leaderboard.helpers import (
    calculate_extended_hours_rate_from_tuples,
    clamp,
    count_weekdays,
    parse_date_range,
)

_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


class TestCountWeekdays:
    """The window is half-open: a day counts when [start, end) touches it; midnight ``end`` is excluded."""

    def test_single_monday(self):
        start = datetime(2026, 4, 20, tzinfo=_TZ)
        end = datetime(2026, 4, 21, tzinfo=_TZ)
        assert count_weekdays(start, end) == 1

    def test_full_workweek(self):
        start = datetime(2026, 4, 20, tzinfo=_TZ)
        end = datetime(2026, 4, 25, tzinfo=_TZ)
        assert count_weekdays(start, end) == 5

    def test_weekend_only_returns_zero(self):
        start = datetime(2026, 4, 18, tzinfo=_TZ)
        end = datetime(2026, 4, 20, tzinfo=_TZ)
        assert count_weekdays(start, end) == 0

    def test_two_full_weeks(self):
        start = datetime(2026, 4, 13, tzinfo=_TZ)
        end = datetime(2026, 4, 25, tzinfo=_TZ)
        assert count_weekdays(start, end) == 10

    def test_single_weekend_day(self):
        start = datetime(2026, 4, 18, tzinfo=_TZ)
        end = datetime(2026, 4, 19, tzinfo=_TZ)
        assert count_weekdays(start, end) == 0

    def test_end_after_midnight_counts_its_day(self):
        start = datetime(2026, 4, 20, tzinfo=_TZ)
        end = datetime(2026, 4, 21, 10, 0, tzinfo=_TZ)
        assert count_weekdays(start, end) == 2


class TestClamp:
    def test_midrange_unchanged(self):
        assert clamp(0.5) == 0.5

    def test_boundaries(self):
        assert clamp(0.0) == 0.0
        assert clamp(1.0) == 1.0

    def test_below_zero_clamps(self):
        assert clamp(-0.5) == 0.0

    def test_above_one_clamps(self):
        assert clamp(1.5) == 1.0

    def test_non_numeric_returns_zero(self):
        assert clamp(None) == 0.0
        assert clamp("bad") == 0.0

    def test_large_negative(self):
        assert clamp(-100.0) == 0.0

    def test_large_positive(self):
        assert clamp(999.0) == 1.0


class TestParseDateRange:
    def test_days_become_half_open_midnights(self):
        baseline = datetime(2026, 1, 1, tzinfo=_TZ)
        start, end = parse_date_range(date(2026, 4, 1), date(2026, 5, 1), baseline)
        assert start == datetime(2026, 4, 1, tzinfo=_TZ)  # included
        assert end == datetime(2026, 5, 1, tzinfo=_TZ)  # excluded by the selectors

    def test_no_params_uses_baseline_and_now(self):
        baseline = datetime(2026, 1, 1, tzinfo=_TZ)
        start, end = parse_date_range(None, None, baseline)
        assert start == baseline
        assert (timezone.now() - end).total_seconds() < 5

    def test_1830_days_is_the_longest_window(self):
        baseline = datetime(2026, 1, 1, tzinfo=_TZ)
        parse_date_range(date(2021, 1, 1), date(2026, 1, 5), baseline)
        with pytest.raises(ValidationError) as error:
            parse_date_range(date(2021, 1, 1), date(2026, 1, 6), baseline)
        assert set(error.value.detail) == {"date_lt"}


class TestCalculateExtendedHoursRateFromTuples:
    def test_empty_returns_zero(self):
        assert calculate_extended_hours_rate_from_tuples([]) == 0

    def test_session_fully_in_extended_hours_returns_one(self):
        login = datetime(2026, 4, 1, 21, 0, tzinfo=_TZ)
        logout = datetime(2026, 4, 1, 23, 0, tzinfo=_TZ)
        assert calculate_extended_hours_rate_from_tuples([(login, logout)]) == 1.0

    def test_session_fully_in_day_hours_returns_zero(self):
        login = datetime(2026, 4, 1, 8, 0, tzinfo=_TZ)
        logout = datetime(2026, 4, 1, 17, 0, tzinfo=_TZ)
        assert calculate_extended_hours_rate_from_tuples([(login, logout)]) == 0.0

    def test_zero_duration_session_ignored(self):
        now = datetime(2026, 4, 1, 10, 0, tzinfo=_TZ)
        assert calculate_extended_hours_rate_from_tuples([(now, now)]) == 0

    def test_mixed_sessions(self):
        sessions = [
            # 2h daytime (0% extended)
            (datetime(2026, 4, 1, 8, 0, tzinfo=_TZ), datetime(2026, 4, 1, 10, 0, tzinfo=_TZ)),
            # 2h nighttime (100% extended)
            (datetime(2026, 4, 1, 21, 0, tzinfo=_TZ), datetime(2026, 4, 1, 23, 0, tzinfo=_TZ)),
        ]
        rate = calculate_extended_hours_rate_from_tuples(sessions)
        assert 0.4 <= rate <= 0.6  # ~50% extended
