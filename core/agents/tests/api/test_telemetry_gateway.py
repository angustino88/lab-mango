"""Signed gateway config download and discovery reports (environment-telemetry.md §7.1)."""

import json
import uuid

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.agents.tests.signing import signed_headers
from core.labs.features.telemetry.tests.test_configuration_api import (
    PROBE_MAP,
    _approved_profile,
    _client,
    _source,
)
from core.labs.models import Room, Station
from core.labs.models.telemetry import TelemetryChannel, TelemetryDevice

pytestmark = pytest.mark.django_db
CONFIG = "/agent/telemetry/config"
DISCOVERIES = "/agent/telemetry/discoveries"
SAMPLES = "/agent/telemetry/samples/bulk"
BASE = "/api/labs/telemetry"


def _get(identity, key, path=CONFIG, **extra):
    headers = signed_headers(key, identity.agent_uid, b"", method="GET", path=path)
    return APIClient().get(path, **headers, **extra)


def _post(identity, key, path, payload):
    body = json.dumps(payload).encode()
    headers = signed_headers(key, identity.agent_uid, body, method="POST", path=path)
    return APIClient().post(path, data=body, content_type="application/json", **headers)


@pytest.fixture
def room_gateway(enrolled):
    """Room 3 gateway on the enrolled agent's computer; W630-A on Station A, W630-R on the room wall."""
    identity, key, _ = enrolled
    coord, admin = _client("gw-coord", "coord"), _client("gw-admin", "admin")
    room = Room.objects.create(sku="GW-R3", name="Room 3")
    station = Station.objects.create(sku="GW-SA", name="Station A", room=room)
    gateway = coord.post(
        f"{BASE}/gateways", {"equipment_id": identity.equipment_id, "kind": "room_host"}, format="json"
    )
    assert gateway.status_code == 201, gateway.data
    meter = _approved_profile(coord, admin)
    probe = _approved_profile(coord, admin, key="es35_sw", read_map=PROBE_MAP)
    return {
        "identity": identity,
        "key": key,
        "coord": coord,
        "room": room,
        "station": station,
        "gateway_id": gateway.body["id"],
        "meter": meter,
        "probe": probe,
    }


def _bind_scope(setup):
    response = setup["coord"].post(
        f"{BASE}/gateways/{setup['gateway_id']}/actions/bind-scope",
        {"target_type": "room", "target_id": setup["room"].pk},
        format="json",
    )
    assert response.status_code == 200, response.data


def _channels(setup, source_id, profile, unit_id, target_type, target_id):
    response = setup["coord"].post(
        f"{BASE}/sources/{source_id}/channels",
        {"unit_id": unit_id, "profile_id": profile["id"], "target_type": target_type, "target_id": target_id},
        format="json",
    )
    assert response.status_code == 201, response.data
    return response.body["channels"]


def test_gateway_without_registration_or_scope_gets_no_config(enrolled, room_gateway):
    identity, key = room_gateway["identity"], room_gateway["key"]
    assert _get(identity, key).status_code == 409  # registered, no scope yet
    TelemetryDevice.objects.filter(pk=room_gateway["gateway_id"]).update(state="retired")
    assert _get(identity, key).status_code == 403
    assert APIClient().get(CONFIG).status_code == 401


def test_config_lists_sources_and_channels_inside_the_scope(room_gateway):
    setup = room_gateway
    _bind_scope(setup)
    station, room = setup["station"], setup["room"]
    station_source = _source(setup["coord"], installed_at={"type": "station", "id": station.pk}).body
    wall_source = _source(
        setup["coord"], uid="A4:CF:12:9B:00:35", host="192.168.50.22", installed_at={"type": "room", "id": room.pk}
    ).body
    power = _channels(setup, station_source["id"], setup["meter"], 1, "station", station.pk)[0]
    probe = _channels(setup, wall_source["id"], setup["probe"], 1, "room", room.pk)
    # A source in another room and a disabled channel are not this gateway's business.
    other_room = Room.objects.create(sku="GW-R4", name="Room 4")
    _source(
        setup["coord"],
        uid="A4:CF:12:9B:00:99",
        host="192.168.60.2",
        installed_at={"type": "room", "id": other_room.pk},
    )
    TelemetryChannel.objects.filter(pk=probe[1]["id"]).update(is_enabled=False)

    response = _get(setup["identity"], setup["key"])
    assert response.status_code == 200, response.json()
    assert response["Cache-Control"] == "private, no-cache"
    data = response.json()["data"]
    assert data["scope"] == {"id": room.pk, "name": "Room 3", "type": "room"}
    assert data["config_version"] == TelemetryDevice.objects.get(pk=setup["gateway_id"]).config_version
    assert (data["poll_interval_s"], data["push_interval_s"]) == (10, 10)
    sources = {source["device_uid"]: source for source in data["sources"]}
    assert set(sources) == {"A4:CF:12:9B:00:21", "A4:CF:12:9B:00:35"}
    station_entry = sources["A4:CF:12:9B:00:21"]
    assert station_entry["kind"] == "modbus_tcp"
    assert station_entry["settings"] == {
        "network_host": "192.168.50.21",
        "port": 502,
        "framing": "mbap",
        "request_timeout_ms": 800,
        "serialize_requests": True,
        "serial_interface": "rs485",
        "baud_rate": 9600,
        "parity": "N",
        "data_bits": 8,
        "stop_bits": 1,
    }
    assert station_entry["channels"] == [
        {"channel_id": power["id"], "metric": "power_w", "address": {"unit_id": 1}, "profile": "chint_ddsu666@1"}
    ]
    assert [c["channel_id"] for c in sources["A4:CF:12:9B:00:35"]["channels"]] == [probe[0]["id"]]
    assert data["profiles"]["es35_sw@1"] == {"protocol": "modbus", "read_map": PROBE_MAP}
    assert set(data["profiles"]) == {"chint_ddsu666@1", "es35_sw@1"}
    # P2: the gateway never learns what a channel measures.
    assert "target" not in json.dumps(data) and "station" not in json.dumps(data["sources"])


def test_config_etag_revalidates_until_something_changes(room_gateway):
    setup = room_gateway
    _bind_scope(setup)
    source = _source(setup["coord"], installed_at={"type": "station", "id": setup["station"].pk}).body
    first = _get(setup["identity"], setup["key"])
    etag = first["ETag"]
    assert etag.startswith('"') and len(etag) == 66
    unchanged = _get(setup["identity"], setup["key"], HTTP_IF_NONE_MATCH=etag)
    assert unchanged.status_code == 304 and unchanged["ETag"] == etag
    _channels(setup, source["id"], setup["meter"], 1, "station", setup["station"].pk)
    changed = _get(setup["identity"], setup["key"], HTTP_IF_NONE_MATCH=etag)
    assert changed.status_code == 200 and changed["ETag"] != etag
    with_query = signed_headers(setup["key"], setup["identity"].agent_uid, b"", method="GET", path=CONFIG)
    assert APIClient().get(CONFIG + "?x=1", **with_query).status_code in (400, 401)


def test_discovery_records_unknown_devices_and_never_reassigns_known_ones(room_gateway):
    setup = room_gateway
    claimed = _source(setup["coord"], installed_at={"type": "station", "id": setup["station"].pk}).body
    report = {
        "devices": [
            {"kind": "modbus_tcp", "device_uid": "a4-cf-12-9b-00-77", "address": "192.168.50.77:502", "model": "W630"},
            {"kind": "modbus_tcp", "device_uid": claimed["device_uid"], "address": "192.168.50.99:502"},
        ]
    }
    response = _post(setup["identity"], setup["key"], DISCOVERIES, report)
    assert response.status_code == 200, response.json()
    assert response["Cache-Control"] == "no-store"
    assert response.json()["data"]["devices"] == [
        {"device_uid": "A4:CF:12:9B:00:77", "state": "discovered", "is_new": True},
        {"device_uid": claimed["device_uid"], "state": "claimed", "is_new": False},
    ]
    gateway = TelemetryDevice.objects.get(pk=setup["gateway_id"])
    found = TelemetryDevice.objects.get(device_uid="A4:CF:12:9B:00:77")
    assert (found.role, found.state, found.kind, found.model) == ("source", "discovered", "modbus_tcp", "W630")
    assert found.reported_by == gateway and found.last_seen_address == "192.168.50.77:502"
    assert found.equipment_id is None and found.installed_at_id is None
    known = TelemetryDevice.objects.get(pk=claimed["id"])
    assert known.state == "claimed" and known.installed_at_id is not None
    assert known.last_seen_address == "192.168.50.99:502" and known.reported_by == gateway

    first_seen = found.first_seen_at
    again = _post(setup["identity"], setup["key"], DISCOVERIES, report)
    assert [item["is_new"] for item in again.json()["data"]["devices"]] == [False, False]
    found.refresh_from_db()
    assert found.first_seen_at == first_seen
    assert found.last_seen_at is not None and first_seen is not None and found.last_seen_at >= first_seen
    assert TelemetryDevice.objects.filter(device_uid="A4:CF:12:9B:00:77").count() == 1


def test_discovery_validation_and_registration(enrolled, room_gateway):
    setup = room_gateway
    bad_kind = _post(setup["identity"], setup["key"], DISCOVERIES, {"devices": [{"kind": "snmp", "device_uid": "x"}]})
    assert bad_kind.status_code == 422, bad_kind.json()
    unknown_field = _post(
        setup["identity"], setup["key"], DISCOVERIES, {"devices": [{"kind": "modbus_tcp", "device_uid": "x", "y": 1}]}
    )
    assert unknown_field.status_code in (400, 422)
    TelemetryDevice.objects.filter(pk=setup["gateway_id"]).update(state="retired")
    refused = _post(
        setup["identity"], setup["key"], DISCOVERIES, {"devices": [{"kind": "modbus_tcp", "device_uid": "x"}]}
    )
    assert refused.status_code == 403


def test_ingest_records_the_config_version_the_gateway_polled_with(room_gateway):
    setup = room_gateway
    _bind_scope(setup)
    source = _source(setup["coord"], installed_at={"type": "station", "id": setup["station"].pk}).body
    channel = _channels(setup, source["id"], setup["meter"], 1, "station", setup["station"].pk)[0]
    version = TelemetryDevice.objects.get(pk=setup["gateway_id"]).config_version

    def push(config_version):
        data = {
            "device_uid": source["device_uid"],
            "sample_id": str(uuid.uuid4()),
            "observed_at": timezone.now().isoformat(),
            "config_version": config_version,
            "readings": [{"channel_id": channel["id"], "value": "10"}],
        }
        response = _post(setup["identity"], setup["key"], SAMPLES, {"mode": "partial", "operations": [{"data": data}]})
        assert response.status_code == 200, response.json()
        return TelemetryDevice.objects.get(pk=setup["gateway_id"]).config_version_applied

    assert push(version - 1) == version - 1
    assert push(version + 50) == version  # never above what was issued
    assert push(1) == version  # never goes back
