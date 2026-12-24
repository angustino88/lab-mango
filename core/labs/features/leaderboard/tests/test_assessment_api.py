"""KPI assessment endpoints: coordinator/admin only; scorecard, rating, strengths, development areas, trend."""

from datetime import datetime
from datetime import timezone as dt_timezone

import pytest
from rest_framework.test import APIClient

from core.labs.models import BookingStatus, SessionAccessType
from tests.factories import BenchBookingFactory, BenchFactory, LabSessionLogFactory, UserFactory, grant_labs_role

RANGE = {"date_gte": "2026-04-06", "date_lt": "2026-04-11"}  # Mon-Fri; previous period is the week before


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 4, day, hour, minute, tzinfo=dt_timezone.utc)


def client_for(role: str) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=grant_labs_role(UserFactory(), role))
    return api


def booked_day(user, bench, day, *, attend=True, active_hours=4):
    slot = BenchBookingFactory(
        bench=bench,
        requester=user,
        starts_at=at(day, 8),
        ends_at=at(day, 12),
        status=BookingStatus.COMPLETED if attend else BookingStatus.EXPIRED,
    )
    if attend:
        LabSessionLogFactory(
            user=user,
            remote_user=user.username,
            bench=bench,
            booking=slot,
            booking_code=slot.booking_code,
            access_type=SessionAccessType.BOOKED,
            login_time=at(day, 8),
            logout_time=at(day, 12),
            active_duration_seconds=active_hours * 3600,
        )
    return slot


@pytest.mark.django_db
def test_assessments_are_for_coordinators_and_admins_only():
    user, bench = UserFactory(), BenchFactory()
    member = client_for("member")
    assert member.get(f"/api/labs/leaderboard/users/{user.pk}/assessment", RANGE).status_code == 403
    assert member.get(f"/api/labs/benches/{bench.pk}/assessment", RANGE).status_code == 403
    # The rankings themselves stay visible to every lab member.
    assert member.get("/api/labs/leaderboard/persona", RANGE).status_code == 200

    coordinator = client_for("coord")
    assert coordinator.get(f"/api/labs/leaderboard/users/{user.pk}/assessment", RANGE).status_code == 200
    assert coordinator.get(f"/api/labs/benches/{bench.pk}/assessment", RANGE).status_code == 200
    assert coordinator.get("/api/labs/leaderboard/users/999999/assessment", RANGE).status_code == 404


@pytest.mark.django_db
def test_a_lab_member_reads_their_own_assessment_only():
    me = grant_labs_role(UserFactory(), "member")
    other = UserFactory()
    api = APIClient()
    api.force_authenticate(user=me)

    assert api.get(f"/api/labs/leaderboard/users/{me.pk}/assessment", RANGE).status_code == 200
    assert api.get(f"/api/labs/leaderboard/users/{other.pk}/assessment", RANGE).status_code == 403
    assert api.get(f"/api/labs/benches/{BenchFactory().pk}/assessment", RANGE).status_code == 403

    no_role = UserFactory()  # no Labs role: not even their own
    outsider = APIClient()
    outsider.force_authenticate(user=no_role)
    assert outsider.get(f"/api/labs/leaderboard/users/{no_role.pk}/assessment", RANGE).status_code == 403


@pytest.mark.django_db
def test_user_assessment_reports_strengths_development_areas_and_trend():
    user, bench = UserFactory(username="assess-alice"), BenchFactory()
    for day in (6, 7, 8, 9):  # four booked, fully used days
        booked_day(user, bench, day)
    booked_day(user, bench, 10, attend=False)  # one no-show
    # Previous period (1-5 April): two no-shows, one booking used for 1 h and never released.
    for day in (1, 2):
        booked_day(user, bench, day, attend=False)
    for day in (3, 4):
        booked_day(user, bench, day)
    short = booked_day(user, bench, 5, attend=False)
    LabSessionLogFactory(
        user=user,
        remote_user=user.username,
        bench=bench,
        booking=short,
        booking_code=short.booking_code,
        access_type=SessionAccessType.BOOKED,
        login_time=at(5, 8),
        logout_time=at(5, 9),
    )

    data = client_for("coord").get(f"/api/labs/leaderboard/users/{user.pk}/assessment", RANGE).json()["data"]

    kpis = {kpi["kpi"]["value"]: kpi for kpi in data["kpis"]}
    assert list(kpis) == ["booking_attendance", "booking_utilization_rate", "release_rate", "session_hours"]
    assert kpis["booking_attendance"]["value"] == 0.8
    assert kpis["booking_attendance"]["target"] == 0.9
    assert kpis["booking_attendance"]["status"]["value"] == "near"
    assert kpis["booking_utilization_rate"]["status"]["value"] == "met"
    assert kpis["release_rate"]["status"]["value"] == "not_applicable"  # no unused booked time left
    hours = kpis["session_hours"]
    assert (hours["unit"]["value"], hours["value"], hours["target"], hours["attainment"]) == ("hours", 16.0, 16.0, 1.0)

    assert [s["kpi"]["value"] for s in data["strengths"]] == ["booking_utilization_rate", "session_hours"]
    assert data["strengths"][0]["text"] == "Books the right length: sessions covered 80% of booked time."

    area = data["development_areas"][0]
    assert area["kpi"]["value"] == "booking_attendance"
    assert area["text"] == "Booking Attendance is 80%: 4 of 5 finished bookings were used."
    assert area["recommendation"].startswith("Cancel bookings")

    # (0.8 / 0.9 + 1 + 1) / 3; previous (0.6 / 0.9 + 0.45 / 0.75 + 0 + 1) / 4.
    assert (data["score"], data["previous_score"]) == (96, 57)
    assert data["rating"]["value"] == "exceeds"
    assert data["summary"] == (
        "Up 39 points on the previous period (57/100). Key strength: booking utilization. "
        "Main focus: booking attendance."
    )
    assert data["period"]["starts_at"].startswith("2026-04-06")


@pytest.mark.django_db
def test_too_little_activity_is_not_rated():
    user = UserFactory(username="assess-new")
    LabSessionLogFactory(user=user, remote_user=user.username, login_time=at(7, 9), logout_time=at(7, 10))

    data = client_for("coord").get(f"/api/labs/leaderboard/users/{user.pk}/assessment", RANGE).json()["data"]

    assert data["rating"]["value"] == "insufficient_data"
    assert data["score"] is None
    assert data["summary"] == "Not enough activity for a rating (1 sessions and 0 bookings in the period)."


@pytest.mark.django_db
def test_bench_assessment_flags_low_utilisation_with_a_recommendation():
    owner, bench = UserFactory(), BenchFactory()
    booked_day(owner, bench, 6, active_hours=1)  # 15:00-19:00 lab time: 2 of the 40 official hours
    for day in (7, 8):
        booked_day(owner, bench, day, attend=False)

    data = client_for("coord").get(f"/api/labs/benches/{bench.pk}/assessment", RANGE).json()["data"]

    kpis = [kpi["kpi"]["value"] for kpi in data["kpis"]]
    assert kpis == [
        "availability",
        "bench_utilization_rate",
        "booking_occupancy_rate",
        "reserved_unused_rate",
        "session_hours",
    ]
    areas = {area["kpi"]["value"]: area for area in data["development_areas"]}
    assert areas["bench_utilization_rate"]["severity"]["value"] == "below"
    assert areas["bench_utilization_rate"]["text"] == "Low utilization: sessions ran 5% of available working hours."
    assert areas["reserved_unused_rate"]["text"] == (
        "8 h booked but unused (67% of held time), from no-shows and unreleased bookings."
    )
    assert data["score"] < 70


@pytest.mark.django_db
def test_early_release_rate_credits_completing_the_booking_when_done():
    """4 h booked, used for 1 h, then either completed straight away or left reserved."""
    bench = BenchFactory()
    releaser, holder = UserFactory(username="assess-releaser"), UserFactory(username="assess-holder")
    for user, completed_at in ((releaser, at(6, 9)), (holder, at(6, 12))):
        slot = BenchBookingFactory(
            bench=bench if user is releaser else BenchFactory(),
            requester=user,
            starts_at=at(6, 8),
            ends_at=at(6, 12),
            status=BookingStatus.COMPLETED,
            completed_at=completed_at,
        )
        LabSessionLogFactory(
            user=user,
            remote_user=user.username,
            bench=slot.bench,
            booking=slot,
            booking_code=slot.booking_code,
            access_type=SessionAccessType.BOOKED,
            login_time=at(6, 8),
            logout_time=at(6, 9),
        )

    coordinator = client_for("coord")
    released = coordinator.get(f"/api/labs/leaderboard/users/{releaser.pk}/assessment", RANGE).json()["data"]
    held = coordinator.get(f"/api/labs/leaderboard/users/{holder.pk}/assessment", RANGE).json()["data"]

    def kpi(data, key):
        return next(k for k in data["kpis"] if k["kpi"]["value"] == key)

    # Booking utilisation is 25 % either way: over-booking is still visible.
    assert kpi(released, "booking_utilization_rate")["value"] == 0.25
    assert kpi(held, "booking_utilization_rate")["value"] == 0.25
    assert kpi(released, "release_rate")["value"] == 1.0
    assert kpi(held, "release_rate")["value"] == 0.0
    area = next(a for a in held["development_areas"] if a["kpi"]["value"] == "release_rate")
    assert (
        area["text"] == "Only 0% of unused booked time was released: 3 h stayed reserved after the last session ended."
    )
