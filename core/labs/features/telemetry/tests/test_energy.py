"""Energy metering: exact counter deltas across buckets and consumption per target (proposal §12, no money)."""

import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlencode

import pytest
from django.utils import timezone

from core.labs.features.telemetry.application.storage import RawReading, record_readings, roll_up
from core.labs.models.telemetry import ChannelTargetBinding, TelemetryChannel, TelemetryDevice, TelemetryRollup

from .conftest import BASE

pytestmark = pytest.mark.django_db


def _meter(setup):
    """Turn the fixture's power channel into an energy counter channel."""
    TelemetryChannel.objects.filter(pk=setup["power"]).update(metric_id="energy_wh")
    channel = TelemetryChannel.objects.select_related("source").get(pk=setup["power"])
    binding = ChannelTargetBinding.objects.get(channel=channel, valid_to__isnull=True)
    return channel, binding.target_id


def _write(setup, channel, target_id, points):
    gateway = TelemetryDevice.objects.get(device_uid=f"equipment-{setup['gateway_equipment_id']}")
    now = timezone.now()
    record_readings(
        RawReading(
            observed_at=at,
            received_at=now,
            channel_id=channel.pk,
            target_id=target_id,
            metric_id="energy_wh",
            value=Decimal(value),
            room_id=setup["room"].pk,
            station_id=setup["station"].pk,
            source_id=channel.source_id,
            gateway_id=gateway.pk,
            sample_id=uuid.uuid4(),
        )
        for at, value in points
    )


def test_counter_rollups_count_every_rise_once_and_survive_a_meter_reset(setup):
    channel, target_id = _meter(setup)
    base = timezone.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)
    _write(
        setup,
        channel,
        target_id,
        [
            (base + timedelta(minutes=10), "1000"),
            (base + timedelta(minutes=50), "1150"),  # hour 0: +150
            (base + timedelta(hours=1, minutes=5), "1170"),  # hour 1: +20 since 1150 in hour 0
            (base + timedelta(hours=1, minutes=40), "20"),  # meter reset: +20 since zero
            (base + timedelta(hours=1, minutes=55), "30"),  # +10
            (base + timedelta(hours=2, minutes=10), "80"),  # hour 2: +50 since 30
        ],
    )
    since = timezone.now() - timedelta(minutes=5)
    roll_up(resolution="1h", since=since)
    roll_up(resolution="1h", since=since)  # idempotent
    deltas = list(
        TelemetryRollup.objects.filter(channel=channel, resolution="1h")
        .order_by("bucket_start")
        .values_list("delta", flat=True)
    )
    assert deltas == [Decimal("150"), Decimal("50"), Decimal("50")]

    query = urlencode(
        {
            "interval": "hour",
            "starts_at_gte": base.isoformat(),
            "starts_at_lt": (base + timedelta(hours=4)).isoformat(),
        }
    )
    response = setup["coord"].get(f"{BASE}/targets/station/{setup['station'].pk}/energy?{query}")
    assert response.status_code == 200, response.body
    body = response.body
    assert (body["consumption"], body["unit"], body["channel_count"]) == ("250.0000", "Wh", 1)
    assert [bucket["value"] for bucket in body["buckets"]] == ["150.0000", "50.0000", "50.0000"]
    assert body["targets"][0]["target"]["type"] == "station"

    # The room includes its station; per day the hours add up to the same total.
    daily = setup["coord"].get(f"{BASE}/targets/room/{setup['room'].pk}/energy?interval=day").body
    assert sum(Decimal(bucket["value"]) for bucket in daily["buckets"]) == Decimal("250")

    too_long = urlencode({"interval": "hour", "starts_at_gte": (base - timedelta(days=40)).isoformat()})
    assert setup["coord"].get(f"{BASE}/targets/room/{setup['room'].pk}/energy?{too_long}").status_code == 422
    gauge = setup["coord"].get(f"{BASE}/targets/room/{setup['room'].pk}/energy?metric=power_w")
    assert gauge.status_code == 422


def test_energy_window_includes_the_bucket_at_the_lower_bound_and_excludes_the_one_at_the_upper(setup):
    channel, target_id = _meter(setup)
    base = timezone.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)
    _write(
        setup,
        channel,
        target_id,
        [
            (base + timedelta(minutes=10), "1000"),
            (base + timedelta(minutes=50), "1150"),  # hour 0: +150
            (base + timedelta(hours=1, minutes=5), "1170"),
            (base + timedelta(hours=1, minutes=55), "1200"),  # hour 1: +50
            (base + timedelta(hours=2, minutes=10), "1300"),  # hour 2: +100
        ],
    )
    roll_up(resolution="1h", since=timezone.now() - timedelta(minutes=5))
    hour_one = urlencode(
        {
            "interval": "hour",
            "starts_at_gte": (base + timedelta(hours=1)).isoformat(),
            "starts_at_lt": (base + timedelta(hours=2)).isoformat(),
        }
    )

    response = setup["coord"].get(f"{BASE}/targets/station/{setup['station'].pk}/energy?{hour_one}")

    assert response.status_code == 200, response.body
    assert response.body["consumption"] == "50.0000"
    assert [bucket["value"] for bucket in response.body["buckets"]] == ["50.0000"]


@pytest.mark.parametrize("old_name", ["from", "to"])
def test_energy_removed_range_names_are_unknown_query_keys(setup, old_name):
    url = f"{BASE}/targets/station/{setup['station'].pk}/energy"
    response = setup["coord"].get(url, {old_name: timezone.now().isoformat()})
    assert response.status_code == 400
    assert response.data["error"]["code"] == "invalid_query"
    assert response.data["error"]["details"][0]["field"] == old_name
