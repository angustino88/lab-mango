"""Shared fixture: a room gateway, a meter on a station and a probe on the room wall, bound and ready to ingest."""

import pytest

from core.labs.models.telemetry import TelemetryDevice

from .test_configuration_api import PROBE_MAP, _approved_profile, _client, _gateway, _source

BASE = "/api/labs/telemetry"


@pytest.fixture
def setup():
    from core.labs.models import Room, Station

    coord = _client("ing-coord", "coord")
    admin = _client("ing-admin", "admin")
    room = Room.objects.create(sku="ING-R1", name="Ingest room")
    station = Station.objects.create(sku="ING-S1", name="Ingest station", room=room)
    meter = _approved_profile(coord, admin)
    probe = _approved_profile(coord, admin, key="es35_sw", read_map=PROBE_MAP)
    gateway = _gateway(coord, room)
    meter_source = _source(coord, installed_at={"type": "station", "id": station.pk}).body
    probe_source = _source(
        coord, uid="A4:CF:12:9B:00:35", host="192.168.50.22", installed_at={"type": "room", "id": room.pk}
    ).body
    power = coord.post(
        f"{BASE}/sources/{meter_source['id']}/channels",
        {"unit_id": 1, "profile_id": meter["id"], "target_type": "station", "target_id": station.pk},
        format="json",
    ).body["channels"][0]
    probe_channels = coord.post(
        f"{BASE}/sources/{probe_source['id']}/channels",
        {"unit_id": 1, "profile_id": probe["id"], "target_type": "room", "target_id": room.pk},
        format="json",
    ).body["channels"]
    by_metric = {channel["metric"]["id"]: channel["id"] for channel in probe_channels}
    gateway_device = TelemetryDevice.objects.get(pk=gateway["id"])
    return {
        "coord": coord,
        "room": room,
        "station": station,
        "gateway_equipment_id": int(gateway_device.device_uid.removeprefix("equipment-")),
        "meter_uid": meter_source["device_uid"],
        "probe_uid": probe_source["device_uid"],
        "power": power["id"],
        "temperature": by_metric["temperature_c"],
        "humidity": by_metric["humidity_percent"],
    }
