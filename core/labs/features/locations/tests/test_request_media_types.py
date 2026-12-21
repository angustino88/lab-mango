"""Location, downtime and maintenance JSON writes take one strict JSON object (request standard SAF-3, HDR-1, BDY)."""

import json
from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.models import Room, Station
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


@pytest.fixture
def coord() -> APIClient:
    user: Any = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.parametrize(
    "url",
    [
        "/api/labs/rooms",
        "/api/labs/stations",
        "/api/labs/station-types",
        "/api/labs/downtimes",
        "/api/labs/service-records",
    ],
)
def test_form_bodies_are_415(coord, url):
    response = coord.post(url, {"sku": "FORM-1", "name": "Form"}, format="multipart")

    assert response.status_code == 415, response.content
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_urlencoded_patch_is_415_and_changes_nothing(coord):
    room = Room.objects.create(sku="MEDIA-R-1", name="Room")

    response = coord.generic(
        "PATCH", f"/api/labs/rooms/{room.pk}", "name=Renamed", content_type="application/x-www-form-urlencoded"
    )

    assert response.status_code == 415
    room.refresh_from_db()
    assert room.name == "Room"


@pytest.mark.parametrize(
    "body", ['{"name": "A", "name": "B"}', '["name"]', '{"max_load_kg": NaN}'], ids=["duplicate", "array", "nan"]
)
def test_ambiguous_json_is_400(coord, body):
    station = Station.objects.create(sku="MEDIA-S-1", name="Station")

    response = coord.generic("PATCH", f"/api/labs/stations/{station.pk}", body, content_type="application/json")

    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "malformed_request"


def test_a_large_floor_plan_still_fits(coord):
    tiles = [
        {"col": col, "row": row, "kind": "perforated", "open_percent": 25} for row in range(100) for col in range(100)
    ]
    body = {"floor_tiles": {"schema_version": 1, "tile_mm": 600, "tiles": tiles}}
    room = Room.objects.create(sku="MEDIA-R-2", name="Room")

    response = coord.generic("PATCH", f"/api/labs/rooms/{room.pk}", json.dumps(body), content_type="application/json")

    assert len(json.dumps(body)) > 262144
    assert response.status_code == 200, response.content
