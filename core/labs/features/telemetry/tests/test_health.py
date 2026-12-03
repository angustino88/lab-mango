"""Gateway and source health: what ingest records, and the connectivity derived from it.

Design: docs/proposals/environment-telemetry.md §6.9.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from core.labs.features.telemetry.public import IngestReading, ingest_samples
from core.labs.features.telemetry.queries.health import OFFLINE_AFTER, STALE_AFTER
from core.labs.models.telemetry import TelemetryDevice, TelemetryDeviceState

from .conftest import BASE
from .test_ingest import _op

pytestmark = pytest.mark.django_db


def _gateway(setup):
    return TelemetryDevice.objects.get(device_uid=f"equipment-{setup['gateway_equipment_id']}")


def _device(uid):
    return TelemetryDevice.objects.get(device_uid=uid)


def _connectivity(setup):
    listed = setup["coord"].get(f"{BASE}/devices", {"room_id": setup["room"].pk})
    assert listed.status_code == 200, listed.body
    return {device["device_uid"]: device["connectivity"]["value"] for device in listed.body}


def _ingest(setup, operations):
    return ingest_samples(gateway_equipment_id=setup["gateway_equipment_id"], operations=operations)


def test_a_batch_marks_the_gateway_seen_even_when_every_reading_is_refused(setup):
    result = _ingest(setup, [_op("FF:FF:FF:FF:FF:FF", [IngestReading(setup["power"], Decimal("1"))])])
    assert result.results[0].status == "rejected"
    gateway = _gateway(setup)
    assert gateway.last_seen_at is not None and gateway.first_seen_at == gateway.last_seen_at
    assert _device(setup["meter_uid"]).last_seen_at is None

    first_seen = gateway.first_seen_at
    _ingest(setup, [])
    gateway.refresh_from_db()
    assert gateway.first_seen_at == first_seen
    assert gateway.last_seen_at >= first_seen


def test_a_source_is_seen_only_when_it_answered(setup):
    silent = _op(setup["meter_uid"], [IngestReading(setup["power"], None, status="no_response")])
    assert _ingest(setup, [silent]).results[0].status == "accepted"
    assert _device(setup["meter_uid"]).last_seen_at is None

    bad_value = _op(setup["probe_uid"], [IngestReading(setup["humidity"], Decimal("150"))])
    assert _ingest(setup, [bad_value]).results[0].status == "rejected"
    assert _device(setup["probe_uid"]).last_seen_at is None

    answered = _op(setup["meter_uid"], [IngestReading(setup["power"], Decimal("42"))])
    _ingest(setup, [answered])
    meter = _device(setup["meter_uid"])
    assert meter.last_seen_at is not None and meter.first_seen_at == meter.last_seen_at


def test_the_config_version_the_gateway_reports_is_recorded(setup):
    gateway = _gateway(setup)
    assert gateway.config_version >= 1 and gateway.config_version_applied is None
    reading = [IngestReading(setup["power"], Decimal("1"))]
    _ingest(
        setup,
        [
            replace(_op(setup["meter_uid"], reading), config_version=gateway.config_version - 1),
            replace(_op(setup["meter_uid"], reading), config_version=gateway.config_version),
        ],
    )
    gateway.refresh_from_db()
    assert gateway.config_version_applied == gateway.config_version

    # A version Lab Mango never issued is not recorded (and would break the database check).
    _ingest(setup, [replace(_op(setup["meter_uid"], reading), config_version=gateway.config_version + 5)])
    gateway.refresh_from_db()
    assert gateway.config_version_applied == gateway.config_version


def test_connectivity_follows_last_seen_and_the_gateway(setup):
    meter, probe = setup["meter_uid"], setup["probe_uid"]
    gateway_uid = f"equipment-{setup['gateway_equipment_id']}"
    assert _connectivity(setup) == {gateway_uid: "unknown", meter: "unknown", probe: "unknown"}

    _ingest(setup, [_op(meter, [IngestReading(setup["power"], Decimal("10"))])])
    assert _connectivity(setup) == {gateway_uid: "online", meter: "online", probe: "unknown"}

    now = timezone.now()
    # The meter went quiet while the gateway kept pushing: stale, then offline.
    TelemetryDevice.objects.filter(device_uid=meter).update(last_seen_at=now - STALE_AFTER - timedelta(seconds=5))
    assert _connectivity(setup)[meter] == "stale"
    TelemetryDevice.objects.filter(device_uid=meter).update(last_seen_at=now - OFFLINE_AFTER)
    assert _connectivity(setup)[meter] == "offline"

    # Behind a silent gateway a source cannot be judged.
    TelemetryDevice.objects.filter(device_uid=gateway_uid).update(last_seen_at=now - OFFLINE_AFTER)
    assert _connectivity(setup) == {gateway_uid: "offline", meter: "unknown", probe: "unknown"}

    TelemetryDevice.objects.filter(device_uid=meter).update(state=TelemetryDeviceState.RETIRED)
    retired = setup["coord"].get(f"{BASE}/devices/{_device(meter).pk}")
    assert retired.body["connectivity"] == {"value": "offline", "label": "Offline"}
