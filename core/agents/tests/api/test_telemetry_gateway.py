"""Signed gateway configuration pull and device discovery (docs/proposals/environment-telemetry.md §7.1)."""

import json

import pytest
from rest_framework.test import APIClient

from core.agents.tests.signing import signed_headers
from core.labs.features.telemetry.tests.test_configuration_api import _approved_profile, _client, _source
from core.labs.models import Room, Station
from core.labs.models.telemetry import TelemetryDevice

pytestmark = pytest.mark.django_db
BASE = "/api/labs/telemetry"
CONFIG = "/agent/telemetry/config"
DISCOVERIES = "/agent/telemetry/discoveries"


def _get(identity, key, etag=None):
    headers = signed_headers(key, identity.agent_uid, b"", method="GET", path=CONFIG)
    if etag:
        headers["HTTP_IF_NONE_MATCH"] = etag
    return APIClient().get(CONFIG, **headers)


def _discover(identity, key, devices):
    body = json.dumps({"devices": devices}).encode()
    headers = signed_headers(key, identity.agent_uid, body, method="POST", path=DISCOVERIES)
    return APIClient().post(DISCOVERIES, data=body, content_type="application/json", **headers)


@pytest.fixture
def room_gateway(enrolled):
    identity, key, _ = enrolled
    coord, admin = _client("gw-coord", "coord"), _client("gw-admin", "admin")
    room = Room.objects.create(sku="GW-R1", name="Room")
    station = Station.objects.create(sku="GW-S1", name="Station", room=room)
    gateway = coord.post(
        f"{BASE}/gateways", {"equipment_id": identity.equipment_id, "kind": "room_host"}, format="json"
    )
    assert gateway.status_code == 201, gateway.data
    return {
        "identity": identity,
        "key": key,
        "coord": coord,
        "admin": admin,
        "room": room,
        "station": station,
        "gateway": gateway.body,
    }


def test_gateway_pulls_its_configuration_with_conditional_requests(room_gateway):
    ctx = room_gateway
    identity, key, coord = ctx["identity"], ctx["key"], ctx["coord"]
    assert _get(identity, key).status_code == 409  # no scope yet

    coord.post(
        f"{BASE}/gateways/{ctx['gateway']['id']}/actions/bind-scope",
        {"target_type": "room", "target_id": ctx["room"].pk},
        format="json",
    )
    meter = _approved_profile(coord, ctx["admin"])
    source = _source(coord, installed_at={"type": "station", "id": ctx["station"].pk}).body
    channel = coord.post(
        f"{BASE}/sources/{source['id']}/channels",
        {"unit_id": 3, "profile_id": meter["id"], "target_type": "station", "target_id": ctx["station"].pk},
        format="json",
    ).body["channels"][0]

    first = _get(identity, key)
    assert first.status_code == 200, first.json()
    config = first.json()["data"]
    assert config["scope"] == {"id": ctx["room"].pk, "name": "Room", "type": "room"}
    assert (config["poll_interval_s"], config["push_interval_s"]) == (10, 10)
    [entry] = config["sources"]
    assert entry["device_uid"] == source["device_uid"]
    assert entry["settings"]["host"] == source["modbus"]["network_host"]
    assert entry["channels"] == [
        {"channel_id": channel["id"], "metric": "power_w", "address": {"unit_id": 3}, "profile": f"{meter['key']}@1"}
    ]
    assert f"{meter['key']}@1" in config["profiles"]
    etag = first["ETag"]
    assert _get(identity, key, etag).status_code == 304

    # Changing the polling interval is a new configuration.
    updated = coord.patch(f"{BASE}/gateways/{ctx['gateway']['id']}", {"poll_interval_s": 5}, format="json")
    assert updated.status_code == 200, updated.body
    assert updated.body["poll_interval_s"] == 5
    assert updated.body["config_version"] == config["config_version"] + 1
    again = _get(identity, key, etag)
    assert again.status_code == 200 and again.json()["data"]["poll_interval_s"] == 5

    invalid = coord.patch(f"{BASE}/gateways/{ctx['gateway']['id']}", {"push_interval_s": 0}, format="json")
    assert invalid.status_code == 422


def test_discovered_devices_are_recorded_once_and_claimed_ones_never_change(room_gateway):
    ctx = room_gateway
    identity, key, coord = ctx["identity"], ctx["key"], ctx["coord"]
    coord.post(
        f"{BASE}/gateways/{ctx['gateway']['id']}/actions/bind-scope",
        {"target_type": "room", "target_id": ctx["room"].pk},
        format="json",
    )
    claimed = _source(coord, installed_at={"type": "room", "id": ctx["room"].pk}).body
    devices = [
        {"kind": "modbus_tcp", "device_uid": "a4-cf-12-9b-00-99", "address": "192.168.50.99", "model": "USR-W630"},
        {"kind": "modbus_tcp", "device_uid": claimed["device_uid"], "address": "10.0.0.1"},
        {"kind": "snmp", "device_uid": "SN-1"},
    ]
    response = _discover(identity, key, devices)
    assert response.status_code == 200, response.json()
    statuses = [(item["device_uid"], item["status"]) for item in response.json()["data"]["results"]]
    assert statuses == [
        ("A4:CF:12:9B:00:99", "discovered"),
        (claimed["device_uid"], "known"),
        ("SN-1", "rejected"),
    ]
    found = TelemetryDevice.objects.get(device_uid="A4:CF:12:9B:00:99")
    assert (found.state, found.last_seen_address, found.model) == ("discovered", "192.168.50.99", "USR-W630")
    assert TelemetryDevice.objects.get(pk=claimed["id"]).last_seen_address != "10.0.0.1"

    devices[0]["address"] = "192.168.50.100"
    repeat = _discover(identity, key, devices[:1])
    assert repeat.json()["data"]["results"][0]["status"] == "refreshed"
    assert TelemetryDevice.objects.filter(device_uid="A4:CF:12:9B:00:99").count() == 1
    found.refresh_from_db()
    assert found.last_seen_address == "192.168.50.100"


def test_staff_request_a_scan_the_gateway_probes_and_the_result_is_stored(room_gateway):
    ctx = room_gateway
    identity, key, coord = ctx["identity"], ctx["key"], ctx["coord"]
    claimed = _source(coord, installed_at={"type": "station", "id": ctx["station"].pk}).body
    scan = f"{BASE}/sources/{claimed['id']}/actions/request-scan"
    assert coord.post(scan).status_code == 409  # no gateway covers the room yet

    coord.post(
        f"{BASE}/gateways/{ctx['gateway']['id']}/actions/bind-scope",
        {"target_type": "room", "target_id": ctx["room"].pk},
        format="json",
    )
    before = TelemetryDevice.objects.get(pk=ctx["gateway"]["id"]).config_version
    requested = coord.post(scan)
    assert requested.status_code == 200, requested.body
    assert requested.body["scan_requested_at"] is not None
    assert coord.post(scan).status_code == 200  # idempotent: still one pending request
    assert TelemetryDevice.objects.get(pk=ctx["gateway"]["id"]).config_version == before + 1

    config = _get(identity, key).json()["data"]
    assert config["scans"] == [{"device_uid": claimed["device_uid"], "kind": "modbus_tcp", "address": "192.168.50.21"}]

    # Discovery answers with the probe: stored on the claimed source, which is otherwise untouched.
    probe = {"unit_ids": [1, 3]}
    answer = _discover(
        identity, key, [{"kind": "modbus_tcp", "device_uid": claimed["device_uid"], "address": "x", "probe": probe}]
    )
    assert answer.json()["data"]["results"][0]["status"] == "known"
    device = coord.get(f"{BASE}/devices/{claimed['id']}").body
    assert (device["last_probe"], device["scan_requested_at"]) == (probe, None)
    assert device["last_probe_at"] is not None and device["last_seen_address"] == ""
    assert _get(identity, key).json()["data"]["scans"] == []

    # An unsolicited probe for a claimed source is ignored.
    _discover(identity, key, [{"kind": "modbus_tcp", "device_uid": claimed["device_uid"], "probe": {"unit_ids": []}}])
    assert coord.get(f"{BASE}/devices/{claimed['id']}").body["last_probe"] == probe

    # A discovered device can be scanned through the gateway that reported it.
    _discover(identity, key, [{"kind": "modbus_tcp", "device_uid": "a4-cf-12-9b-00-77", "address": "192.168.50.77"}])
    found = TelemetryDevice.objects.get(device_uid="A4:CF:12:9B:00:77")
    assert coord.post(f"{BASE}/sources/{found.pk}/actions/request-scan").status_code == 200
    assert {"device_uid": found.device_uid, "kind": "modbus_tcp", "address": "192.168.50.77"} in _get(
        identity, key
    ).json()["data"]["scans"]
    too_large = {"kind": "modbus_tcp", "device_uid": found.device_uid, "probe": {"blob": "x" * 9000}}
    assert _discover(identity, key, [too_large]).json()["data"]["results"][0]["status"] == "rejected"
