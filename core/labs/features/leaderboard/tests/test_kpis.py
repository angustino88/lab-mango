"""KPI definitions of the member and bench leaderboards (docs/proposed-kpi-catalogue.md)."""

from datetime import datetime
from datetime import timezone as dt_timezone

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.labs.features.leaderboard.public import (
    compute_leaderboard_lab,
    compute_leaderboard_persona,
    get_lab_profile,
    get_lab_weekly_usage,
    get_user_profile,
    get_user_weekly_usage,
)
from core.labs.features.leaderboard.queries.scorecard import BENCH_KPIS, AssessmentKpi
from core.labs.models import (
    Bench,
    BookingApprovalStatus,
    BookingStatus,
    ResourceCondition,
    ResourceDowntime,
    SessionAccessType,
)
from tests.factories import (
    BenchBookingFactory,
    BenchFactory,
    LabProjectFactory,
    LabSessionLogFactory,
    UserFactory,
)

START = datetime(2026, 4, 6, 0, 0, tzinfo=dt_timezone.utc)  # Monday
END = datetime(2026, 4, 10, 23, 59, tzinfo=dt_timezone.utc)  # Friday: 5 weekdays


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 4, day, hour, minute, tzinfo=dt_timezone.utc)


def lab(day: int, hour: int) -> datetime:
    """The lab's own clock, which official working hours (Mon-Fri 09:00-17:00) follow."""
    return datetime(2026, 4, day, hour, tzinfo=timezone.get_default_timezone())


def booking(owner, bench, day, start_hour, end_hour, **values):
    return BenchBookingFactory(
        bench=bench,
        requester=owner,
        starts_at=at(day, start_hour),
        ends_at=at(day, end_hour),
        status=values.pop("status", BookingStatus.COMPLETED),
        **values,
    )


def booked_session(owner, slot, login, logout, **values):
    return LabSessionLogFactory(
        user=owner,
        remote_user=owner.username,
        bench=slot.bench,
        booking=slot,
        booking_code=slot.booking_code,
        access_type=SessionAccessType.BOOKED,
        login_time=login,
        logout_time=logout,
        **values,
    )


def row_for(rows, pk):
    return next(row for row in rows if row["id"] == pk)


@pytest.mark.django_db
def test_booking_kpis_measure_attendance_use_of_slot_and_adherence():
    user = UserFactory(username="kpi-alice")
    bench = BenchFactory()
    attended = booking(user, bench, 7, 8, 12, project=LabProjectFactory(project_name="Apollo"))
    booking(user, bench, 8, 8, 12, status=BookingStatus.EXPIRED, project=None)  # a no-show
    booking(user, bench, 9, 8, 12, status=BookingStatus.CANCELLED)  # not expected: ignored
    booking(user, bench, 9, 13, 14, approval_status=BookingApprovalStatus.PENDING)  # not approved: ignored
    # Logged in 30 min early, left at 11:00: 3 h inside the 4 h slot, 0.5 h outside.
    booked_session(user, attended, at(7, 7, 30), at(7, 11), active_duration_seconds=3 * 3600)

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert row["total_bookings"] == 2
    assert row["no_show_bookings"] == 1
    assert row["booking_attendance"] == 0.5
    assert row["booking_utilization"] == round(3 / 8, 2)  # 3 h used of 8 h booked
    assert row["slot_adherence"] == round(3 / 3.5, 2)
    assert row["active_rate"] == round(3 / 3.5, 2)
    assert row["ad_hoc_rate"] == 0.0
    assert row["active_usage_minutes"] == 180.0
    assert row["total_usage_minutes"] == 210.0
    assert row["top_projects"] == ["Apollo"]


@pytest.mark.django_db
def test_no_bookings_is_not_full_compliance():
    user = UserFactory(username="kpi-adhoc")
    LabSessionLogFactory(user=user, remote_user=user.username, login_time=at(7, 9), logout_time=at(7, 10))

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert row["booking_attendance"] is None
    assert row["booking_utilization"] is None
    assert row["slot_adherence"] is None
    assert row["ad_hoc_rate"] == 1.0


@pytest.mark.django_db
def test_sessions_count_for_the_resolved_user_whatever_the_login_spelling():
    user = UserFactory(username="kpi-bob")
    LabSessionLogFactory(user=user, remote_user="CORP\\KPI-BOB", login_time=at(7, 9), logout_time=at(7, 10))
    LabSessionLogFactory(user=None, remote_user="corp\\Kpi-Bob", login_time=at(8, 9), logout_time=at(8, 10))

    assert row_for(compute_leaderboard_persona(START, END), user.pk)["total_sessions"] == 2


@pytest.mark.django_db
def test_access_location_follows_the_client_computer_name():
    """An unresolved name (the VPN address, 10.x) is home; a resolved computer name is office."""
    user = UserFactory(username="kpi-host")
    for host in ("10.99.4.21", "10.20.1.7", "PC-HCM-0231", "pc-hcm-0412.corp.example", "PC-HCM-0500"):
        LabSessionLogFactory(
            user=user, remote_user=user.username, remote_host=host, login_time=at(7, 9), logout_time=at(7, 10)
        )

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert (row["office_session_rate"], row["home_session_rate"], row["unknown_location_rate"]) == (0.6, 0.4, 0.0)
    assert row["access_location"] == "office"


@pytest.mark.django_db
@override_settings(LEADERBOARD_OFFICE_NETWORKS=["10.10.0.0/16"], LEADERBOARD_VPN_NETWORKS=["10.99.0.0/16"])
def test_without_a_computer_name_the_client_ip_decides():
    user = UserFactory(username="kpi-location")
    for ip in ("10.10.1.5", "10.10.2.7", "10.99.0.4", "81.2.69.160", "192.168.1.20", None):
        LabSessionLogFactory(
            user=user,
            remote_user=user.username,
            remote_host=None,
            remote_ip=ip,
            login_time=at(7, 9),
            logout_time=at(7, 10),
        )

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    # Office: 2. Home: the VPN address and the public address. Unknown: a private address in neither list, no IP.
    assert row["office_session_rate"] == round(2 / 6, 2)
    assert row["home_session_rate"] == round(2 / 6, 2)
    assert row["unknown_location_rate"] == round(2 / 6, 2)
    assert row["access_location"] == "office"  # ties go to the office


@pytest.mark.django_db
def test_access_location_is_unknown_without_office_networks():
    user = UserFactory(username="kpi-no-networks")
    LabSessionLogFactory(
        user=user,
        remote_user=user.username,
        remote_host=None,
        remote_ip="81.2.69.160",
        login_time=at(7, 9),
        logout_time=at(7, 10),
    )

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert (row["unknown_location_rate"], row["access_location"]) == (1.0, "unknown")


@pytest.mark.django_db
def test_booking_attendance_needs_use_inside_the_slot():
    user = UserFactory(username="kpi-attendance")
    bench = BenchFactory()
    used = booking(user, bench, 7, 8, 12)
    outside = booking(user, bench, 8, 8, 12)
    booked_session(user, used, at(7, 8), at(7, 9))
    booked_session(user, outside, at(8, 13), at(8, 14))  # linked, but wholly after the slot

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert (row["attended_bookings"], row["resolved_bookings"], row["booking_attendance"]) == (1, 2, 0.5)


@pytest.mark.django_db
def test_session_hours_count_concurrent_sessions_once_and_drive_the_score():
    """Five fully used bookings each; the member with fewer session hours scores lower."""
    heavy, light = UserFactory(username="kpi-heavy"), UserFactory(username="kpi-light")
    bench = BenchFactory()
    for day in range(6, 11):
        slot = booking(heavy, bench, day, 8, 12)
        booked_session(heavy, slot, at(day, 8), at(day, 12))
        booked_session(heavy, slot, at(day, 8), at(day, 12))  # concurrent: counted once
        short = booking(light, bench, day, 13, 14)
        booked_session(light, short, at(day, 13), at(day, 14))

    rows = compute_leaderboard_persona(START, END)
    heavy_row, light_row = row_for(rows, heavy.pk), row_for(rows, light.pk)

    assert heavy_row["session_hours"] == 20.0
    assert light_row["session_hours"] == 5.0
    assert heavy_row["session_hours_target"] == 12.5  # median of 20 h and 5 h
    # Attendance and utilization are on target for both; Release Rate does not apply (no unused time);
    # Session Hours attains 1.0 against 5 / 12.5 = 0.4.
    assert heavy_row["early_release_rate"] is None
    assert heavy_row["score"] == 100
    assert light_row["score"] == round(100 * (1 + 1 + 0.4) / 3)
    assert [row["id"] for row in rows][:2] == [heavy.pk, light.pk]


@pytest.mark.django_db
def test_too_few_finished_bookings_has_no_score_and_ranks_last():
    user = UserFactory(username="kpi-few")
    slot = booking(user, BenchFactory(), 7, 8, 12)
    booked_session(user, slot, at(7, 8), at(7, 12))

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert row["resolved_bookings"] == 1
    assert row["score"] is None


@pytest.mark.django_db
def test_scoped_computation_matches_the_full_ranking():
    user = UserFactory(username="kpi-scope")
    LabSessionLogFactory(user=None, remote_user="CORP\\kpi-scope", login_time=at(7, 9), logout_time=at(7, 11))
    LabSessionLogFactory(user=UserFactory(), remote_user="someone-else", login_time=at(7, 9), logout_time=at(7, 10))

    full = row_for(compute_leaderboard_persona(START, END), user.pk)
    scoped = compute_leaderboard_persona(START, END, user_id=user.pk)

    assert scoped == [full]


@pytest.mark.django_db
def test_lab_kpis_use_the_bench_at_login_and_stay_at_five_queries():
    owner = UserFactory()
    bench = BenchFactory()
    slot = booking(owner, bench, 7, 8, 12)
    booking(owner, bench, 8, 8, 12, status=BookingStatus.EXPIRED)  # a no-show: held 4 h, unused
    booked_session(owner, slot, at(7, 8), at(7, 12), active_duration_seconds=2 * 3600)
    LabSessionLogFactory(bench=bench, remote_user="guest", login_time=at(7, 11), logout_time=at(7, 13))
    for _ in range(5):
        BenchFactory()

    ContentType.objects.get_for_model(Bench)  # cached per process in production
    with CaptureQueriesContext(connection) as queries:
        rows = compute_leaderboard_lab(START, END)
    row = row_for(rows, bench.pk)

    assert len(queries.captured_queries) == 5  # benches, sessions, bookings, booked sessions, downtime
    assert row["total_sessions"] == 2
    assert row["active_users"] == 2
    assert row["availability"] == 1.0
    assert row["session_hours"] == 6.0  # 4 h + 2 h, the overlap counted for each member
    assert row["utilization_rate"] == round(2 * 60 / (5 * 480), 2)  # 15:00-20:00 lab time, 2 h official
    assert row["booking_fill"] == round(8 * 60 / (5 * 480), 2)  # both bookings held their 4 h
    assert (row["reserved_unused_minutes"], row["reserved_unused_rate"]) == (240.0, 0.5)
    assert (row["total_bookings"], row["no_show_bookings"], row["booking_attendance"]) == (2, 1, 0.5)
    assert row["booking_utilization"] == 0.5  # 4 h used of 8 h booked


@pytest.mark.django_db
def test_bench_utilization_counts_only_official_working_hours():
    evening, weekend, overnight = BenchFactory(), BenchFactory(), BenchFactory()
    LabSessionLogFactory(bench=evening, login_time=lab(7, 15), logout_time=lab(7, 21))  # Tuesday
    LabSessionLogFactory(bench=weekend, login_time=lab(11, 9), logout_time=lab(11, 17))  # Saturday
    LabSessionLogFactory(bench=overnight, login_time=lab(6, 16), logout_time=lab(8, 10))  # Monday to Wednesday

    # Monday to Sunday: 40 working hours.
    rows = {row["id"]: row for row in compute_leaderboard_lab(lab(6, 0), lab(13, 0))}

    # Session Hours still counts all the work.
    assert [(rows[b.pk]["utilization_rate"], rows[b.pk]["session_hours"]) for b in (evening, weekend, overnight)] == [
        (round(2 / 40, 2), 6.0),
        (0.0, 8.0),
        (round((1 + 8 + 1) / 40, 2), 42.0),
    ]


@pytest.mark.django_db
def test_bench_utilization_counts_overlaps_once_and_leaves_out_gaps():
    bench = BenchFactory()
    for start, end in ((9, 13), (10, 11), (12, 15), (16, 17)):
        LabSessionLogFactory(bench=bench, login_time=lab(7, start), logout_time=lab(7, end))

    row = compute_leaderboard_lab(lab(7, 0), lab(8, 0), bench_id=bench.pk)[0]

    assert row["utilization_rate"] == round(7 / 8, 2)  # 09:00-15:00 and 16:00-17:00


@pytest.mark.django_db
def test_bench_utilization_leaves_out_time_after_the_window():
    bench = BenchFactory()
    LabSessionLogFactory(bench=bench, login_time=lab(7, 16), logout_time=lab(8, 17))

    row = compute_leaderboard_lab(lab(7, 0), lab(8, 0), bench_id=bench.pk)[0]

    assert row["utilization_rate"] == round(1 / 8, 2)


@pytest.mark.django_db
def test_recorded_bench_downtime_reduces_availability():
    bench = BenchFactory()
    ResourceDowntime.for_new_resource(
        bench, condition=ResourceCondition.IN_MAINTENANCE, starts_at=at(7, 0), ends_at=at(8, 0)
    ).save()
    LabSessionLogFactory(bench=bench, login_time=lab(8, 9), logout_time=lab(8, 17))
    window = END - START

    row = compute_leaderboard_lab(START, END, bench_id=bench.pk)[0]

    assert row["downtime_minutes"] == 24 * 60
    assert row["availability"] == round(1 - 86400 / window.total_seconds(), 2)
    assert row["available_minutes"] == round(5 * 480 * row["availability"], 2)
    assert row["utilization_rate"] == 0.25  # one working day of the four left


@pytest.mark.django_db
def test_release_figures_report_hours_released():
    user = UserFactory(username="kpi-release")
    slot = booking(user, BenchFactory(), 7, 8, 12, completed_at=at(7, 9))
    booked_session(user, slot, at(7, 8), at(7, 9))

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert (row["early_release_rate"], row["released_hours"]) == (1.0, 3.0)


@pytest.mark.django_db
def test_a_booking_counts_all_its_sessions_once_merged():
    """4 h booking used by three sessions, two of them overlapping: 08-09, 08:30-09:30, 10-11."""
    user = UserFactory(username="kpi-multi")
    slot = booking(user, BenchFactory(), 7, 8, 12)
    booked_session(user, slot, at(7, 8), at(7, 9))
    booked_session(user, slot, at(7, 8, 30), at(7, 9, 30))  # concurrent with the first: counted once
    booked_session(user, slot, at(7, 10), at(7, 11))

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert row["total_bookings"] == 1
    assert row["booking_attendance"] == 1.0
    assert row["booking_utilization"] == round(2.5 / 4, 2)  # 08:00-09:30 and 10:00-11:00 of 4 h
    assert row["slot_adherence"] == 1.0
    # Completed by the job at its end: the hour after the last session stayed reserved.
    assert row["early_release_rate"] == 0.0
    assert row["idle_reserved_minutes"] == 60.0


@pytest.mark.django_db
def test_finishing_close_to_the_end_is_not_idle_reserved_time():
    user = UserFactory(username="kpi-close")
    slot = booking(user, BenchFactory(), 7, 8, 12)
    booked_session(user, slot, at(7, 8), at(7, 11, 50))  # 10 minutes before the end

    row = row_for(compute_leaderboard_persona(START, END), user.pk)

    assert row["early_release_rate"] is None
    assert row["idle_reserved_minutes"] == 0.0


@pytest.mark.django_db
def test_weekly_usage_spreads_session_minutes_over_weekday_and_hour():
    user, bench = UserFactory(username="kpi-weekly"), BenchFactory()
    # Tuesday 7 April, 09:30-11:00 Asia/Ho_Chi_Minh (UTC+7) = 02:30-04:00 UTC.
    LabSessionLogFactory(
        user=user, remote_user=user.username, bench=bench, login_time=at(7, 2, 30), logout_time=at(7, 4)
    )

    for slots in (get_user_weekly_usage(user.pk, START, END), get_lab_weekly_usage(bench.pk, START, END)):
        used = {(s["day"], s["hour"]): s["usage"] for s in slots if s["usage"]}
        assert len(slots) == 168
        assert used == {(2, 9): 30.0, (2, 10): 60.0}  # day 0 is Sunday


@pytest.mark.django_db
def test_profiles_report_the_leaderboard_figures_and_top_projects():
    user, bench = UserFactory(username="kpi-profile"), BenchFactory()
    slot = booking(user, bench, 7, 8, 12, project=LabProjectFactory(project_name="Apollo"))
    booked_session(user, slot, at(7, 8), at(7, 12))

    user_profile = get_user_profile(user.pk, START, END)
    bench_profile = get_lab_profile(bench.pk, START, END)

    assert (user_profile["total_sessions"], user_profile["top_projects"]) == (1, ["Apollo"])
    assert (bench_profile["total_sessions"], bench_profile["active_users"], bench_profile["top_projects"]) == (
        1,
        1,
        ["Apollo"],
    )


@pytest.mark.parametrize(
    ("value", "status", "attainment"),
    [(0.70, "met", 1.0), (0.69, "near", 0.69 / 0.70), (0.55, "near", 0.55 / 0.70), (0.54, "below", 0.54 / 0.70)],
)
def test_bench_utilization_target_is_70_percent(value, status, attainment):
    kpi = next(d for d in BENCH_KPIS if d.kpi == AssessmentKpi.BENCH_UTILIZATION_RATE)

    assert kpi.target == 0.70
    assert kpi.status(value, kpi.target) == status
    assert kpi.attainment(value, kpi.target) == pytest.approx(attainment)
