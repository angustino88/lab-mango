"""Live pushes, stored level and connectivity changes, and alerts (proposal §6.9, §7.4, §7.5, §12)."""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.utils import timezone

from core.labs.features.telemetry.application import live
from core.labs.features.telemetry.application.health import sweep_connectivity
from core.labs.features.telemetry.application.levels import evaluate_levels
from core.labs.features.telemetry.public import IngestReading, ingest_samples
from core.labs.models.telemetry import TelemetryDevice, TelemetryLatest, TelemetryTarget, TelemetryTargetLevel
from core.websocket.features.telemetry.handler import OPERATOR, READER, _access, _listen_redis
from core.websocket.models import Notification, TeamsMessage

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


def test_telemetry_websocket_admits_operators_and_dashboard_readers_of_rooms_and_stations(setup):
    _client("ws-coord", "coord")
    _client("ws-member", "member")
    users = get_user_model().objects
    operator, member = users.get(username="ws-coord"), users.get(username="ws-member")
    room, station = setup["room"].pk, setup["station"].pk
    assert async_to_sync(_access)(operator.pk, "room", room) == OPERATOR
    assert async_to_sync(_access)(member.pk, "room", room) == READER
    assert async_to_sync(_access)(member.pk, "station", station) == READER
    assert async_to_sync(_access)(member.pk, "equipment", setup["gateway_equipment_id"]) is None
    assert async_to_sync(_access)(operator.pk, "room", 999999) is None


def test_readers_receive_readings_and_levels_but_not_device_connectivity(monkeypatch):
    messages = [{"type": live.LATEST}, {"type": live.CONNECTIVITY}, {"type": live.STATUS_CHANGED}]

    async def subscribe(channel):
        for message in messages:
            yield message

    monkeypatch.setattr("core.websocket.features.telemetry.handler.pubsub.subscribe", subscribe)
    sent = []

    async def send(event):
        sent.append(json.loads(event["text"])["type"])

    async_to_sync(_listen_redis)(send, "ch", allowed=frozenset({live.LATEST, live.STATUS_CHANGED}))
    assert sent == [live.LATEST, live.STATUS_CHANGED]
    sent.clear()
    async_to_sync(_listen_redis)(send, "ch", allowed=None)
    assert len(sent) == 3


def test_dashboard_readers_read_the_scene_without_device_configuration(setup):
    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("5"))])
    path = f"/api/labs/telemetry/rooms/{setup['room'].pk}/scene"
    member = _client("scene-member", "member").get(path)
    assert member.status_code == 200, member.body
    assert member.body["stations"][0]["metrics"]["power_w"]["value"] == "5.0000"
    assert (member.body["devices"], member.body["gateway"]) == ([], None)
    operator = setup["coord"].get(path).body
    assert operator["devices"] and operator["gateway"] is not None
    assert _client("scene-member-2", "member").get("/api/labs/telemetry/sources").status_code == 403


class _RefusingConnection:
    """A broker connection whose single attempt is refused, as when Redis is down."""

    def __init__(self):
        self.attempts = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ensure_connection(self, **options):
        from kombu.exceptions import OperationalError

        self.attempts.append(options)
        raise OperationalError("Error 111 connecting to redis:6379. Connection refused.")


@pytest.fixture
def broker_down(monkeypatch):
    """Tasks go to a broker (as in production, not run inline) and the broker refuses connections."""
    from types import SimpleNamespace

    from django.core.cache import cache

    from core.labs.features.telemetry.tasks import evaluate_levels_task

    cache.delete(live._LEVEL_NUDGE_KEY)
    connection = _RefusingConnection()
    queued = []
    app = SimpleNamespace(conf=SimpleNamespace(task_always_eager=False), connection_for_write=lambda: connection)
    monkeypatch.setattr(evaluate_levels_task, "_get_app", lambda: app)
    monkeypatch.setattr(evaluate_levels_task, "apply_async", lambda *a, **k: queued.append(k))
    return SimpleNamespace(connection=connection, queued=queued)


def test_ingest_succeeds_while_the_task_broker_is_down(
    setup, published, broker_down, django_capture_on_commit_callbacks
):
    """The level nudge only speeds up what the per-minute sweep does. A broker outage must not turn an upload
    whose readings are already committed into an error, nor hold it up with connection retries."""
    with django_capture_on_commit_callbacks(execute=True):
        result = ingest_samples(
            gateway_equipment_id=setup["gateway_equipment_id"],
            operations=[_op(setup["meter_uid"], [IngestReading(setup["power"], Decimal("42"))])],
        )
    assert result.results[0].status == "accepted"
    assert TelemetryLatest.objects.get(channel_id=setup["power"]).value == Decimal("42")
    assert broker_down.connection.attempts == [{"max_retries": 0}]  # one attempt, no kombu retries
    assert broker_down.queued == []  # not queued; the sweep catches up


def test_level_nudge_is_queued_once_without_retries_or_result(monkeypatch):
    """With a reachable broker the task is sent on the checked connection, without publish retries and
    without a result-backend subscription (which would retry Redis for about 20 s during an outage)."""
    from types import SimpleNamespace

    from core.labs.features.telemetry.tasks import evaluate_levels_task

    class Connection(_RefusingConnection):
        def ensure_connection(self, **options):
            self.attempts.append(options)

    connection = Connection()
    queued = []
    app = SimpleNamespace(conf=SimpleNamespace(task_always_eager=False), connection_for_write=lambda: connection)
    monkeypatch.setattr(evaluate_levels_task, "_get_app", lambda: app)
    monkeypatch.setattr(evaluate_levels_task, "apply_async", lambda *a, **k: queued.append(k))
    live._queue_level_evaluation()
    assert queued == [{"retry": False, "ignore_result": True, "connection": connection}]


def test_critical_level_and_offline_device_post_once_to_the_lab_operations_channel(setup, published, teams_on):
    _ingest(setup, setup["probe_uid"], [IngestReading(setup["humidity"], Decimal("80"))])
    evaluate_levels()
    critical = TeamsMessage.objects.filter(event_type="telemetry.critical")
    assert critical.exists()
    assert set(critical.values_list("audience", "channel")) == {("channel", "lab_operations")}
    assert critical.first().body["card"]["body"][0]["color"] == "Attention"
    evaluate_levels()  # unchanged: nothing new
    count = critical.count()
    assert TeamsMessage.objects.filter(event_type="telemetry.critical").count() == count

    _ingest(setup, setup["meter_uid"], [IngestReading(setup["power"], Decimal("1"))])
    sweep_connectivity()
    gateway = TelemetryDevice.objects.get(device_uid=f"equipment-{setup['gateway_equipment_id']}")
    TelemetryDevice.objects.filter(pk=gateway.pk).update(last_seen_at=timezone.now() - timedelta(hours=1))
    sweep_connectivity()
    offline = TeamsMessage.objects.get(event_type="telemetry.device_offline", body__data__role=gateway.role)
    assert (offline.audience, offline.channel, offline.recipient_id) == ("channel", "lab_operations", None)
    assert offline.body["title"].startswith("Gateway offline")
