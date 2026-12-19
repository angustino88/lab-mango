"""Operator reads: current values and history per room, station, bench or equipment (proposal §7.2)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from core.labs.features.telemetry.application.storage import roll_up
from core.labs.features.telemetry.public import IngestReading, ingest_samples

from .conftest import BASE
from .test_ingest import _op

pytestmark = pytest.mark.django_db


def _ingest(setup, uid, readings, at=None):
    ingest_samples(gateway_equipment_id=setup["gateway_equipment_id"], operations=[_op(uid, readings, at=at)])


def test_latest_lists_the_target_and_optionally_what_is_inside_it(setup):
    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("250"))])
    _ingest(
        setup,
        setup["probe_uid"],
        [IngestReading(setup["temperature"], Decimal("22.5")), IngestReading(setup["humidity"], None, "no_response")],
    )
    coord, room = setup["coord"], setup["room"]

    own = coord.get(f"{BASE}/targets/room/{room.pk}/latest")
    assert own.status_code == 200, own.body
    assert own.body["target"] == {"type": "room", "id": room.pk, "name": room.name}
    by_metric = {item["metric"]["id"]: item for item in own.body["readings"]}
    assert set(by_metric) == {"temperature_c", "humidity_percent"}
    assert by_metric["temperature_c"]["value"] == "22.5000"
    assert by_metric["temperature_c"]["is_stale"] is False
    assert by_metric["humidity_percent"]["status"]["value"] == "no_response"
    assert by_metric["humidity_percent"]["value"] is None

    wide = coord.get(f"{BASE}/targets/room/{room.pk}/latest", {"include_descendants": "true", "metrics": "power_w"})
    [power] = wide.body["readings"]
    assert power["target"] == {"type": "station", "id": setup["station"].pk, "name": setup["station"].name}
    assert power["unit"] == "W"

    assert coord.get(f"{BASE}/targets/room/{room.pk}/latest", {"metrics": "nope"}).status_code == 400
    assert coord.get(f"{BASE}/targets/room/{room.pk}/latest", {"bogus": 1}).status_code == 400
    assert coord.get(f"{BASE}/targets/room/999999/latest").status_code == 404


def test_history_serves_raw_and_combined_rollups_within_bounds(setup):
    base = timezone.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
    for seconds, value in ((5, "100"), (35, "300")):
        _ingest(
            setup,
            setup["meter_uid"],
            [IngestReading(setup["power"], Decimal(value))],
            at=base + timedelta(seconds=seconds),
        )
    roll_up(resolution="1m", since=timezone.now() - timedelta(minutes=5))
    coord, station = setup["coord"], setup["station"]
    window = {
        "observed_at_after": (base - timedelta(minutes=5)).isoformat(),
        "observed_at_before": (base + timedelta(minutes=5)).isoformat(),
    }

    raw = coord.get(f"{BASE}/targets/station/{station.pk}/history", {**window, "resolution": "raw"})
    assert raw.status_code == 200, raw.body
    [series] = raw.body["series"]
    assert series["channel"]["id"] == setup["power"]
    assert [point["value"] for point in series["points"]] == ["100.0000", "300.0000"]

    minute = coord.get(f"{BASE}/targets/station/{station.pk}/history", window)
    assert minute.body["resolution"]["value"] == "1m"
    [series] = minute.body["series"]
    assert series["channel"] is None and series["metric"]["id"] == "power_w"
    [point] = series["points"]
    assert (point["value"], point["min"], point["max"]) == ("200.0000", "100.0000", "300.0000")

    # The room sees the station's power only when asked to look inside.
    room = setup["room"].pk
    assert coord.get(f"{BASE}/targets/room/{room}/history", window).body["series"] == []
    inside = coord.get(f"{BASE}/targets/room/{room}/history", {**window, "include_descendants": "true"})
    assert len(inside.body["series"]) == 1

    too_long = {
        "observed_at_after": (base - timedelta(days=3)).isoformat(),
        "observed_at_before": base.isoformat(),
        "resolution": "raw",
    }
    refused = coord.get(f"{BASE}/targets/station/{station.pk}/history", too_long)
    assert refused.status_code == 422 and refused.data["error"]["code"] == "telemetry_history_too_large"


def test_history_window_keeps_the_deprecated_names_for_one_release(setup):
    """``from`` and ``to`` still work, but cannot be mixed with the QRY-5 names (ADR 003)."""
    base = timezone.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("100"))], at=base + timedelta(seconds=5))
    coord, station = setup["coord"], setup["station"]
    url = f"{BASE}/targets/station/{station.pk}/history"
    start, end = (base - timedelta(minutes=5)).isoformat(), (base + timedelta(minutes=5)).isoformat()

    old = coord.get(url, {"from": start, "to": end, "resolution": "raw"})
    new = coord.get(url, {"observed_at_after": start, "observed_at_before": end, "resolution": "raw"})
    assert old.status_code == new.status_code == 200, (old.body, new.body)
    assert old.body["series"] == new.body["series"]
    assert (old.body["starts_at"], old.body["ends_at"]) == (new.body["starts_at"], new.body["ends_at"])

    mixed = coord.get(url, {"observed_at_after": start, "to": end})
    assert mixed.status_code == 400
    assert [item["field"] for item in mixed.data["error"]["details"]] == ["to"]

    reversed_window = coord.get(url, {"observed_at_after": end, "observed_at_before": start})
    assert reversed_window.status_code == 400
    assert reversed_window.data["error"]["details"][0]["code"] == "invalid_range"

    naive = coord.get(url, {"observed_at_after": "2026-12-01T12:00:00"})
    assert naive.status_code == 400
