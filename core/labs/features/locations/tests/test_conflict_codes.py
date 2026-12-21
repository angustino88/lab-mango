"""ACT-3: a lifecycle move the transition table forbids is 409 ``invalid_state_transition``."""

from __future__ import annotations

from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.models import Room, Station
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
