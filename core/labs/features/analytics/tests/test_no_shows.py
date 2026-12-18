"""No-show report (P2.3): derived from expired approved bookings; lab operators only."""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import Bench, BenchBooking, BookingApprovalStatus, BookingStatus
from core.users.tests.factories import UserFactory
from tests.factories import grant_labs_role

URL = "/api/labs/analytics/no-shows"
pytestmark = pytest.mark.django_db


def _booking(user, bench, days_ago, status, approval=BookingApprovalStatus.APPROVED, n=[0]):
    n[0] += 1
    starts = timezone.now() - timedelta(days=days_ago)
    booking = BenchBooking(
        bench=bench,
        starts_at=starts,
        ends_at=starts + timedelta(hours=1),
        status=status,
        approval_status=approval,
        booking_code=f"NS-{n[0]:04d}",
        cancellation_reason="x" if status == BookingStatus.CANCELLED else "",
        completed_at=starts + timedelta(hours=1) if status == BookingStatus.COMPLETED else None,
        approved_by=user if approval != BookingApprovalStatus.PENDING else None,
    )
    booking.save(actor=user)
    return booking


def _window():
    now = timezone.now()
    return {"from_date_time": (now - timedelta(days=30)).isoformat(), "to_date_time": now.isoformat()}


def test_report_counts_expired_approved_bookings_per_person_and_bench():
    alice = grant_labs_role(UserFactory(username="ns-alice"), "member")
    bob = grant_labs_role(UserFactory(username="ns-bob"), "member")
    bench = Bench.objects.create(sku="NS-B1", name="NS Bench")
    for status in (BookingStatus.EXPIRED, BookingStatus.EXPIRED, BookingStatus.COMPLETED):
        _booking(alice, bench, 3, status)
    _booking(bob, bench, 3, BookingStatus.COMPLETED)
    _booking(bob, bench, 3, BookingStatus.EXPIRED, approval=BookingApprovalStatus.PENDING)  # never approved
    _booking(bob, bench, 3, BookingStatus.CANCELLED)
    _booking(alice, bench, 60, BookingStatus.EXPIRED)  # outside the window

    client = APIClient()
    client.force_authenticate(grant_labs_role(UserFactory(username="ns-coord"), "coord"))
    by_user = client.get(URL, _window()).json()["data"]
    by_bench = client.get(URL, {**_window(), "group_by": "bench"}).json()["data"]

    assert (by_user["total_bookings"], by_user["total_no_shows"]) == (4, 2)
    assert [(row["user"]["id"], row["bookings"], row["no_shows"]) for row in by_user["rows"]] == [(alice.pk, 3, 2)]
    assert by_user["rows"][0]["no_show_rate"] == 0.667
    assert by_bench["rows"][0]["bench"]["id"] == bench.pk and by_bench["rows"][0]["user"] is None


def test_members_cannot_read_and_window_is_bounded():
    member = APIClient()
    member.force_authenticate(grant_labs_role(UserFactory(username="ns-member"), "member"))
    assert member.get(URL, _window()).status_code == 403

    coord = APIClient()
    coord.force_authenticate(grant_labs_role(UserFactory(username="ns-coord2"), "coord"))
    now = timezone.now()
    too_long = {"from_date_time": (now - timedelta(days=400)).isoformat(), "to_date_time": now.isoformat()}
    assert coord.get(URL, too_long).status_code == 400
