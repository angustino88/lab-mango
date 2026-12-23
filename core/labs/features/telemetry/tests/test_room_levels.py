"""`room_levels`: the worst stored level of a room and everything placed in it."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core.labs.features.telemetry.public import room_levels
from core.labs.models import Room, Station
from tests.factories import store_telemetry_level as _level

pytestmark = pytest.mark.django_db


def test_the_worst_thing_in_the_room_wins_over_the_room_average(django_assert_max_num_queries):
    hot, calm, silent, moved = [Room.objects.create(sku=f"RL-{n}", name=f"Room {n}") for n in range(4)]
    _level("ok", room=hot)
    _level("critical", station=Station.objects.create(sku="RL-S1", name="Hot rack", room=hot))
    _level("ok", room=calm)
    _level("unknown", station=Station.objects.create(sku="RL-S2", name="Quiet rack", room=calm))
    _level("unknown", room=silent)
    _level(
        "critical", station=Station.objects.create(sku="RL-S3", name="Removed", room=moved, deleted_at=timezone.now())
    )

    with django_assert_max_num_queries(7):
        levels = room_levels(room_ids=[hot.pk, calm.pk, silent.pk, moved.pk])

    assert levels == {hot.pk: "critical", calm.pk: "ok"}
    assert room_levels(room_ids=[calm.pk]) == {calm.pk: "ok"}
    assert room_levels(room_ids=[]) == {}


def test_a_level_left_behind_by_a_stopped_sweep_is_not_reported():
    room = Room.objects.create(sku="RL-OLD", name="Old news")
    _level("ok", room=room, heard_at=timezone.now() - timedelta(days=30))
    assert room_levels(room_ids=[room.pk]) == {}
    _level("warning", station=Station.objects.create(sku="RL-S9", name="Alive", room=room))
    assert room_levels(room_ids=[room.pk]) == {room.pk: "warning"}
