"""Meters that measure the same energy are not added twice: the outermost meter wins (`queries.metering`).

Also the room's own feed power, which DCIM uses for a measured PUE.
"""

import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from django.utils import timezone

from core.labs.features.telemetry.application.storage import RawReading, record_readings, roll_up
from core.labs.features.telemetry.public import IngestReading, current_conditions, ingest_samples, room_feed_power
from core.labs.features.telemetry.queries.metering import outermost
from core.labs.models.telemetry import ChannelTargetBinding, TelemetryChannel, TelemetryDevice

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


def test_outermost_meter_supersedes_the_meters_inside_it():
    def meter(name, target_type, room, station=None):
        return SimpleNamespace(name=name, target_type=target_type, room_id=room, station_id=station)

    feed = meter("feed", "room", 1)
    pdu = meter("pdu", "station", 1, 10)
    server = meter("server", "equipment", 1, 10)
    other_server = meter("other", "equipment", 1, 11)
    other_room = meter("lab2", "station", 2, 20)
    names = lambda items: [item.name for item in outermost(items)]  # noqa: E731
    assert names([pdu, server, other_server, other_room]) == ["pdu", "other", "lab2"]
    assert names([server, feed, pdu, other_room]) == ["feed", "lab2"]
    assert names([server, other_server]) == ["server", "other"]
    assert names([]) == []


def test_room_power_is_its_feed_meter_and_stations_keep_their_own(setup):
    room, station = setup["room"], setup["station"]
    uid, channel = _feed_meter(setup)
    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("1500"))])
    _ingest(setup, uid, [IngestReading(channel, Decimal("2100"))])

    conditions = current_conditions(room_ids=[room.pk], station_ids=[station.pk])
    assert conditions["rooms"][room.pk].power_w == 2100.0  # not 3600: the feed already includes the station
    assert conditions["stations"][station.pk].power_w == 1500.0

    scene = setup["coord"].get(f"{BASE}/rooms/{room.pk}/scene").body
    assert scene["room"]["metrics"]["power_w"]["value"] == "2100.0000"
    assert scene["stations"][0]["metrics"]["power_w"]["value"] == "1500.0000"


def test_room_energy_counts_the_feed_meter_once_and_lists_every_meter(setup):
    room, station = setup["room"], setup["station"]
    _uid, feed = _feed_meter(setup)
    TelemetryChannel.objects.filter(pk__in=[feed, setup["power"]]).update(metric_id="energy_wh")
    gateway = TelemetryDevice.objects.get(device_uid=f"equipment-{setup['gateway_equipment_id']}")
    bound = dict(ChannelTargetBinding.objects.filter(valid_to__isnull=True).values_list("channel_id", "target_id"))
    sources = dict(TelemetryChannel.objects.values_list("pk", "source_id"))
    base = timezone.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    now = timezone.now()
    record_readings(
        RawReading(
            observed_at=base + timedelta(minutes=minutes),
            received_at=now,
            channel_id=channel,
            target_id=bound[channel],
            metric_id="energy_wh",
            value=Decimal(value),
            room_id=room.pk,
            station_id=station.pk if channel == setup["power"] else None,
            source_id=sources[channel],
            gateway_id=gateway.pk,
            sample_id=uuid.uuid4(),
        )
        for channel, points in ((setup["power"], [(5, "100"), (55, "400")]), (feed, [(5, "1000"), (55, "1420")]))
        for minutes, value in points
    )
    roll_up(resolution="1h", since=now - timedelta(minutes=5))
    query = urlencode(
        {
            "interval": "hour",
            "observed_at_after": base.isoformat(),
            "observed_at_before": (base + timedelta(hours=2)).isoformat(),
        }
    )

    room_energy = setup["coord"].get(f"{BASE}/targets/room/{room.pk}/energy?{query}").body
    assert room_energy["consumption"] == "420.0000"  # the feed alone, not 420 + 300
    assert room_energy["channel_count"] == 2
    assert {(item["target"]["type"], item["value"]) for item in room_energy["targets"]} == {
        ("room", "420.0000"),
        ("station", "300.0000"),
    }
    station_energy = setup["coord"].get(f"{BASE}/targets/station/{station.pk}/energy?{query}").body
    assert station_energy["consumption"] == "300.0000"
