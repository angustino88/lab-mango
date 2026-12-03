"""Server-side thresholds and the 3D room scene (docs/proposals/environment-telemetry.md §7.5)."""

from decimal import Decimal

import pytest

from core.labs.features.telemetry.public import IngestReading, ingest_samples

from .conftest import BASE
from .test_ingest import _op

pytestmark = pytest.mark.django_db


def _ingest(setup, uid, readings):
    ingest_samples(gateway_equipment_id=setup["gateway_equipment_id"], operations=[_op(uid, readings)])


def test_seeded_defaults_match_the_dashboard_and_overrides_win(setup):
    coord = setup["coord"]
    listed = coord.get(f"{BASE}/thresholds")
    assert listed.status_code == 200, listed.body
    defaults = {item["metric"]["id"]: item for item in listed.body if item["target"] is None}
    assert defaults["temperature_c"]["warning_high"] == "30.0000"
    assert defaults["humidity_percent"]["critical_high"] == "75.0000"
    assert defaults["power_w"]["relative_to"]["value"] == "power_capacity"

    station = setup["station"]
    created = coord.post(
        f"{BASE}/thresholds",
        {
            "metric_id": "power_w",
            "target_type": "station",
            "target_id": station.pk,
            "relative_to": "",
            "warning_high": "1000",
            "critical_high": "1500",
        },
        format="json",
    )
    assert created.status_code == 201, created.data
    assert created.body["target"] == {"id": station.pk, "name": station.name, "type": "station"}

    duplicate = coord.post(
        f"{BASE}/thresholds",
        {"metric_id": "power_w", "target_type": "station", "target_id": station.pk, "warning_high": "1"},
        format="json",
    )
    assert duplicate.status_code == 409
    unordered = coord.patch(f"{BASE}/thresholds/{created.body['id']}", {"warning_high": "2000"}, format="json")
    assert unordered.status_code == 422

    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("1200"))])
    scene = coord.get(f"{BASE}/rooms/{setup['room'].pk}/scene").body
    [row] = scene["stations"]
    assert row["metrics"]["power_w"]["level"]["value"] == "warning"

    assert coord.delete(f"{BASE}/thresholds/{created.body['id']}").status_code == 204
    after = coord.get(f"{BASE}/rooms/{setup['room'].pk}/scene").body
    # Back to the default: relative to a capacity the station does not have, so no band applies.
    assert after["stations"][0]["metrics"]["power_w"]["level"]["value"] == "ok"
    assert after["thresholds_version"] != scene["thresholds_version"]


def test_scene_combines_values_and_reports_levels_devices_and_gateway(setup):
    station = setup["station"]
    station.power_capacity_w = 2000
    station.save(update_fields=["power_capacity_w"])
    coord, room = setup["coord"], setup["room"]

    empty = coord.get(f"{BASE}/rooms/{room.pk}/scene")
    assert empty.status_code == 200, empty.body
    assert empty.body["room"]["level"]["value"] == "unknown"
    assert empty.body["stations"][0]["level"]["value"] == "unknown"

    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("1700"))])  # 85 % of capacity
    _ingest(
        setup,
        setup["probe_uid"],
        [IngestReading(setup["temperature"], Decimal("24")), IngestReading(setup["humidity"], Decimal("80"))],
    )
    scene = coord.get(f"{BASE}/rooms/{room.pk}/scene").body
    power = scene["stations"][0]["metrics"]["power_w"]
    assert (power["value"], power["level"]["value"], power["capacity"], power["is_stale"]) == (
        "1700.0000",
        "warning",
        "2000.0000",
        False,
    )
    assert scene["stations"][0]["level"]["value"] == "warning"
    room_metrics = scene["room"]["metrics"]
    assert room_metrics["humidity_percent"]["level"]["value"] == "critical"
    assert room_metrics["temperature_c"]["level"]["value"] == "ok"
    assert room_metrics["power_w"]["value"] == "1700.0000"  # the room includes what is inside it
    assert scene["room"]["level"]["value"] == "critical"

    assert scene["gateway"]["connectivity"]["value"] == "online"
    assert {device["device_uid"] for device in scene["devices"]} == {setup["meter_uid"], setup["probe_uid"]}
    assert coord.get(f"{BASE}/rooms/999999/scene").status_code == 404
