"""REL-10: a room or station write whose relation id points to nothing gets 422 does_not_exist on that field.

These tests commit (``transaction=True``): PostgreSQL checks the deferred foreign keys only at commit, which
is where a missing department, owner, city or type used to fail as an unmapped IntegrityError (500).
"""

from __future__ import annotations

from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.models import Room, RoomSlot, Station
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db(transaction=True)

MISSING = 987_654_321


def _client() -> APIClient:
    user: Any = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _assert_does_not_exist(response, field: str) -> None:
    assert response.status_code == 422, response.content
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert {"field": field, "code": "does_not_exist"} in [
        {"field": item["field"], "code": item["code"]} for item in error["details"]
    ]


@pytest.mark.parametrize("field", ["department_id", "group_id", "owner_id", "country_id", "city_id", "building_id"])
def test_room_create_with_a_missing_relation_is_422(field):
    response = _client().post("/api/labs/rooms", {"sku": "REF-R-1", "name": "Room", field: MISSING}, format="json")

    _assert_does_not_exist(response, field)
    assert not Room.all_objects.filter(sku="REF-R-1").exists()


def test_room_update_with_a_missing_relation_is_422_and_keeps_the_room():
    room = Room.objects.create(sku="REF-R-2", name="Room")

    response = _client().patch(f"/api/labs/rooms/{room.pk}", {"building_id": MISSING}, format="json")

    _assert_does_not_exist(response, "building_id")
    room.refresh_from_db()
    assert room.building_id is None


def test_room_create_reports_every_missing_relation():
    response = _client().post(
        "/api/labs/rooms",
        {"sku": "REF-R-3", "name": "Room", "department_id": MISSING, "owner_id": MISSING},
        format="json",
    )

    assert response.status_code == 422
    fields = {item["field"] for item in response.json()["error"]["details"]}
    assert {"department_id", "owner_id"} <= fields


@pytest.mark.parametrize("field", ["department_id", "group_id", "owner_id", "type_id", "room_id"])
def test_station_create_with_a_missing_relation_is_422(field):
    response = _client().post(
        "/api/labs/stations", {"sku": "REF-S-1", "name": "Station", field: MISSING}, format="json"
    )

    _assert_does_not_exist(response, field)
    assert not Station.all_objects.filter(sku="REF-S-1").exists()


def test_station_create_with_a_missing_slot_is_422():
    room = Room.objects.create(sku="REF-R-4", name="Room", layout_rows=1, layout_columns=1)

    response = _client().post(
        "/api/labs/stations",
        {"sku": "REF-S-2", "name": "Station", "room_id": room.pk, "slot_id": MISSING},
        format="json",
    )

    _assert_does_not_exist(response, "slot_id")


def test_station_moved_to_a_deleted_room_is_422():
    station = Station.objects.create(sku="REF-S-3", name="Station")
    room = Room.objects.create(sku="REF-R-5", name="Gone")
    room.soft_delete(actor=None)

    response = _client().post(f"/api/labs/stations/{station.pk}/actions/place", {"room_id": room.pk}, format="json")

    _assert_does_not_exist(response, "room_id")


def test_station_update_with_a_missing_type_is_422_and_keeps_the_station():
    station = Station.objects.create(sku="REF-S-4", name="Station")

    response = _client().patch(f"/api/labs/stations/{station.pk}", {"type_id": MISSING}, format="json")

    _assert_does_not_exist(response, "type_id")
    station.refresh_from_db()
    assert station.type_id is None


def test_existing_relations_still_save():
    room = Room.objects.create(sku="REF-R-6", name="Room", layout_rows=1, layout_columns=1)
    slot = RoomSlot.objects.create(room=room, row_index=0, col_index=0, slot_code="A01")

    response = _client().post(
        "/api/labs/stations",
        {"sku": "REF-S-5", "name": "Station", "room_id": room.pk, "slot_id": slot.pk},
        format="json",
    )

    assert response.status_code == 201, response.json()
    assert response.json()["data"]["room"]["id"] == room.pk
