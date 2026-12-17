"""Slot reservations: who holds a free slot and until when, in the slot list and the room mapping."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import Room, RoomSlot, Station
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
def slots():
    room = Room.objects.create(sku="RSV-R-1", name="Reservation room", layout_rows=1, layout_columns=2)
    free = RoomSlot.objects.create(room=room, row_index=0, col_index=0, slot_code="A01")
    taken = RoomSlot.objects.create(room=room, row_index=0, col_index=1, slot_code="A02")
    Station.objects.create(sku="RSV-S-1", name="Rack A02", room=room, slot=taken)
    return room, free, taken


def test_a_free_slot_is_reserved_listed_mapped_and_released(slots):
    room, free, _ = slots
    client = _client()
    until = timezone.localdate() + timedelta(days=30)
    url = f"/api/labs/rooms/{room.pk}/slots/{free.pk}/actions"
    response = client.post(
        f"{url}/reserve",
        {"reserved_for": "  GPU cluster phase 2 ", "reserved_until_date": until.isoformat()},
        format="json",
    )
    assert response.status_code == 200, response.json()
    assert response.json()["data"]["reserved_for"] == "GPU cluster phase 2"
    assert response.json()["data"]["reserved_until_date"] == until.isoformat()

    listed = client.get(f"/api/labs/rooms/{room.pk}/slots").json()["data"]
    assert [(slot["slot_code"], slot["reserved_for"]) for slot in listed] == [
        ("A01", "GPU cluster phase 2"),
        ("A02", ""),
    ]
    mapped = client.get(f"/api/labs/rooms/{room.pk}/mapping").json()["data"]["room_slots"]
    by_code = {slot["slot_code"]: slot for slot in mapped}
    assert by_code["A01"]["reserved_until_date"] == until.isoformat()
    assert by_code["A02"]["reserved_for"] == "" and by_code["A02"]["reserved_until_date"] is None

    released = client.post(f"{url}/release")
    assert released.status_code == 200
    assert released.json()["data"]["reserved_for"] == "" and released.json()["data"]["reserved_until_date"] is None


def test_reservations_are_refused_for_taken_slots_past_dates_and_readers(slots):
    room, free, taken = slots
    client = _client()
    base = f"/api/labs/rooms/{room.pk}/slots"
    occupied = client.post(f"{base}/{taken.pk}/actions/reserve", {"reserved_for": "Team"}, format="json")
    assert occupied.status_code == 409
    past = (timezone.localdate() - timedelta(days=1)).isoformat()
    expired = client.post(
        f"{base}/{free.pk}/actions/reserve", {"reserved_for": "Team", "reserved_until_date": past}, format="json"
    )
    assert expired.status_code == 422
    blank = client.post(f"{base}/{free.pk}/actions/reserve", {"reserved_for": ""}, format="json")
    assert blank.status_code == 422
    other_room = Room.objects.create(sku="RSV-R-2", name="Other room")
    wrong_room = client.post(
        f"/api/labs/rooms/{other_room.pk}/slots/{free.pk}/actions/reserve", {"reserved_for": "Team"}, format="json"
    )
    assert wrong_room.status_code == 404
    reader = _client(role=None)
    assert reader.post(f"{base}/{free.pk}/actions/reserve", {"reserved_for": "Team"}, format="json").status_code == 403
    free.refresh_from_db()
    assert free.reserved_for == "" and free.reserved_until_date is None
