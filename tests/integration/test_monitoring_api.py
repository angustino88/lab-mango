"""Integration tests for monitoring event feature."""
from __future__ import annotations

import uuid

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import MonitoringEvent, MonitoringEventAction
from tests.factories import (
    BenchFactory,
    ComputingEquipmentFactory,
    LabMonitoringFactory,
    UserFactory,
    grant_labs_role,
)


@pytest.fixture()
def monitoring_user(db):
    return UserFactory(username="monitoruser")


@pytest.fixture()
def monitoring_client(monitoring_user):
    client = APIClient()
    grant_labs_role(monitoring_user, "coord")
    client.force_authenticate(user=monitoring_user)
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
class TestListMonitoringEvents:
    def test_unauthenticated_returns_401_or_403(self):
        client = APIClient()
        response = client.get("/api/labs/monitoring-events")
        assert response.status_code in (401, 403)

    def test_authenticated_returns_200(self, monitoring_client):
        response = monitoring_client.get("/api/labs/monitoring-events")
        assert response.status_code == 200

    def test_returns_monitoring_entries(self, monitoring_client):
        lab = BenchFactory()
        LabMonitoringFactory(bench=lab)
        response = monitoring_client.get("/api/labs/monitoring-events")
        assert response.status_code == 200
        payload = response.json()
        assert "data" in payload
        assert len(payload["data"]) >= 1

@pytest.mark.django_db
class TestCreateMonitoringEvent:
    def test_create_heartbeat_event(self, recorder_client):
        computer = ComputingEquipmentFactory(sku="COMP-EVENT-001")
        response = recorder_client.post(
            "/api/labs/monitoring-events",
            {
                "computer_sku": computer.sku,
                "action": "heartbeat",
                "payload": {"status": "healthy"},
            },
            format="json",
        )
        assert response.status_code == 201
        data = response.json()["data"]
        assert data["action"]["value"] == "heartbeat"
        assert data["computer"]["id"] == computer.id

    def test_create_event_duplicate_conflict(self, recorder_client):
        computer = ComputingEquipmentFactory(sku="COMP-EVENT-002")
        event_id = str(uuid.uuid4())
        payload = {
            "computer_sku": computer.sku,
            "action": "heartbeat",
            "agent_id": "test-agent-unique",
            "event_id": event_id,
        }
        res1 = recorder_client.post("/api/labs/monitoring-events", payload, format="json")
        assert res1.status_code == 201

        res2 = recorder_client.post("/api/labs/monitoring-events", payload, format="json")
        assert res2.status_code == 409

    def test_create_missing_computer_returns_404(self, recorder_client):
        response = recorder_client.post(
            "/api/labs/monitoring-events",
            {
                "computer_sku": "NONEXISTENT-SKU-404",
                "action": "heartbeat",
            },
            format="json",
        )
        assert response.status_code == 404


@pytest.mark.django_db
class TestExportMonitoringEvents:
    def test_export_monitoring_events(self, monitoring_client):
        computer = ComputingEquipmentFactory()
        MonitoringEvent.objects.create(
            computer=computer,
            action=MonitoringEventAction.HEARTBEAT,
            agent_id="agent-export",
            event_id=uuid.uuid4(),
            reported_at=timezone.now(),
            occurred_at=timezone.now(),
        )
        response = monitoring_client.get("/api/labs/monitoring-events/export")
        assert response.status_code == 200
        assert isinstance(response.json()["data"], list)
