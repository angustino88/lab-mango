"""Signed gateway intake of telemetry readings over HTTP."""

import json
import uuid

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.agents.tests.signing import signed_headers
from core.labs.features.telemetry.public import current_conditions
from core.labs.features.telemetry.tests.test_configuration_api import _approved_profile, _client, _source
from core.labs.models import Room, Station
from core.labs.models.telemetry import TelemetryDevice

pytestmark = pytest.mark.django_db
PATH = "/agent/telemetry/samples/bulk"
BASE = "/api/labs/telemetry"


def _post(identity, key, payload, idempotency_key=None):
    body = json.dumps(payload).encode()
    headers = signed_headers(key, identity.agent_uid, body, method="POST", path=PATH)
    if idempotency_key:
        headers["HTTP_IDEMPOTENCY_KEY"] = idempotency_key
    return APIClient().post(PATH, data=body, content_type="application/json", **headers)


def test_signed_gateway_submits_readings(enrolled):
    identity, key, _ = enrolled
    coord, admin = _client("http-coord", "coord"), _client("http-admin", "admin")
    room = Room.objects.create(sku="HTTP-R1", name="Room")
    station = Station.objects.create(sku="HTTP-S1", name="Station", room=room)
    gateway = coord.post(
        f"{BASE}/gateways", {"equipment_id": identity.equipment_id, "kind": "room_host"}, format="json"
    )
    assert gateway.status_code == 201, gateway.data
    payload = {"mode": "partial", "operations": []}

    # Registered but not yet covering anything: refused as a whole.
    no_scope = _post(
        identity,
        key,
        {
            **payload,
            "operations": [
                {
                    "data": {
                        "device_uid": "x",
                        "sample_id": str(uuid.uuid4()),
                        "observed_at": timezone.now().isoformat(),
                        "readings": [{"channel_id": 1, "value": "1"}],
                    }
                }
            ],
        },
    )
    assert no_scope.status_code == 409, no_scope.json()

    coord.post(
        f"{BASE}/gateways/{gateway.body['id']}/actions/bind-scope",
        {"target_type": "room", "target_id": room.pk},
        format="json",
    )
    meter = _approved_profile(coord, admin)
    source = _source(coord, installed_at={"type": "station", "id": station.pk}).body
    channel = coord.post(
        f"{BASE}/sources/{source['id']}/channels",
        {"unit_id": 1, "profile_id": meter["id"], "target_type": "station", "target_id": station.pk},
        format="json",
    ).body["channels"][0]
    config_version = TelemetryDevice.objects.get(pk=gateway.body["id"]).config_version

    response = _post(
        identity,
        key,
        {
            "mode": "partial",
            "operations": [
                {
                    "data": {
                        "device_uid": source["device_uid"],
                        "sample_id": str(uuid.uuid4()),
                        "observed_at": timezone.now().isoformat(),
                        "config_version": config_version,
                        "readings": [{"channel_id": channel["id"], "value": "512.5"}],
                    }
                }
            ],
        },
    )
    assert response.status_code == 200, response.json()
    gateway_device = TelemetryDevice.objects.get(pk=gateway.body["id"])
    assert gateway_device.config_version_applied == config_version
    assert gateway_device.last_seen_at is not None
    data = response.json()["data"]
    assert data["results"] == [{"status": "accepted", "errors": []}]
    assert data["config_version"] >= 1
    assert current_conditions(station_ids=[station.pk])["stations"][station.pk].power_w == 512.5

    unsigned = APIClient().post(PATH, data=b"{}", content_type="application/json")
    assert unsigned.status_code == 401
    invalid = _post(
        identity,
        key,
        {
            "mode": "partial",
            "operations": [
                {
                    "data": {
                        "device_uid": source["device_uid"],
                        "sample_id": str(uuid.uuid4()),
                        "observed_at": timezone.now().isoformat(),
                        "readings": [{"channel_id": channel["id"], "status": "ok"}],
                    }
                }
            ],
        },
    )
    assert invalid.status_code in (400, 422), invalid.json()


def test_a_retried_batch_with_its_idempotency_key_gets_the_first_response(enrolled):
    identity, key, _ = enrolled
    coord, admin = _client("idem-coord", "coord"), _client("idem-admin", "admin")
    room = Room.objects.create(sku="IDEM-R1", name="Room")
    station = Station.objects.create(sku="IDEM-S1", name="Station", room=room)
    gateway = coord.post(
        f"{BASE}/gateways", {"equipment_id": identity.equipment_id, "kind": "room_host"}, format="json"
    ).body
    coord.post(
        f"{BASE}/gateways/{gateway['id']}/actions/bind-scope",
        {"target_type": "room", "target_id": room.pk},
        format="json",
    )
    meter = _approved_profile(coord, admin)
    source = _source(coord, installed_at={"type": "station", "id": station.pk}).body
    channel = coord.post(
        f"{BASE}/sources/{source['id']}/channels",
        {"unit_id": 1, "profile_id": meter["id"], "target_type": "station", "target_id": station.pk},
        format="json",
    ).body["channels"][0]

    def batch(value):
        return {
            "mode": "partial",
            "operations": [
                {
                    "data": {
                        "device_uid": source["device_uid"],
                        "sample_id": str(uuid.UUID(int=7)),
                        "observed_at": timezone.now().isoformat(),
                        "readings": [{"channel_id": channel["id"], "value": value}],
                    }
                }
            ],
        }

    payload = batch("10")
    batch_key = str(uuid.uuid4())
    first = _post(identity, key, payload, batch_key)
    assert first.status_code == 200, first.json()
    assert first.json()["data"]["results"][0]["status"] == "accepted"

    again = _post(identity, key, payload, batch_key)
    assert again.status_code == 200
    assert again["Idempotency-Replayed"] == "true"
    assert again.json() == first.json()  # the first answer, not "duplicate"

    reused = _post(identity, key, batch("11"), batch_key)
    assert reused.status_code == 409
    assert reused.json()["error"]["code"] == "idempotency_key_reused"

    assert _post(identity, key, payload, "not-a-uuid").status_code == 400
    oversized = _post(identity, key, {**payload, "padding": "x" * 262144})
    assert oversized.status_code == 413
