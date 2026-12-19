"""ACT-3 and the duplicate codes: a lifecycle move the table forbids is 409 ``invalid_state_transition``,
and a duplicate is 409 ``already_exists`` naming the field."""

from __future__ import annotations

from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.models import Room, Station, StationType
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


def _client() -> APIClient:
    user: Any = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _assert_conflict(response, code: str, field: str) -> None:
    assert response.status_code == 409, response.content
    error = response.json()["error"]
    assert error["code"] == code
    assert {"field": field, "code": code} in [
        {"field": item["field"], "code": item["code"]} for item in error["details"]
    ]


@pytest.mark.parametrize("path", ["rooms", "stations"])
def test_a_retired_resource_cannot_go_back_into_service(path):
    model = Room if path == "rooms" else Station
    resource = model.objects.create(sku=f"ACT-{path}", name="Resource", lifecycle_status="retired")

    response = _client().post(
        f"/api/labs/{path}/{resource.pk}/actions/change-lifecycle", {"lifecycle_status": "in_service"}, format="json"
    )

    _assert_conflict(response, "invalid_state_transition", "lifecycle_status")
    resource.refresh_from_db()
    assert resource.lifecycle_status == "retired"


def test_an_unknown_lifecycle_status_is_still_422():
    room = Room.objects.create(sku="ACT-UNKNOWN", name="Room")

    response = _client().post(
        f"/api/labs/rooms/{room.pk}/actions/change-lifecycle", {"lifecycle_status": "broken"}, format="json"
    )

    assert response.status_code == 422, response.content


def test_a_duplicate_room_sku_is_409_already_exists_on_sku():
    Room.objects.create(sku="DUP-R", name="Room")

    response = _client().post("/api/labs/rooms", {"sku": "DUP-R", "name": "Other"}, format="json")

    _assert_conflict(response, "already_exists", "sku")


def test_a_duplicate_station_sku_is_409_already_exists_on_sku():
    Station.objects.create(sku="DUP-S", name="Station")

    response = _client().post("/api/labs/stations", {"sku": "DUP-S", "name": "Other"}, format="json")

    _assert_conflict(response, "already_exists", "sku")


def test_a_duplicate_station_type_name_is_409_already_exists_on_name():
    StationType.objects.create(name="Bench rack")

    response = _client().post("/api/labs/station-types", {"name": "Bench rack"}, format="json")

    _assert_conflict(response, "already_exists", "name")


def test_a_blocked_room_delete_keeps_its_own_code():
    room = Room.objects.create(sku="KEEP-R", name="Room")
    Station.objects.create(sku="KEEP-S", name="Station", room=room)

    response = _client().delete(f"/api/labs/rooms/{room.pk}")

    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "room_conflict"
