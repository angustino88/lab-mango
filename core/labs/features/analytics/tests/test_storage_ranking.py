"""Storage utilization is ranked fullest first, for one day in the lab; a top-N cut keeps the fullest accounts."""

from datetime import datetime, timezone

import pytest
from rest_framework.test import APIClient

from core.labs.features.analytics.queries.storage import list_storage_quota_measurements
from tests.factories import StorageQuotaMeasurementFactory, UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db

DAY = datetime(2026, 11, 10, tzinfo=timezone.utc)


def _measure(account: str, used: float, at: datetime = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)):
    return StorageQuotaMeasurementFactory(
        account_identifier=account,
        used_gibibytes=used,
        quota_gibibytes=100,
        measured_at=at,
    )


def test_top_n_keeps_the_fullest_accounts_in_descending_order():
    for account, used in (("a", 20), ("b", 95), ("c", 82), ("d", 55), ("e", 40)):
        _measure(account, used)

    rows = list_storage_quota_measurements(log_date=DAY, top_n=3)

    assert [row["account_identifier"] for row in rows] == ["b", "c", "d"]


@pytest.mark.parametrize(
    ("log_date", "expected"),
    [
        ("2026-11-11", "early"),  # a plain date is a day in the lab
        ("2026-11-11T00:30:00", "early"),  # so is a time without an offset
        ("2026-11-11T08:00:00+07:00", "early"),
        ("2026-11-10T20:00:00Z", "early"),  # 11 November, 03:00 in the lab
        ("2026-11-10T20:00:00-05:00", "early"),  # 11 November, 08:00 in the lab
        ("2026-11-10T10:00:00Z", "day"),
    ],
)
def test_the_day_is_the_labs_whatever_offset_the_client_sends(log_date, expected):
    _measure("day", 50)  # 10 November, 16:00 in the lab (TIME_ZONE, UTC+7)
    _measure("early", 50, at=datetime(2026, 11, 10, 18, 0, tzinfo=timezone.utc))  # 11 November, 01:00 in the lab
    client = APIClient()
    client.force_authenticate(user=grant_labs_role(UserFactory(), "coord"))

    response = client.get("/api/labs/analytics/storage-quota", {"log_date": log_date})

    assert response.status_code == 200, response.content
    assert [row["account_identifier"] for row in response.json()["data"]] == [expected]


@pytest.mark.parametrize("log_date", ["9999-12-31T23:00:00Z", "0001-01-01T00:00:00+14:00"])
def test_a_time_with_no_lab_day_is_refused(log_date):
    client = APIClient()
    client.force_authenticate(user=grant_labs_role(UserFactory(), "coord"))

    response = client.get("/api/labs/analytics/storage-quota", {"log_date": log_date})

    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "invalid_query"
