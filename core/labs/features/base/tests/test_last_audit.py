"""``last_audit`` on list and detail responses of every auditable resource."""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import Bench, Room, Station
from core.users.tests.factories import UserFactory
from tests.factories import create_computing_equipment, grant_labs_role


@pytest.fixture()
def operator(db):
    client = APIClient()
    user = grant_labs_role(UserFactory(username="last-audit-operator"), "coord")
    client.force_authenticate(user=user)
    client.user = user
    return client


@pytest.fixture()
def resources(db):
    room = Room.objects.create(sku="LA-RM-1", name="Audit Room")
    station = Station.objects.create(sku="LA-ST-1", name="Audit Station", room=room)
    bench = Bench.objects.create(sku="LA-BN-1", name="Audit Bench", setup_location=station)
    equipment = create_computing_equipment(sku="LA-EQ-1", name="Audit PC")
    return {"room": room, "station": station, "bench": bench, "equipment": equipment}


def _row(response, sku):
    assert response.status_code == 200, response.content
    return next(item for item in response.json()["data"] if item["sku"] == sku)


@pytest.mark.django_db
class TestLastAudit:
    @pytest.mark.parametrize(
        ("key", "url", "sku"),
        [
            ("equipment", "/api/labs/equipment", "LA-EQ-1"),
            ("bench", "/api/labs/benches", "LA-BN-1"),
            ("room", "/api/labs/rooms", "LA-RM-1"),
            ("station", "/api/labs/stations", "LA-ST-1"),
        ],
    )
    def test_list_shows_the_newest_audit(self, operator, resources, key, url, sku):
        resource = resources[key]
        now = timezone.now()
        resource.record_audit(auditor=operator.user, result="FAIL", audited_at=now - timedelta(days=3))
        resource.record_audit(auditor=operator.user, result="PASS", audited_at=now - timedelta(days=1))

        last_audit = _row(operator.get(url), sku)["last_audit"]

        assert last_audit["result"] == {"value": "PASS", "label": "Pass"}
        # The API renders local time (TIME_ZONE), so from 17:00 UTC the date is a day ahead of UTC.
        assert last_audit["audited_at"].startswith(timezone.localdate(now - timedelta(days=1)).isoformat())

    def test_never_audited_is_null(self, operator, resources):
        assert _row(operator.get("/api/labs/rooms"), "LA-RM-1")["last_audit"] is None

    def test_detail_shows_the_newest_audit(self, operator, resources):
        room = resources["room"]
        room.record_audit(auditor=operator.user, result="MISSING")

        body = operator.get(f"/api/labs/rooms/{room.pk}").json()

        assert body["data"]["last_audit"]["result"]["value"] == "MISSING"
