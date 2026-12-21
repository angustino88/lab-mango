"""Leaderboard KPI window: ``date_gte`` (included) / ``date_lt`` (excluded), request standard QRY-5."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from rest_framework.test import APIClient

from tests.factories import LabSessionLogFactory, UserFactory, grant_labs_role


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
        ({"date_gte": "2024-01-01", "date_lt": "2026-01-02"}, "date_lt", "invalid_query", "invalid"),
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
