"""Fair-use booking limits (P2.4): no rule means no limit; horizon, active bookings, weekly hours."""

import threading
from datetime import datetime, timedelta

import pytest
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.bench_bookings.application.limits import week_start
from core.labs.features.bench_bookings.tests.conftest import place_computer
from core.labs.models import Bench, BenchBooking, BenchBookingLimit, BenchType, BookingStatus
from core.users.tests.factories import UserFactory
from tests.factories import grant_labs_role

URL = "/api/labs/bench-bookings"


def _at(days: int, hour: int) -> datetime:
    """A local time ``days`` from the start of next week, so all such bookings fall in one week."""
    monday = week_start(timezone.now()) + timedelta(days=7)
    return timezone.localtime(monday).replace(hour=hour) + timedelta(days=days)


def _body(bench, project, starts_at, hours=1):
    return {
        "bench_id": bench.pk,
        "project_id": project.pk,
        "reason": "Test",
        "starts_at": starts_at.isoformat(),
        "ends_at": (starts_at + timedelta(hours=hours)).isoformat(),
    }


def _refused(response, rule):
    assert response.status_code == 409, response.content
    error = response.json()["error"]
    assert error["code"] == "booking_limit_exceeded"
    assert error["details"][0]["field"] == f"limits.{rule}"
    assert error["details"][0]["code"] == rule


@pytest.mark.django_db
class TestLimits:
    def test_without_a_rule_nothing_is_limited(self, api_client, bench, project):
        for day in range(6):
            assert api_client.post(URL, _body(bench, project, _at(day, 9), hours=4), format="json").status_code == 201
        far = timezone.now() + timedelta(days=400)
        assert api_client.post(URL, _body(bench, project, far), format="json").status_code == 201

    def test_horizon(self, api_client, bench, project):
        BenchBookingLimit.objects.create(max_horizon_days=30)
        assert (
            api_client.post(URL, _body(bench, project, timezone.now() + timedelta(days=29)), format="json").status_code
            == 201
        )
        _refused(
            api_client.post(URL, _body(bench, project, timezone.now() + timedelta(days=31)), format="json"),
            "max_horizon_days",
        )

    def test_active_bookings_count_only_reserving_upcoming_ones(self, api_client, bench, project, actor):
        BenchBookingLimit.objects.create(max_active_bookings=2)
        first = api_client.post(URL, _body(bench, project, _at(0, 9)), format="json").json()["data"]
        api_client.post(URL, _body(bench, project, _at(1, 9)), format="json")

        _refused(api_client.post(URL, _body(bench, project, _at(2, 9)), format="json"), "max_active_bookings")

        api_client.post(f"{URL}/{first['id']}/actions/cancel", {"reason": "Free a slot"}, format="json")
        assert api_client.post(URL, _body(bench, project, _at(2, 9)), format="json").status_code == 201

    def test_moving_a_booking_does_not_count_itself(self, api_client, bench, project):
        BenchBookingLimit.objects.create(max_active_bookings=1, max_hours_per_week=2)
        booking = api_client.post(URL, _body(bench, project, _at(0, 9), hours=2), format="json").json()["data"]

        moved = api_client.patch(
            f"{URL}/{booking['id']}",
            {"starts_at": _at(1, 9).isoformat(), "ends_at": (_at(1, 9) + timedelta(hours=2)).isoformat()},
            format="json",
        )
        assert moved.status_code == 200, moved.content

    def test_hours_per_week(self, api_client, bench, project):
        BenchBookingLimit.objects.create(max_hours_per_week=6)
        assert api_client.post(URL, _body(bench, project, _at(0, 8), hours=4), format="json").status_code == 201
        _refused(api_client.post(URL, _body(bench, project, _at(1, 8), hours=3), format="json"), "max_hours_per_week")
        assert api_client.post(URL, _body(bench, project, _at(1, 8), hours=2), format="json").status_code == 201
        # Next week starts again from zero.
        assert api_client.post(URL, _body(bench, project, _at(7, 8), hours=4), format="json").status_code == 201

    def test_a_bench_type_rule_replaces_the_default_and_counts_only_that_type(self, api_client, bench, project, actor):
        laser = BenchType.objects.create(name="Laser")
        laser_bench = place_computer(
            Bench.objects.create(sku="BB-LASER", name="Laser bench", type=laser), sku="BB-PC-L"
        )
        BenchBookingLimit.objects.create(max_active_bookings=1)
        BenchBookingLimit.objects.create(bench_type=laser, max_active_bookings=2)

        assert api_client.post(URL, _body(bench, project, _at(0, 9)), format="json").status_code == 201
        _refused(api_client.post(URL, _body(bench, project, _at(1, 9)), format="json"), "max_active_bookings")
        assert api_client.post(URL, _body(laser_bench, project, _at(1, 9)), format="json").status_code == 201
        assert api_client.post(URL, _body(laser_bench, project, _at(2, 9)), format="json").status_code == 201
        _refused(api_client.post(URL, _body(laser_bench, project, _at(3, 9)), format="json"), "max_active_bookings")

    def test_coordinators_are_not_limited(self, bench, project):
        BenchBookingLimit.objects.create(max_active_bookings=1, max_horizon_days=1)
        client = APIClient()
        client.force_authenticate(grant_labs_role(UserFactory(username="limit-coord"), "coord"))
        assert client.post(URL, _body(bench, project, _at(0, 9)), format="json").status_code == 201
        assert client.post(URL, _body(bench, project, _at(1, 9)), format="json").status_code == 201

    def test_check_reports_the_limit_and_policy_shows_the_default(self, api_client, bench, project):
        BenchBookingLimit.objects.create(max_active_bookings=1, max_hours_per_week=10)
        api_client.post(URL, _body(bench, project, _at(0, 9)), format="json")

        check = api_client.post(f"{URL}/actions/check", _body(bench, project, _at(1, 9)), format="json").json()["data"]
        policy = api_client.get(f"{URL}/policy").json()["data"]

        assert check["results"][0]["problems"][0]["code"] == "booking_limit_exceeded"
        assert (policy["max_active_bookings"], policy["max_hours_per_week"], policy["max_horizon_days"]) == (
            1,
            10,
            None,
        )
        assert policy["has_bench_type_limits"] is False

    def test_series_occurrences_count_against_the_limit(self, api_client, bench, project):
        BenchBookingLimit.objects.create(max_active_bookings=2)
        monday = timezone.localtime(week_start(timezone.now()) + timedelta(days=7)).date()
        body = {
            "bench_id": bench.pk,
            "project_id": project.pk,
            "reason": "Course",
            "weekdays": [1],
            "start_date": monday.isoformat(),
            "start_time": "09:00",
            "end_time": "10:00",
            "count": 3,
            "skip_unavailable": True,
        }
        data = api_client.post("/api/labs/bench-booking-series", body, format="json").json()["data"]
        assert len(data["occurrences"]) == 2
        assert data["skipped"][0]["problems"][0]["code"] == "booking_limit_exceeded"


@pytest.mark.django_db(transaction=True)
def test_concurrent_bookings_by_one_person_respect_the_cap(actor, bench, other_bench, project):
    """Two requests on different benches race; the holder lock makes the second see the first."""
    BenchBookingLimit.objects.create(max_active_bookings=1)
    statuses: list[int] = []
    barrier = threading.Barrier(2)

    def book(target, day):
        client = APIClient()
        client.force_authenticate(actor)
        barrier.wait()
        try:
            statuses.append(client.post(URL, _body(target, project, _at(day, 9)), format="json").status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=book, args=(bench, 0)), threading.Thread(target=book, args=(other_bench, 1))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(statuses) == [201, 409]
    assert BenchBooking.objects.filter(status=BookingStatus.RESERVED).count() == 1
