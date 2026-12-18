"""Placing slots on a room's floor plan, so the room is drawn to scale with its walls."""

from __future__ import annotations

from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.models import Room, RoomSlot
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


def _client(role: str | None = "coord") -> APIClient:
    user: Any = UserFactory()
    if role:
        grant_labs_role(user, role)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def room():
    room = Room.objects.create(
        sku="PLC-R-1", name="Placement room", layout_rows=1, layout_columns=2, width_m=8, length_m=6
    )
    RoomSlot.objects.create(room=room, row_index=0, col_index=0, slot_code="A01")
    RoomSlot.objects.create(room=room, row_index=0, col_index=1, slot_code="A02")
    return room


def _url(room):
    return f"/api/labs/rooms/{room.pk}/actions/place-slots"


def test_slots_are_placed_and_the_room_mapping_becomes_measured(room):
    a01, a02 = RoomSlot.objects.filter(room=room).order_by("col_index")
    response = _client().post(
        _url(room),
        {
            "slots": [
                {
                    "slot_id": a01.pk,
                    "x_mm": 2000,
                    "y_mm": 1500,
                    "width_mm": 600,
                    "depth_mm": 1200,
                    "orientation_degrees": 90,
                },
                {"slot_id": a02.pk, "x_mm": 3000, "y_mm": 1500},
            ]
        },
        format="json",
    )
    assert response.status_code == 200, response.json()
    listed = {slot["slot_code"]: slot for slot in response.json()["data"]}
    assert (
        listed["A01"]["x_mm"],
        listed["A01"]["y_mm"],
        listed["A01"]["width_mm"],
        listed["A01"]["orientation_degrees"],
    ) == (
        2000,
        1500,
        600,
        90,
    )
    assert (listed["A02"]["x_mm"], listed["A02"]["width_mm"]) == (3000, None)
    a01.refresh_from_db()
    assert a01.depth_mm == 1200


def test_placement_is_refused_outside_the_room_for_other_rooms_slots_and_readers(room):
    a01 = RoomSlot.objects.get(room=room, slot_code="A01")
    client = _client()
    outside = client.post(_url(room), {"slots": [{"slot_id": a01.pk, "x_mm": 9000, "y_mm": 100}]}, format="json")
    assert outside.status_code == 422
    other = Room.objects.create(sku="PLC-R-2", name="Other room")
    stray = client.post(_url(other), {"slots": [{"slot_id": a01.pk, "x_mm": 100, "y_mm": 100}]}, format="json")
    assert stray.status_code == 422
    twice = client.post(
        _url(room),
        {"slots": [{"slot_id": a01.pk, "x_mm": 100, "y_mm": 100}, {"slot_id": a01.pk, "x_mm": 200, "y_mm": 100}]},
        format="json",
    )
    assert twice.status_code == 422
    half = client.post(
        _url(room), {"slots": [{"slot_id": a01.pk, "x_mm": 100, "y_mm": 100, "width_mm": 600}]}, format="json"
    )
    assert half.status_code in (400, 422)
    a01.refresh_from_db()
    assert a01.x_mm is None
    reader = _client(None).post(_url(room), {"slots": [{"slot_id": a01.pk, "x_mm": 100, "y_mm": 100}]}, format="json")
    assert reader.status_code in (401, 403)
