"""The room's own feed power, which DCIM uses for a measured PUE."""

from decimal import Decimal

import pytest

from core.labs.features.telemetry.public import IngestReading, ingest_samples, room_feed_power
from core.labs.models.telemetry import TelemetryChannel

from .conftest import BASE
from .test_configuration_api import _source
from .test_ingest import _op

pytestmark = pytest.mark.django_db


def _feed_meter(setup):
    """A second meter installed in the room and bound to the room itself: the room's incoming feed."""
    coord, room = setup["coord"], setup["room"]
    source = _source(
        coord, uid="A4:CF:12:9B:00:FE", host="192.168.50.30", installed_at={"type": "room", "id": room.pk}
    ).body
    profile_id = TelemetryChannel.objects.get(pk=setup["power"]).modbus_settings.profile_id  # the meter profile
    channels = coord.post(
        f"{BASE}/sources/{source['id']}/channels",
        {"unit_id": 1, "profile_id": profile_id, "target_type": "room", "target_id": room.pk},
        format="json",
    ).body["channels"]
    power = next(channel["id"] for channel in channels if channel["metric"]["id"] == "power_w")
    return source["device_uid"], power


def _ingest(setup, uid, readings):
    ingest_samples(gateway_equipment_id=setup["gateway_equipment_id"], operations=[_op(uid, readings)])


def test_room_feed_power_counts_only_channels_bound_to_the_room(setup):
    room = setup["room"]
    # A station meter is inside the room but is IT load, not the feed.
    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("1500"))])
    assert room_feed_power(room_ids=[room.pk]) == {}

    uid, channel = _feed_meter(setup)
    _ingest(setup, uid, [IngestReading(channel, Decimal("2100.5"))])
    assert room_feed_power(room_ids=[room.pk]) == {room.pk: 2100.5}
    assert room_feed_power(room_ids=[]) == {}
