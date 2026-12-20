"""QRY-5 range parameters: ``_gte`` keeps a row equal to the bound, ``_lt`` drops it, former names are unknown keys."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from datetime import timezone as datetime_timezone

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import Bench, BenchBooking, BookingApprovalStatus, BookingStatus
from tests.factories import (
    BenchBookingFactory,
    BookingVolumeObservationFactory,
    LabSessionLogFactory,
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

    def test_session_ending_at_ends_at_gte_counts_and_session_starting_at_starts_at_lt_does_not(self, coord_client):
        _session("edge-lower", LOWER - timedelta(hours=1), LOWER)  # logout_time == ends_at_gte: included
        _session("edge-upper", UPPER, UPPER + timedelta(hours=1))  # login_time == starts_at_lt: excluded
        _session("before", LOWER - timedelta(hours=2), LOWER - timedelta(seconds=1))

        response = coord_client.get(f"{BASE}/user-lab-usage", {**WINDOW, "top": "10"})

        assert response.status_code == 200, response.content
        assert {row["remote_user"] for row in response.json()["data"]} == {"edge-lower"}

    def test_booking_ending_at_ends_at_gte_counts_and_booking_starting_at_starts_at_lt_does_not(self, coord_client):
        BenchBookingFactory(starts_at=LOWER - timedelta(hours=2), ends_at=LOWER)
        BenchBookingFactory(starts_at=UPPER, ends_at=UPPER + timedelta(hours=2))

        response = coord_client.get(f"{BASE}/project-usage", WINDOW)

        assert response.status_code == 200, response.content
        assert sum(row["usage"] for row in response.json()["data"]) == 2.0

    @pytest.mark.parametrize("extra", [{"bogus": "1"}, {"from_date_time": LOWER.isoformat()}])
    def test_former_names_are_ignored_like_any_unknown_key(self, coord_client, extra):
        assert coord_client.get(f"{BASE}/user-lab-usage", {**WINDOW, **extra}).status_code == 200

    def test_former_names_alone_do_not_supply_the_required_window(self, coord_client):
        response = coord_client.get(
            f"{BASE}/user-lab-usage", {"from_date_time": LOWER.isoformat(), "to_date_time": UPPER.isoformat()}
        )

        assert response.status_code == 400
        assert response.json()["error"]["code"] == "missing_dates"


class TestInsightWindow:
    def test_booked_vs_used_counts_sessions_from_ends_at_gte_and_before_starts_at_lt(self, coord_client):
        _session("edge-lower", LOWER - timedelta(hours=1), LOWER)  # included: logout_time >= ends_at_gte
        _session("edge-upper", UPPER, UPPER + timedelta(hours=2))  # excluded: login_time == starts_at_lt
        BenchBookingFactory(
            starts_at=UPPER, ends_at=UPPER + timedelta(hours=1), status=BookingStatus.COMPLETED
        )  # excluded: starts_at == starts_at_lt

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

    @pytest.mark.parametrize("url", ["booked-vs-used", "equipment-availability"])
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
