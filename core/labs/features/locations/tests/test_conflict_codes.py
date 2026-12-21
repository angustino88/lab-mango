"""ACT-3: a lifecycle move the transition table forbids is 409 ``invalid_state_transition`` on rooms, stations and
benches; an unknown status stays 422."""

from __future__ import annotations

from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.models import Bench, Room, RoomStatusRecord, Station, StationStatusRecord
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


MODELS = {"rooms": Room, "stations": Station, "benches": Bench}
HISTORY = {"rooms": RoomStatusRecord, "stations": StationStatusRecord}


@pytest.mark.parametrize("path", ["rooms", "stations", "benches"])
@pytest.mark.parametrize(("current", "target"), [("retired", "in_service"), ("in_service", "planned")])
def test_a_forbidden_lifecycle_move_is_a_state_conflict(path, current, target):
    resource = MODELS[path].objects.create(sku=f"ACT-{path}-{current}", name="Resource", lifecycle_status=current)
    history = HISTORY.get(path)
    records_before = history.objects.count() if history else None

    response = _client().post(
        f"/api/labs/{path}/{resource.pk}/actions/change-lifecycle", {"lifecycle_status": target}, format="json"
    )

    _assert_conflict(response, "invalid_state_transition", "lifecycle_status")
    resource.refresh_from_db()
    assert resource.lifecycle_status == current
    if history:
        assert history.objects.count() == records_before  # a refused move writes no status record


def test_an_unknown_lifecycle_status_is_still_422():
    room = Room.objects.create(sku="ACT-UNKNOWN", name="Room")

    response = _client().post(
        f"/api/labs/rooms/{room.pk}/actions/change-lifecycle", {"lifecycle_status": "broken"}, format="json"
    )

    assert response.status_code == 422, response.content
