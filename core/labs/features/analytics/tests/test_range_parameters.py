"""QRY-5 range parameters: ``_gte`` keeps a row equal to the bound, ``_lt`` drops it, former names are unknown keys."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from datetime import timezone as datetime_timezone

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.analytics.queries.calculations import overlap_seconds, share_in_window
from core.labs.models import Bench, BenchBooking, BookingApprovalStatus, BookingStatus, ProjectUsageObservation
from tests.factories import (
    BenchBookingFactory,
    BookingVolumeObservationFactory,
    LabSessionLogFactory,
    ProjectUsageObservationFactory,
    UserFactory,
    grant_labs_role,
)

BASE = "/api/labs/analytics"
pytestmark = pytest.mark.django_db

# A fixed, past window so no live "today" logic interferes.
LOWER = datetime(2026, 3, 2, 0, 0, tzinfo=datetime_timezone.utc)
UPPER = datetime(2026, 3, 9, 0, 0, tzinfo=datetime_timezone.utc)
WINDOW = {"ends_at_gte": LOWER.isoformat(), "starts_at_lt": UPPER.isoformat()}


@pytest.fixture
def coord_client() -> APIClient:
    client = APIClient()
    client.force_authenticate(user=grant_labs_role(UserFactory(), "coord"))
    return client


def _session(user: str, login: datetime, logout: datetime) -> None:
    LabSessionLogFactory(
        remote_user=user,
        login_time=login,
        logout_time=logout,
        active_duration_seconds=(logout - login).total_seconds(),
    )


class TestUtilizationWindow:
    """lab-efficiency, project-usage, user-lab-usage, user-booking-efficiency, lab-usage-by-timeframe."""

    def test_sessions_with_no_time_inside_the_window_are_left_out(self, coord_client):
        _session("edge-lower", LOWER - timedelta(hours=1), LOWER)  # ends at ends_at_gte: matched, 0 h inside
        _session("edge-upper", UPPER, UPPER + timedelta(hours=1))  # login_time == starts_at_lt: excluded
        _session("before", LOWER - timedelta(hours=2), LOWER - timedelta(seconds=1))
        _session("inside", LOWER, LOWER + timedelta(seconds=36))  # starts at ends_at_gte: 0.01 h inside

        response = coord_client.get(f"{BASE}/user-lab-usage", {**WINDOW, "top": "10"})

        assert response.status_code == 200, response.content
        assert {row["remote_user"]: row["usage"] for row in response.json()["data"]} == {"inside": 0.01}

    def test_only_the_part_of_a_booking_inside_the_window_counts(self, coord_client):
        BenchBookingFactory(starts_at=LOWER - timedelta(hours=2), ends_at=LOWER)  # touches the start: 0 h
        BenchBookingFactory(starts_at=LOWER - timedelta(hours=1), ends_at=LOWER + timedelta(hours=1))  # 1 h inside
        BenchBookingFactory(starts_at=UPPER - timedelta(hours=1), ends_at=UPPER + timedelta(hours=3))  # 1 h inside
        BenchBookingFactory(starts_at=UPPER, ends_at=UPPER + timedelta(hours=2))  # starts at the end: excluded

        response = coord_client.get(f"{BASE}/project-usage", WINDOW)

        assert response.status_code == 200, response.content
        assert sum(row["usage"] for row in response.json()["data"]) == 2.0

    def test_only_the_part_of_a_session_inside_the_window_counts(self, coord_client):
        _session("half", LOWER - timedelta(hours=2), LOWER + timedelta(hours=2))  # 4 h session, 2 h inside
        _session("touch", LOWER - timedelta(hours=3), LOWER)  # touches the start: 0 h

        data = coord_client.get(f"{BASE}/user-lab-usage", {**WINDOW, "top": "10"}).json()["data"]

        assert {row["remote_user"]: row["usage"] for row in data} == {"half": 2.0}

    def test_lab_efficiency_counts_only_session_time_inside_the_window(self, coord_client):
        LabSessionLogFactory(
            bench=None,
            login_time=LOWER + timedelta(hours=2),
            logout_time=LOWER + timedelta(hours=6),
            active_duration_seconds=4 * 3600,
        )  # 4 h session, Monday 09:00-13:00 in the lab, 2 h inside a window that starts at 11:00
        window = {**WINDOW, "ends_at_gte": (LOWER + timedelta(hours=4)).isoformat()}

        data = coord_client.get(f"{BASE}/lab-efficiency", {**window, "top": "10"}).json()["data"]

        assert [row["duration"] for row in data] == [2.0]

    def test_lab_efficiency_does_not_count_a_booking_whose_session_only_touches_the_window(self, coord_client):
        LabSessionLogFactory(
            bench=None,
            booking_code="BOOKING-TOUCH",
            login_time=LOWER + timedelta(hours=2),
            logout_time=LOWER + timedelta(hours=4),
            active_duration_seconds=2 * 3600,
        )  # Monday 09:00-11:00 in the lab, official hours that end as the window starts
        window = {**WINDOW, "ends_at_gte": (LOWER + timedelta(hours=4)).isoformat()}

        data = coord_client.get(f"{BASE}/lab-efficiency", {**window, "top": "10"}).json()["data"]

        assert data == []

    def test_project_usage_counts_only_the_observed_time_inside_the_window(self, coord_client):
        ProjectUsageObservationFactory(
            period_start=LOWER - timedelta(days=1), period_end=LOWER + timedelta(days=1), booked_seconds=7200
        )  # 2 h over two days, half of the period inside

        data = coord_client.get(f"{BASE}/project-usage", WINDOW).json()["data"]

        assert {row["project_name"]: row["usage"] for row in data} == {
            ProjectUsageObservation.objects.values_list("project__project_name", flat=True).get(): 1.0
        }

    def test_user_booking_efficiency_clips_both_bookings_and_sessions(self, coord_client):
        creator = UserFactory(username="clipped")
        BenchBookingFactory(
            creator=creator, starts_at=LOWER - timedelta(hours=2), ends_at=LOWER + timedelta(hours=2)
        )  # 2 h booked inside
        _session("clipped", LOWER - timedelta(hours=3), LOWER + timedelta(hours=1))  # 1 h used inside

        data = coord_client.get(f"{BASE}/user-booking-efficiency", {**WINDOW, "top": "10"}).json()["data"]

        # Unclipped this would be 4 h used / 4 h booked = 1.0.
        assert {row["remote_user"]: row["efficiency"] for row in data} == {"clipped": 0.5}

    @pytest.mark.parametrize("lower", ["2026-03-02T09:00:00+07:00", "2026-03-02T02:00:00Z"])
    def test_timeframe_buckets_clipped_time_by_the_lab_clock_whatever_offset_the_client_sends(
        self, coord_client, lower
    ):
        # Monday 08:00-10:00 in the lab (TIME_ZONE, UTC+7), stored as 01:00Z-03:00Z; the window starts at 09:00.
        _session("tz", LOWER + timedelta(hours=1), LOWER + timedelta(hours=3))

        data = coord_client.get(
            f"{BASE}/lab-usage-by-timeframe", {"ends_at_gte": lower, "starts_at_lt": UPPER.isoformat()}
        ).json()["data"]

        assert {row["timeslot"]: row["usage"] for row in data if row["usage"]} == {"08h-10h": 1.0}

    def test_timeframe_takes_the_weekend_from_the_lab_clock(self, coord_client):
        lab = timezone.get_default_timezone()
        # Monday 05:00-06:00 in the lab is still Sunday in UTC; Saturday 05:00-06:00 is still Friday.
        _session("monday", datetime(2026, 3, 9, 5, tzinfo=lab), datetime(2026, 3, 9, 6, tzinfo=lab))
        _session("saturday", datetime(2026, 3, 7, 5, tzinfo=lab), datetime(2026, 3, 7, 6, tzinfo=lab))
        window = {"ends_at_gte": "2026-03-02T00:00:00+07:00", "starts_at_lt": "2026-03-10T00:00:00+07:00"}

        data = coord_client.get(f"{BASE}/lab-usage-by-timeframe", window).json()["data"]

        assert {row["timeslot"]: row["usage"] for row in data if row["usage"]} == {"04h-06h": 1.0}

    @pytest.mark.parametrize(
        ("lower", "upper"),
        [
            ("2026-03-02T09:00:00+07:00", "2026-03-02T17:00:00+07:00"),
            ("2026-03-02T02:00:00Z", "2026-03-02T10:00:00Z"),
            ("2026-03-01T21:00:00-05:00", "2026-03-02T05:00:00-05:00"),
        ],
    )
    def test_official_hours_are_the_labs_whatever_offset_the_client_sends(self, coord_client, lower, upper):
        # Monday 09:00-17:00 in the lab (TIME_ZONE, UTC+7), the same eight hours in three offsets; two of them used.
        _session("tz", LOWER + timedelta(hours=3), LOWER + timedelta(hours=5))
        window = {"ends_at_gte": lower, "starts_at_lt": upper}

        efficiency = coord_client.get(f"{BASE}/lab-efficiency", window).json()["data"]
        booked_vs_used = coord_client.get(f"{BASE}/booked-vs-used", window).json()["data"]

        assert [row["efficiency"] for row in efficiency] == [0.25]
        assert booked_vs_used["official_working_hours"] == 8.0

    @pytest.mark.parametrize("url", ["lab-efficiency", "booked-vs-used"])
    @pytest.mark.parametrize(
        ("lower", "upper"),
        [
            ("0001-01-01T00:00:00+14:00", "0001-01-02T00:00:00Z"),
            ("9999-12-30T00:00:00Z", "9999-12-31T23:00:00Z"),
        ],
    )
    def test_a_bound_with_no_lab_time_is_refused(self, coord_client, url, lower, upper):
        response = coord_client.get(f"{BASE}/{url}", {"ends_at_gte": lower, "starts_at_lt": upper})

        assert response.status_code == 400, response.content
        assert response.json()["error"]["code"] == "invalid_query"

    @pytest.mark.parametrize("url", ["lab-efficiency", "booked-vs-used"])
    @pytest.mark.parametrize("upper", ["2026-01-05T00:00:01+07:00", "9999-12-31T23:00:00Z"])
    def test_a_window_over_five_years_is_refused(self, coord_client, url, upper):
        # The longest window that starts on 1 January 2021 (1830 days) ends as 5 January 2026 begins in the lab.
        response = coord_client.get(f"{BASE}/{url}", {"ends_at_gte": "2021-01-01", "starts_at_lt": upper})

        assert response.status_code == 400, response.content
        assert response.json()["error"]["details"] == [
            {"field": "starts_at_lt", "code": "invalid_range", "message": "The window may cover at most 1830 days."}
        ]

    @pytest.mark.parametrize("url", ["lab-efficiency", "booked-vs-used"])
    def test_a_window_of_five_years_is_accepted(self, coord_client, url):
        window = {"ends_at_gte": "2021-01-01", "starts_at_lt": "2026-01-05"}

        assert coord_client.get(f"{BASE}/{url}", window).status_code == 200

    @pytest.mark.parametrize(
        "url",
        [
            "project-usage",
            "user-lab-usage",
            "user-booking-efficiency",
            "lab-usage-by-timeframe",
            "equipment-availability",
        ],
    )
    def test_reports_without_official_hours_still_accept_an_open_end(self, coord_client, url):
        window = {"ends_at_gte": "2026-03-02", "starts_at_lt": "9999-12-31"}

        assert coord_client.get(f"{BASE}/{url}", window).status_code == 200

    @pytest.mark.parametrize("url", ["lab-efficiency", "user-lab-usage", "lab-usage-by-timeframe"])
    @pytest.mark.parametrize("key", ["bogus", "from_date_time", "to_date_time"])
    def test_former_names_are_rejected_like_any_unknown_key(self, coord_client, url, key):
        response = coord_client.get(f"{BASE}/{url}", {**WINDOW, key: LOWER.isoformat()})

        assert response.status_code == 400
        error = response.json()["error"]
        assert error["code"] == "invalid_query"
        assert [detail["field"] for detail in error["details"]] == [key]

    @pytest.mark.parametrize(
        ("query", "field", "code"),
        [
            ({"ends_at_gte": LOWER.isoformat()}, "starts_at_lt", "required"),
            (
                {"ends_at_gte": "2026-03-02T00:00:00", "starts_at_lt": UPPER.isoformat()},
                "ends_at_gte",
                "invalid_format",
            ),
            ({"ends_at_gte": UPPER.isoformat(), "starts_at_lt": LOWER.isoformat()}, "starts_at_lt", "invalid_range"),
            ({"ends_at_gte": LOWER.isoformat(), "starts_at_lt": LOWER.isoformat()}, "starts_at_lt", "invalid_range"),
            ({**WINDOW, "order": "sideways"}, "order", "invalid_choice"),
        ],
    )
    def test_window_is_parsed_by_the_shared_temporal_field(self, coord_client, query, field, code):
        response = coord_client.get(f"{BASE}/user-lab-usage", query)

        assert response.status_code == 400
        details = response.json()["error"]["details"]
        assert [(detail["field"], detail["code"]) for detail in details] == [(field, code)]


class TestWindowHelpers:
    H = timedelta(hours=1)

    @pytest.mark.parametrize(
        ("start", "end", "seconds", "share"),
        [
            (LOWER - 2 * H, LOWER - H, 0.0, 0.0),  # before the window
            (LOWER - H, LOWER, 0.0, 0.0),  # touches the start
            (LOWER - H, LOWER + H, 3600.0, 0.5),  # crosses the start
            (LOWER + H, LOWER + 3 * H, 7200.0, 1.0),  # fully inside
            (UPPER - H, UPPER + 3 * H, 3600.0, 0.25),  # crosses the end
            (UPPER, UPPER + H, 0.0, 0.0),  # starts at the excluded end
            (LOWER - H, UPPER + H, (UPPER - LOWER).total_seconds(), (UPPER - LOWER) / (UPPER - LOWER + 2 * H)),
            (LOWER, LOWER, 0.0, 1.0),  # zero length at the included start
            (UPPER, UPPER, 0.0, 0.0),  # zero length at the excluded end
        ],
    )
    def test_overlap_and_share(self, start, end, seconds, share):
        assert overlap_seconds(start, end, LOWER, UPPER) == seconds
        assert share_in_window(start, end, LOWER, UPPER) == pytest.approx(share)


class TestInsightWindow:
    def test_booked_vs_used_counts_sessions_from_ends_at_gte_and_before_starts_at_lt(self, coord_client):
        _session("edge-lower", LOWER - timedelta(hours=1), LOWER)  # matched (logout_time >= ends_at_gte), 0 h inside
        _session("half", UPPER - timedelta(hours=1), UPPER + timedelta(hours=1))  # 1 h of its 2 h inside
        _session("edge-upper", UPPER, UPPER + timedelta(hours=2))  # excluded: login_time == starts_at_lt
        BenchBookingFactory(
            starts_at=UPPER, ends_at=UPPER + timedelta(hours=1), status=BookingStatus.COMPLETED
        )  # excluded: starts_at == starts_at_lt
        BenchBookingFactory(
            starts_at=LOWER - timedelta(hours=1), ends_at=LOWER, status=BookingStatus.COMPLETED
        )  # matched (ends_at == ends_at_gte) but no booked time inside: left out

        data = coord_client.get(f"{BASE}/booked-vs-used", WINDOW).json()["data"]

        assert data["total_used_hours"] == 1.0
        assert data["benches"] == []
        assert datetime.fromisoformat(data["period"]["starts_at"]) == LOWER
        assert datetime.fromisoformat(data["period"]["ends_at"]) == UPPER

    @pytest.mark.parametrize("url", ["booked-vs-used", "equipment-availability"])
    @pytest.mark.parametrize("old", ["from_date_time", "to_date_time"])
    def test_former_names_are_rejected_as_unknown_query_keys(self, coord_client, url, old):
        response = coord_client.get(f"{BASE}/{url}", {**WINDOW, old: LOWER.isoformat()})

        assert response.status_code == 400
        error = response.json()["error"]
        assert error["code"] == "invalid_query"
        assert [detail["field"] for detail in error["details"]] == [old]

    @pytest.mark.parametrize("url", ["lab-efficiency", "booked-vs-used", "equipment-availability"])
    def test_equal_bounds_are_an_empty_window(self, coord_client, url):
        response = coord_client.get(
            f"{BASE}/{url}", {"ends_at_gte": LOWER.isoformat(), "starts_at_lt": LOWER.isoformat()}
        )

        assert response.status_code == 400
        assert [detail["field"] for detail in response.json()["error"]["details"]] == ["starts_at_lt"]

    def test_naive_datetime_is_rejected(self, coord_client):
        response = coord_client.get(
            f"{BASE}/booked-vs-used", {"ends_at_gte": "2026-03-02T00:00:00", "starts_at_lt": UPPER.isoformat()}
        )

        assert response.status_code == 400


def _approved_booking(user, bench, starts_at: datetime, code: str) -> None:
    booking = BenchBooking(
        bench=bench,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=1),
        status=BookingStatus.EXPIRED,
        approval_status=BookingApprovalStatus.APPROVED,
        booking_code=code,
        approved_by=user,
    )
    booking.save(actor=user)


class TestNoShowWindow:
    def test_starts_at_gte_is_included_and_starts_at_lt_is_excluded(self, coord_client):
        member = grant_labs_role(UserFactory(username="range-member"), "member")
        bench = Bench.objects.create(sku="RANGE-B1", name="Range bench")
        _approved_booking(member, bench, LOWER, "RNG-0001")  # starts_at == starts_at_gte: included
        _approved_booking(member, bench, UPPER, "RNG-0002")  # starts_at == starts_at_lt: excluded
        _approved_booking(member, bench, LOWER - timedelta(seconds=1), "RNG-0003")

        response = coord_client.get(
            f"{BASE}/no-shows", {"starts_at_gte": LOWER.isoformat(), "starts_at_lt": UPPER.isoformat()}
        )

        assert response.status_code == 200, response.content
        assert response.json()["data"]["total_no_shows"] == 1

    @pytest.mark.parametrize("old", ["from_date_time", "to_date_time", "ends_at_gte"])
    def test_other_names_are_rejected_as_unknown_query_keys(self, coord_client, old):
        params = {"starts_at_gte": LOWER.isoformat(), "starts_at_lt": UPPER.isoformat(), old: LOWER.isoformat()}

        response = coord_client.get(f"{BASE}/no-shows", params)

        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_query"


class TestObservationRange:
    def test_date_gte_day_is_included_and_date_lt_day_is_excluded(self, coord_client):
        for day in (date(2026, 2, 28), date(2026, 3, 1), date(2026, 3, 31), date(2026, 4, 1)):
            start = timezone.make_aware(datetime.combine(day, time.min))
            BookingVolumeObservationFactory(period_start=start, period_end=start + timedelta(days=1), booking_count=1)

        response = coord_client.get(
            f"{BASE}/booking", {"unit": "month", "date_gte": "2026-03-01", "date_lt": "2026-04-01"}
        )

        assert response.status_code == 200, response.content
        assert response.json()["data"] == [{"year": 2026, "month": 3, "count": 2}]

    @pytest.mark.parametrize("old", ["date_after", "date_before"])
    def test_former_names_are_rejected_as_unknown_query_keys(self, coord_client, old):
        response = coord_client.get(f"{BASE}/booking", {"unit": "month", old: "2026-03-01"})

        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_query"

    def test_equal_bounds_are_rejected_on_date_lt(self, coord_client):
        response = coord_client.get(
            f"{BASE}/booking", {"unit": "week", "date_gte": "2026-03-01", "date_lt": "2026-03-01"}
        )

        assert response.status_code == 400
        assert [detail["field"] for detail in response.json()["error"]["details"]] == ["date_lt"]
