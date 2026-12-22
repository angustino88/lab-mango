"""Tests for MonitoringEvent HTTP API and query selectors."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.monitoring import public
from core.labs.models import MonitoringEvent, MonitoringEventAction
from core.users.models import User
from tests.factories import ComputingEquipmentFactory

_PATCH_APIKEY = "rest_framework_api_key.permissions.HasAPIKey.has_permission"


@pytest.fixture
def computer(db):
    return ComputingEquipmentFactory(name="Station Alpha", sku="COMP-ALPHA-001")


@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser(
        username="monitoring_admin",
        email="admin@example.com",
        password="secret",
    )


@pytest.fixture
def auth_client(admin_user):
    client = APIClient()
    client.force_authenticate(user=admin_user)
    return client


@pytest.fixture
def recorder_client(settings, db):
    """Recording an event is closed to users (audit F-24); only an API key in a write-enabled test setting may."""
    from rest_framework_api_key.models import APIKey

    settings.API_KEY_ACCESS_ENABLED = True
    settings.API_KEY_WRITE_ACCESS_ENABLED = True
    _, key = APIKey.objects.create_key(name="monitoring recorder")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
    return client


@pytest.mark.django_db
class TestMonitoringEventQueries:
    def test_list_and_get_monitoring_events(self, computer):
        now = timezone.now()
        e1 = MonitoringEvent.objects.create(
            computer=computer,
            occurred_at=now - timedelta(minutes=10),
            action=MonitoringEventAction.HEARTBEAT,
            agent_id="agent-01",
            event_id=uuid.uuid4(),
            reported_at=now,
        )
        e2 = MonitoringEvent.objects.create(
            computer=computer,
            occurred_at=now - timedelta(minutes=5),
            action=MonitoringEventAction.ALERT_RAISED,
            action_name="CPU_OVERHEAT",
            agent_id="agent-01",
            event_id=uuid.uuid4(),
            reported_at=now,
        )

        all_events = list(public.list_monitoring_events())
        assert len(all_events) == 2
        assert all_events[0] == e2  # newest first

        filtered = list(public.list_monitoring_events(action=MonitoringEventAction.ALERT_RAISED.value))
        assert len(filtered) == 1
        assert filtered[0].action_name == "CPU_OVERHEAT"

        retrieved = public.get_monitoring_event(event_id=e1.id)
        assert retrieved.id == e1.id

    def test_missing_event_raises_not_found(self):
        with pytest.raises(public.MonitoringEventNotFound):
            public.get_monitoring_event(event_id=99999)


@pytest.mark.django_db
class TestMonitoringEventCommands:
    def test_create_event_success(self, computer):
        command = public.CreateMonitoringEventInput(
            computer_sku=computer.sku,
            action=MonitoringEventAction.HEARTBEAT.value,
            payload={"cpu": 15.5},
            agent_id="agent-node-1",
        )
        event = public.create_monitoring_event(command)
        assert event.id is not None
        assert event.computer == computer
        assert event.payload == {"cpu": 15.5}

    def test_create_event_with_duplicate_id_raises_conflict(self, computer):
        event_uuid = uuid.uuid4()
        command = public.CreateMonitoringEventInput(
            computer_sku=computer.sku,
            action=MonitoringEventAction.HEARTBEAT.value,
            agent_id="agent-node-1",
            event_id=event_uuid,
        )
        public.create_monitoring_event(command)

        with pytest.raises(public.MonitoringEventConflict):
            public.create_monitoring_event(command)


@pytest.mark.django_db
class TestMonitoringEventAPI:
    def test_unauthenticated_rejected(self):
        client = APIClient()
        with patch(_PATCH_APIKEY, return_value=False):
            response = client.get("/api/labs/monitoring-events")
            assert response.status_code in (401, 403)

    def test_list_monitoring_events_endpoint(self, auth_client, computer):
        now = timezone.now()
        MonitoringEvent.objects.create(
            computer=computer,
            occurred_at=now,
            action=MonitoringEventAction.HEARTBEAT,
            agent_id="agent-01",
            event_id=uuid.uuid4(),
            reported_at=now,
        )

        response = auth_client.get("/api/labs/monitoring-events")
        assert response.status_code == 200
        data = response.json()
        assert "data" in data
        assert len(data["data"]) == 1
        assert data["data"][0]["action"]["value"] == "heartbeat"

    def test_create_monitoring_event_endpoint(self, recorder_client, computer):
        payload = {
            "computer_sku": computer.sku,
            "action": "device_inserted",
            "subject_type": "usb_device",
            "subject_name": "Flash Drive",
            "payload": {"vendor_id": "0x1234"},
        }
        response = recorder_client.post("/api/labs/monitoring-events", payload, format="json")
        assert response.status_code == 201
        data = response.json()["data"]
        assert data["action"]["value"] == "device_inserted"
        assert data["subject"]["type"] == "usb_device"

    def test_retrieve_event_detail_endpoint(self, auth_client, computer):
        now = timezone.now()
        event = MonitoringEvent.objects.create(
            computer=computer,
            occurred_at=now,
            action=MonitoringEventAction.HEARTBEAT,
            agent_id="agent-01",
            event_id=uuid.uuid4(),
            reported_at=now,
        )
        response = auth_client.get(f"/api/labs/monitoring-events/{event.id}")
        assert response.status_code == 200
        assert response.json()["data"]["id"] == event.id

    def test_export_monitoring_events_endpoint(self, auth_client, computer):
        now = timezone.now()
        MonitoringEvent.objects.create(
            computer=computer,
            occurred_at=now,
            action=MonitoringEventAction.HEARTBEAT,
            agent_id="agent-01",
            event_id=uuid.uuid4(),
            reported_at=now,
        )
        response = auth_client.get("/api/labs/monitoring-events/export")
        assert response.status_code == 200
        data = response.json()["data"]
        assert isinstance(data, list)
        assert len(data) == 1

    def _events_around(self, computer, lower, upper):
        """One event just before, at, and just inside each bound; returns ids by label."""
        second = timedelta(seconds=1)
        instants = {"before": lower - second, "at_lower": lower, "inside": upper - second, "at_upper": upper}
        return {
            label: MonitoringEvent.objects.create(
                computer=computer,
                occurred_at=at,
                action=MonitoringEventAction.HEARTBEAT,
                agent_id="agent-01",
                event_id=uuid.uuid4(),
                reported_at=at,
            ).id
            for label, at in instants.items()
        }

    def test_occurred_at_range_includes_the_lower_and_excludes_the_upper_bound(self, auth_client, computer):
        lower, upper = datetime(2026, 3, 1, 12, tzinfo=UTC), datetime(2026, 3, 2, 12, tzinfo=UTC)
        ids = self._events_around(computer, lower, upper)
        window = {"occurred_at_gte": lower.isoformat(), "occurred_at_lt": upper.isoformat()}

        for url in ("/api/labs/monitoring-events", "/api/labs/monitoring-events/export"):
            response = auth_client.get(url, window)
            assert response.status_code == 200, response.content
            assert {row["id"] for row in response.json()["data"]} == {ids["at_lower"], ids["inside"]}

    @pytest.mark.parametrize("old_name", ["from" + "_date", "to" + "_date"])
    def test_removed_range_names_are_treated_like_any_unknown_key(self, auth_client, computer, old_name):
        lower = datetime(2026, 3, 1, 12, tzinfo=UTC)
        for url in ("/api/labs/monitoring-events", "/api/labs/monitoring-events/export"):
            response = auth_client.get(url, {old_name: lower.isoformat()})
            assert response.status_code == 400, url
            assert response.json()["error"]["code"] == "invalid_query"
            assert response.json()["error"]["details"][0]["field"] == old_name

    @pytest.mark.parametrize(
        ("params", "field", "code"),
        [
            ({"occurred_at_gte": "2026-03-01T12:00:00"}, "occurred_at_gte", "invalid_format"),
            ({"occurred_at_lt": "not-a-date"}, "occurred_at_lt", "invalid_format"),
            (
                {"occurred_at_gte": "2026-03-02T12:00:00Z", "occurred_at_lt": "2026-03-01T12:00:00Z"},
                "occurred_at_lt",
                "invalid_range",
            ),
            ({"computing_id": "abc"}, "computing_id", "invalid"),
            ({"bench_id": "abc"}, "bench_id", "invalid"),
        ],
    )
    def test_invalid_filters_are_rejected_on_list_and_export(self, auth_client, params, field, code):
        for url in ("/api/labs/monitoring-events", "/api/labs/monitoring-events/export"):
            response = auth_client.get(url, params)
            assert response.status_code == 400, (url, response.content)
            error = response.json()["error"]
            assert error["code"] == "validation_failed"
            assert {(d["field"], d["code"]) for d in error["details"]} == {(field, code)}

    def test_create_missing_computer_returns_404(self, recorder_client):
        payload = {
            "computer_sku": "NONEXISTENT-SKU-9999",
            "action": "heartbeat",
        }
        response = recorder_client.post("/api/labs/monitoring-events", payload, format="json")
        assert response.status_code == 404
