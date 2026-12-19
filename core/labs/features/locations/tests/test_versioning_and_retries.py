"""CON-1 optional If-Match, WRT-8 optional Idempotency-Key and PAG-2 cursor paging of room observations."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import CreateRequestReceipt, Room, Station, StationSlot, StationType
from core.labs.models.resource.location.room_observation import RoomObservation
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


def _client() -> APIClient:
    user: Any = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _error_code(response) -> str:
    return response.json()["error"]["code"]


def test_room_read_has_an_etag_and_a_matching_if_match_updates():
    room = Room.objects.create(sku="VER-R-1", name="Room")
    client = _client()

    read = client.get(f"/api/labs/rooms/{room.pk}")
    updated = client.patch(
        f"/api/labs/rooms/{room.pk}", {"name": "Renamed"}, format="json", HTTP_IF_MATCH=read["ETag"]
    )

    assert read.status_code == 200 and read["ETag"]
    assert updated.status_code == 200, updated.content
    assert updated["ETag"] and updated["ETag"] != read["ETag"]
    assert client.get(f"/api/labs/rooms/{room.pk}")["ETag"] == updated["ETag"]


def test_a_stale_if_match_is_412_and_changes_nothing():
    room = Room.objects.create(sku="VER-R-2", name="Room")
    client = _client()
    stale = client.get(f"/api/labs/rooms/{room.pk}")["ETag"]
    client.patch(f"/api/labs/rooms/{room.pk}", {"name": "First"}, format="json")

    response = client.patch(f"/api/labs/rooms/{room.pk}", {"name": "Second"}, format="json", HTTP_IF_MATCH=stale)

    assert response.status_code == 412, response.content
    assert _error_code(response) == "precondition_failed"
    room.refresh_from_db()
    assert room.name == "First"


def test_a_write_without_if_match_still_works():
    station = Station.objects.create(sku="VER-S-1", name="Station")

    response = _client().patch(f"/api/labs/stations/{station.pk}", {"name": "Renamed"}, format="json")

    assert response.status_code == 200, response.content


def test_stale_if_match_on_station_slot_and_type_is_412():
    station = Station.objects.create(sku="VER-S-2", name="Station")
    slot = StationSlot.objects.create(station=station, position_index=1, slot_code="A1")
    station_type = StationType.objects.create(name="Versioned type")
    client = _client()

    slot_response = client.patch(
        f"/api/labs/stations/{station.pk}/slots/{slot.pk}", {"label": "x"}, format="json", HTTP_IF_MATCH='"stale"'
    )
    type_response = client.delete(f"/api/labs/station-types/{station_type.pk}", HTTP_IF_MATCH='"stale"')

    assert slot_response.status_code == 412, slot_response.content
    assert type_response.status_code == 412, type_response.content
    assert StationType.objects.filter(pk=station_type.pk).exists()


def test_a_retried_create_with_the_same_key_returns_the_first_answer():
    client = _client()
    key = str(uuid4())
    body = {"sku": "IDEM-R-1", "name": "Room"}

    first = client.post("/api/labs/rooms", body, format="json", HTTP_IDEMPOTENCY_KEY=key)
    again = client.post("/api/labs/rooms", body, format="json", HTTP_IDEMPOTENCY_KEY=key)

    assert first.status_code == 201, first.content
    assert again.status_code == 201, again.content
    assert again["Idempotency-Replayed"] == "true"
    assert again.json() == first.json()
    assert Room.objects.filter(sku="IDEM-R-1").count() == 1


def test_the_same_key_with_another_body_is_422():
    client = _client()
    key = str(uuid4())
    client.post("/api/labs/station-types", {"name": "Idem type"}, format="json", HTTP_IDEMPOTENCY_KEY=key)

    response = client.post("/api/labs/station-types", {"name": "Other type"}, format="json", HTTP_IDEMPOTENCY_KEY=key)

    assert response.status_code == 422, response.content
    assert _error_code(response) == "idempotency_key_reuse"
    assert not StationType.objects.filter(name="Other type").exists()


def test_a_key_that_is_not_a_uuid_is_400():
    response = _client().post(
        "/api/labs/rooms", {"sku": "IDEM-R-2", "name": "Room"}, format="json", HTTP_IDEMPOTENCY_KEY="retry-1"
    )

    assert response.status_code == 400, response.content
    assert _error_code(response) == "invalid_idempotency_key"


def test_a_create_without_a_key_stores_no_receipt():
    response = _client().post("/api/labs/rooms", {"sku": "IDEM-R-3", "name": "Room"}, format="json")

    assert response.status_code == 201, response.content
    assert not CreateRequestReceipt.objects.exists()


def test_room_observations_page_by_cursor():
    room = Room.objects.create(sku="OBS-R", name="Room")
    other = Room.objects.create(sku="OBS-O", name="Other")
    now = timezone.now()
    newest_first = [
        RoomObservation.objects.create(
            room=room, observed_at=now - timedelta(minutes=minutes), source="sensor", power_usage_w=100
        )
        for minutes in range(3)
    ]
    client = _client()

    first = client.get(f"/api/labs/rooms/{room.pk}/observations", {"page_size": 2})
    cursor = first.json()["meta"]["pagination"]["next_cursor"]
    second = client.get(f"/api/labs/rooms/{room.pk}/observations", {"cursor": cursor})
    elsewhere = client.get(f"/api/labs/rooms/{other.pk}/observations", {"cursor": cursor})
    by_page = client.get(f"/api/labs/rooms/{room.pk}/observations", {"page": 2})

    assert first.status_code == 200, first.content
    assert [row["id"] for row in first.json()["data"]] == [row.pk for row in newest_first[:2]]
    assert first.json()["data"][0]["room_id"] == room.pk
    assert [row["id"] for row in second.json()["data"]] == [newest_first[2].pk]
    assert second.json()["meta"]["pagination"]["next_cursor"] is None
    assert elsewhere.status_code == 400 and _error_code(elsewhere) == "invalid_query"
    assert by_page.status_code == 400
