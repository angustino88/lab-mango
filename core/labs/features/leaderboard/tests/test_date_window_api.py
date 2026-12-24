"""Leaderboard KPI window: ``date_gte`` (included) / ``date_lt`` (excluded), request standard QRY-5."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from freezegun import freeze_time
from rest_framework.test import APIClient

from core.labs.features.leaderboard.public import get_all_time_window
from core.labs.models import BookingStatus
from tests.factories import BenchBookingFactory, BenchFactory, LabSessionLogFactory, UserFactory, grant_labs_role


def _midnight(day: int) -> datetime:
    return datetime(2026, 4, day, tzinfo=ZoneInfo(settings.TIME_ZONE))


@pytest.fixture()
def api(db):
    client = APIClient()
    client.force_authenticate(user=grant_labs_role(UserFactory(), "coord"))
    return client


@pytest.mark.django_db
def test_login_at_date_gte_midnight_counts_and_at_date_lt_midnight_does_not(api):
    user = UserFactory(username="window-pilot")
    for login in (_midnight(6), _midnight(11) - timedelta(microseconds=1), _midnight(11)):
        LabSessionLogFactory(remote_user=user.username, login_time=login, logout_time=login + timedelta(hours=1))

    response = api.get(
        f"/api/labs/leaderboard/users/{user.pk}/profile", {"date_gte": "2026-04-06", "date_lt": "2026-04-11"}
    )

    assert response.status_code == 200
    assert response.json()["data"]["total_sessions"] == 2


@pytest.mark.django_db
def test_assessment_period_is_half_open(api):
    user = UserFactory(username="window-assessed")

    data = api.get(
        f"/api/labs/leaderboard/users/{user.pk}/assessment", {"date_gte": "2026-04-06", "date_lt": "2026-04-11"}
    ).json()["data"]

    assert datetime.fromisoformat(data["period"]["starts_at"]) == _midnight(6)
    assert datetime.fromisoformat(data["period"]["ends_at"]) == _midnight(11)
    # The previous period has the same length (five days) and ends where the period starts.
    assert datetime.fromisoformat(data["previous_period"]["starts_at"]) == _midnight(1)
    assert datetime.fromisoformat(data["previous_period"]["ends_at"]) == _midnight(6)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("query", "field", "top_code", "code"),
    [
        ({"date_gte": "2026-04-06", "date_lt": "2026-04-06"}, "date_lt", "validation_failed", "invalid_range"),
        ({"date_gte": "2026-04-07", "date_lt": "2026-04-06"}, "date_lt", "validation_failed", "invalid_range"),
        ({"date_gte": "2026-4-6"}, "date_gte", "validation_failed", "invalid_format"),
        ({"date_lt": "2026-04-06T00:00:00Z"}, "date_lt", "validation_failed", "invalid_format"),
        ({"date_gte": ""}, "date_gte", "validation_failed", "blank"),
        ({"date_gte": "2021-01-01", "date_lt": "2026-01-06"}, "date_lt", "invalid_query", "invalid"),
        ({"all_time": "true", "date_gte": "2026-04-06"}, "all_time", "validation_failed", "invalid"),
        ({"all_time": "true", "date_lt": "2026-04-06"}, "all_time", "validation_failed", "invalid"),
        ({"all_time": "1"}, "all_time", "validation_failed", "invalid_choice"),
    ],
)
def test_invalid_window_is_400_on_the_parameter(api, query, field, top_code, code):
    response = api.get("/api/labs/leaderboard/persona", query)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == top_code
    assert [(detail["field"], detail["code"]) for detail in error["details"]] == [(field, code)]


@pytest.mark.django_db
@pytest.mark.parametrize("old_name", ["start_" + "date", "end_" + "date"])
def test_removed_names_are_rejected_like_other_unknown_keys(api, old_name):
    # validate_query allowlists the query (QRY-1): a removed name is an unknown key.
    for key in (old_name, "unknown_key"):
        response = api.get("/api/labs/leaderboard/persona", {key: "2026-04-06"})
        assert response.status_code == 400
        error = response.json()["error"]
        assert error["code"] == "invalid_query"
        assert [detail["field"] for detail in error["details"]] == [key]


@pytest.mark.django_db
@pytest.mark.parametrize("subject", ["user", "bench"])
def test_weekly_usage_follows_the_half_open_window(api, subject):
    user, bench = UserFactory(username="window-weekly"), BenchFactory()
    # Monday 6 April 00:00 is in the window; Saturday 11 April 00:00 is the excluded end.
    for login in (_midnight(6), _midnight(11)):
        LabSessionLogFactory(
            user=user, remote_user=user.username, bench=bench, login_time=login, logout_time=login + timedelta(hours=1)
        )
    url = {
        "user": f"/api/labs/leaderboard/users/{user.pk}/weekly-usage",
        "bench": f"/api/labs/benches/{bench.pk}/weekly-usage",
    }[subject]

    response = api.get(url, {"date_gte": "2026-04-06", "date_lt": "2026-04-11"})

    assert response.status_code == 200
    slots = response.json()["data"]
    assert len(slots) == 168
    assert {(slot["day"], slot["hour"]): slot["usage"] for slot in slots if slot["usage"]} == {(1, 0): 60.0}
    assert api.get(url, {"unknown_key": "1"}).status_code == 400


@pytest.mark.django_db
def test_member_ranking_query_count_does_not_grow_with_members(api, django_assert_num_queries):
    window = {"date_gte": "2026-04-06", "date_lt": "2026-04-11"}

    def add_members(count):
        for _ in range(count):
            user = UserFactory()
            LabSessionLogFactory(
                user=user,
                remote_user=user.username,
                login_time=_midnight(7),
                logout_time=_midnight(7) + timedelta(hours=1),
            )

    add_members(1)
    api.get("/api/labs/leaderboard/persona", window)  # the first request also loads the caller's roles
    with CaptureQueriesContext(connection) as one:
        assert len(api.get("/api/labs/leaderboard/persona", window).json()["data"]) == 1
    add_members(5)
    with django_assert_num_queries(len(one)):
        assert len(api.get("/api/labs/leaderboard/persona", window).json()["data"]) == 6


NOW = _midnight(15) + timedelta(hours=12)


def _session(user, bench, login):
    LabSessionLogFactory(
        user=user, remote_user=user.username, bench=bench, login_time=login, logout_time=login + timedelta(hours=1)
    )


@pytest.mark.django_db
def test_all_time_starts_on_the_day_of_the_first_session(api):
    user, bench = UserFactory(username="all-time"), BenchFactory()
    with freeze_time(NOW):
        # 1 March 03:00 in the lab is still 28 February in UTC.
        first = datetime(2026, 3, 1, 3, tzinfo=ZoneInfo(settings.TIME_ZONE))
        for login in (first, _midnight(14)):
            _session(user, bench, login)

        assert get_all_time_window() == (first.replace(hour=0), NOW)
        for path in (f"/api/labs/leaderboard/users/{user.pk}/profile", f"/api/labs/benches/{bench.pk}/profile"):
            assert api.get(path, {"all_time": "true"}).json()["data"]["total_sessions"] == 2
            # Without the parameter, and with false, the window stays the last 30 days.
            assert api.get(path).json()["data"]["total_sessions"] == 1
            assert api.get(path, {"all_time": "false"}).json()["data"]["total_sessions"] == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("path", "figure"),
    [
        ("leaderboard/persona", lambda rows: rows[0]["total_sessions"]),
        ("leaderboard/lab", lambda rows: rows[0]["total_sessions"]),
        ("leaderboard/export", lambda rows: rows[0]["total_sessions"]),
        ("leaderboard/users/{user}/weekly-usage", lambda slots: sum(slot["usage"] for slot in slots) / 60),
        ("benches/{bench}/weekly-usage", lambda slots: sum(slot["usage"] for slot in slots) / 60),
    ],
)
def test_all_time_reaches_rankings_export_and_weekly_usage(api, path, figure):
    user, bench = UserFactory(username="all-time-lists"), BenchFactory()
    url = f"/api/labs/{path.format(user=user.pk, bench=bench.pk)}"
    with freeze_time(NOW):
        for login in (_midnight(14) - timedelta(days=60), _midnight(14)):
            _session(user, bench, login)

        assert figure(api.get(url).json()["data"]) == 1
        assert figure(api.get(url, {"all_time": "true"}).json()["data"]) == 2


@pytest.mark.django_db
def test_all_time_false_still_takes_dates(api):
    query = {"all_time": "false", "date_gte": "2026-04-06", "date_lt": "2026-04-11"}
    assert api.get("/api/labs/leaderboard/lab", query).status_code == 200


@pytest.mark.django_db
def test_all_time_reaches_back_at_most_1830_days(api):
    user, bench = UserFactory(username="long-history"), BenchFactory()
    with freeze_time(NOW):
        limit = NOW - timedelta(days=1830)
        _session(user, bench, limit - timedelta(hours=2))
        _session(user, bench, limit + timedelta(hours=1))

        assert get_all_time_window() == (limit, NOW)


@pytest.mark.django_db
def test_all_time_without_sessions_is_the_last_30_days(db):
    with freeze_time(NOW):
        assert get_all_time_window() == (NOW - timedelta(days=30), NOW)


@pytest.mark.django_db
def test_all_time_assessment_has_no_previous_figures(api):
    user, bench = UserFactory(username="all-time-assessed"), BenchFactory()
    with freeze_time(NOW):
        _session(user, bench, _midnight(7))
        # A missed booking before the first session is a figure of the period before.
        BenchBookingFactory(
            bench=bench,
            requester=user,
            starts_at=_midnight(3),
            ends_at=_midnight(3) + timedelta(hours=2),
            status=BookingStatus.EXPIRED,
        )
        same_days = {"date_gte": "2026-04-07", "date_lt": "2026-04-16"}
        for path in (f"/api/labs/leaderboard/users/{user.pk}/assessment", f"/api/labs/benches/{bench.pk}/assessment"):
            data = api.get(path, {"all_time": "true"}).json()["data"]

            assert datetime.fromisoformat(data["period"]["starts_at"]) == _midnight(7)
            assert data["previous_score"] is None
            assert {kpi["previous_value"] for kpi in data["kpis"]} == {None}
            # The same days as a date window are compared with the days before.
            dated = api.get(path, same_days).json()["data"]
            assert {kpi["previous_value"] for kpi in dated["kpis"]} != {None}


@pytest.mark.django_db
@pytest.mark.parametrize("subject", ["user", "bench"])
def test_assessment_without_room_for_an_earlier_period_is_400(api, subject):
    path = {
        "user": f"/api/labs/leaderboard/users/{UserFactory().pk}/assessment",
        "bench": f"/api/labs/benches/{BenchFactory().pk}/assessment",
    }[subject]

    response = api.get(path, {"date_gte": "0003-01-03", "date_lt": "0008-01-03"})

    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["code"], error["details"][0]["field"]) == ("invalid_query", "date_gte")


@pytest.mark.django_db
def test_member_gets_no_all_time_assessment_of_someone_else():
    client = APIClient()
    client.force_authenticate(user=grant_labs_role(UserFactory(), "member"))
    path = f"/api/labs/leaderboard/users/{UserFactory().pk}/assessment"

    assert client.get(path, {"all_time": "true"}).status_code == 403
