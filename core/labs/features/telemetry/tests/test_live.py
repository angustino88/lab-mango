"""Live pushes, stored level and connectivity changes, and alerts (proposal §6.9, §7.4, §7.5, §12)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from asgiref.sync import async_to_sync
from django.utils import timezone

from core.labs.features.telemetry.application import live
from core.labs.features.telemetry.application.health import sweep_connectivity
from core.labs.features.telemetry.application.levels import evaluate_levels
from core.labs.features.telemetry.public import IngestReading, ingest_samples
from core.labs.models.telemetry import TelemetryDevice, TelemetryLatest, TelemetryTarget, TelemetryTargetLevel
from core.websocket.features.telemetry.handler import _can_view
from core.websocket.models import Notification

from .test_configuration_api import _client
from .test_ingest import _op

pytestmark = pytest.mark.django_db


@pytest.fixture
def published(monkeypatch):
    sent = []
    monkeypatch.setattr(live, "publish_telemetry", lambda *args: sent.append(args))
    return sent


def _ingest(setup, uid, readings):
    ingest_samples(gateway_equipment_id=setup["gateway_equipment_id"], operations=[_op(uid, readings)])


def test_new_readings_are_pushed_to_the_target_its_station_and_its_room(
    setup, published, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("42"))])
    station, room = setup["station"].pk, setup["room"].pk
    latest = [args for args in published if args[2] == live.LATEST]
    # The meter measures the station: its own channel is the station's, then the room's.
    assert [(args[0], args[1]) for args in latest] == [("station", station), ("room", room)]
    assert latest[0][3]["value"] == "42" and latest[0][3]["channel_id"] == setup["power"]


def test_level_changes_are_stored_once_pushed_and_critical_alerts_operators(
    setup, published, django_capture_on_commit_callbacks
):
    _ingest(setup, setup["probe_uid"], [IngestReading(setup["humidity"], Decimal("80"))])  # critical > 75 %
    with django_capture_on_commit_callbacks(execute=True):
        changes = evaluate_levels()
    room_target = TelemetryTarget.objects.get(room=setup["room"])
    assert {change.target_id: change.level for change in changes}[room_target.pk] == "critical"
    assert TelemetryTargetLevel.objects.get(target=room_target).level == "critical"
    statuses = [args for args in published if args[2] == live.STATUS_CHANGED]
    assert ("room", setup["room"].pk) in [(args[0], args[1]) for args in statuses]
    alerts = Notification.objects.filter(message__endswith="telemetry critical")
    assert alerts.exists()
    count = alerts.count()

    assert evaluate_levels() == []  # nothing changed, nothing announced
    assert alerts.count() == count

    # Data stops: the level becomes unknown (no alert for that).
    TelemetryLatest.objects.update(observed_at=timezone.now() - timedelta(hours=1))
    changes = evaluate_levels()
    assert {change.target_id: change.level for change in changes}[room_target.pk] == "unknown"
    assert alerts.count() == count


def test_connectivity_changes_are_announced_once_and_offline_alerts(
    setup, published, django_capture_on_commit_callbacks
):
    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("1"))])
    with django_capture_on_commit_callbacks(execute=True):
        changes = sweep_connectivity()
    gateway_uid = f"equipment-{setup['gateway_equipment_id']}"
    gateway = TelemetryDevice.objects.get(device_uid=gateway_uid)
    assert {(change.device_id, change.connectivity) for change in changes} >= {(gateway.pk, "online")}
    assert [args for args in published if args[2] == live.CONNECTIVITY]
    assert sweep_connectivity() == []

    TelemetryDevice.objects.filter(pk=gateway.pk).update(last_seen_at=timezone.now() - timedelta(hours=1))
    changes = sweep_connectivity()
    assert (gateway.pk, "offline") in {(change.device_id, change.connectivity) for change in changes}
    assert Notification.objects.filter(message__startswith="Gateway offline").exists()


def test_telemetry_websocket_requires_lab_operations_and_an_existing_resource(setup):
    operator = _client("ws-coord", "coord").handler._force_user
    member = _client("ws-member", "member").handler._force_user
    room = setup["room"].pk
    assert async_to_sync(_can_view)(operator.pk, "room", room) is True
    assert async_to_sync(_can_view)(member.pk, "room", room) is False
    assert async_to_sync(_can_view)(operator.pk, "room", 999999) is False
