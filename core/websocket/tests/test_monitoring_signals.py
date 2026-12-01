"""Unit tests for commit-safe monitoring/agent/license-check WebSocket signal helpers."""

from collections.abc import Callable
from unittest.mock import MagicMock, patch

from core.websocket import publish_service


def test_publish_computing_update_sends_canonical_monitoring_update():
    published: list[tuple[str, dict]] = []

    def fake_publish(channel: str, payload: dict) -> None:
        published.append((channel, payload))

    with patch.object(publish_service, "_publish", side_effect=fake_publish):
        publish_service.publish_computing_update(
            computing_id=42,
            event_type="device_observation_changed",
            data={"computer_id": 42, "bench_id": 7},
        )

    assert len(published) == 1
    channel, payload = published[0]
    assert channel == "ws:computing:42"
    assert payload["type"] == "monitoring_update"
    assert payload["computer_id"] == 42
    assert payload["event_type"] == "device_observation_changed"
    assert payload["data"] == {"computer_id": 42, "bench_id": 7}
    assert "timestamp" in payload


def test_schedule_computing_monitoring_signal_publishes_all_three_channels_on_commit():
    callbacks: list[Callable[[], None]] = []
    published: list[tuple[str, dict]] = []

    def fake_on_commit(fn: Callable[[], None]) -> None:
        callbacks.append(fn)

    def fake_publish(channel: str, payload: dict) -> None:
        published.append((channel, payload))

    qs = MagicMock()
    qs.values_list.return_value.first.return_value = 9

    with (
        patch("django.db.transaction.on_commit", side_effect=fake_on_commit),
        patch.object(publish_service, "_publish", side_effect=fake_publish),
        patch(
            "core.labs.models.resource.equipment.assignment.EquipmentAssignment.objects.filter",
            return_value=qs,
        ),
    ):
        publish_service.schedule_computing_monitoring_signal(
            computing_id=12,
            event_type="agent_state_changed",
            data={"state": "active"},
        )
        # Nothing published before commit
        assert published == []
        assert len(callbacks) == 1
        # Execute post-commit callback
        callbacks[0]()

    channels = [channel for channel, _ in published]
    assert channels == [
        "ws:computing:12",
        "ws:monitoring:9",
        "ws:monitoring:dashboard",
    ]
    for _, payload in published:
        assert payload["type"] == "monitoring_update"
        assert payload["event_type"] == "agent_state_changed"
        assert payload["data"]["computer_id"] == 12
        assert payload["data"]["bench_id"] == 9
        assert payload["data"]["state"] == "active"


def test_schedule_computing_monitoring_signal_skips_bench_channel_when_unassigned():
    callbacks: list[Callable[[], None]] = []
    published: list[tuple[str, dict]] = []

    qs = MagicMock()
    qs.values_list.return_value.first.return_value = None

    with (
        patch("django.db.transaction.on_commit", side_effect=callbacks.append),
        patch.object(publish_service, "_publish", side_effect=lambda ch, p: published.append((ch, p))),
        patch(
            "core.labs.models.resource.equipment.assignment.EquipmentAssignment.objects.filter",
            return_value=qs,
        ),
    ):
        publish_service.schedule_computing_monitoring_signal(
            computing_id=15,
            event_type="license_check_updated",
            data={"check_key": "vector"},
        )
        callbacks[0]()

    channels = [channel for channel, _ in published]
    assert channels == ["ws:computing:15", "ws:monitoring:dashboard"]
    assert published[0][1]["data"] == {
        "check_key": "vector",
        "computer_id": 15,
        "bench_id": None,
    }


def test_schedule_computing_monitoring_signal_swallows_errors():
    callbacks: list[Callable[[], None]] = []

    with (
        patch("django.db.transaction.on_commit", side_effect=callbacks.append),
        patch(
            "core.labs.models.resource.equipment.assignment.EquipmentAssignment.objects.filter",
            side_effect=RuntimeError("db lookup boom"),
        ),
    ):
        publish_service.schedule_computing_monitoring_signal(
            computing_id=21,
            event_type="device_observation_changed",
        )
        # Must not raise
        callbacks[0]()
