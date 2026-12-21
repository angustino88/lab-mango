"""Group F audit fixes on the monitoring event API: bounded export (F-02), closed writes (F-24).

The strict query (F-01) is on main: see test_monitoring_event_api.py.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from core.labs.features.monitoring.queries import selectors
from core.labs.models import MonitoringEvent, MonitoringEventAction
from tests.factories import ComputingEquipmentFactory, LabEquipmentAssignmentFactory, UserFactory, grant_labs_role

URL = "/api/labs/monitoring-events"


def _coordinator() -> APIClient:
    user = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _event(computer, *, minutes_ago: int = 0) -> MonitoringEvent:
    now = timezone.now()
    return MonitoringEvent.objects.create(
        computer=computer,
        occurred_at=now - timedelta(minutes=minutes_ago),
        action=MonitoringEventAction.HEARTBEAT,
        agent_id="agent-01",
        event_id=uuid.uuid4(),
        reported_at=now,
    )


@pytest.fixture
def coordinator(db):
    return _coordinator()


@pytest.fixture
def two_computers(db):
    first = ComputingEquipmentFactory(sku="F-COMP-1")
    second = ComputingEquipmentFactory(sku="F-COMP-2")
    _event(first)
    _event(second)
    return first, second


@pytest.mark.django_db
class TestBoundedExport:
    """F-02: the export refuses a match larger than its limit instead of returning the whole table."""

    def test_export_over_the_limit_is_refused(self, coordinator, two_computers, monkeypatch):
        monkeypatch.setattr(selectors, "MAX_EXPORT_EVENTS", 1)
        response = coordinator.get(f"{URL}/export")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "monitoring_export_too_large"

        first, _ = two_computers
        narrowed = coordinator.get(f"{URL}/export", {"computing_id": first.pk})
        assert narrowed.status_code == 200
        assert len(narrowed.json()["data"]) == 1

    def test_reads_are_a_fixed_number_of_queries(self, coordinator, django_assert_max_num_queries):
        for index in range(4):
            computer = ComputingEquipmentFactory(sku=f"F-QC-{index}")
            LabEquipmentAssignmentFactory(equipment=computer)
            _event(computer, minutes_ago=index)
        with django_assert_max_num_queries(12) as captured:
            listed = coordinator.get(URL)
        assert listed.status_code == 200
        assert all(row["bench"] is not None for row in listed.json()["data"])
        baseline = len(captured)
        for index in range(4, 8):
            computer = ComputingEquipmentFactory(sku=f"F-QC-{index}")
            LabEquipmentAssignmentFactory(equipment=computer)
            _event(computer, minutes_ago=index)
        with django_assert_max_num_queries(baseline):
            assert coordinator.get(URL).status_code == 200
        with django_assert_max_num_queries(baseline):
            assert coordinator.get(f"{URL}/export").status_code == 200


@pytest.mark.django_db
class TestClosedWrites:
    """F-24: people cannot record events that pose as an agent's; agents use the signed /agent/ endpoints."""

    def test_lab_operators_cannot_record_events(self, coordinator):
        computer = ComputingEquipmentFactory(sku="F-WRITE-1")
        response = coordinator.post(URL, {"computer_sku": computer.sku, "action": "heartbeat"}, format="json")
        assert response.status_code == 403
        assert not MonitoringEvent.objects.exists()

    def test_lab_operators_still_read(self, coordinator, two_computers):
        assert coordinator.get(URL).status_code == 200

    def test_an_unknown_query_key_is_refused(self, settings):
        settings.API_KEY_ACCESS_ENABLED = True
        settings.API_KEY_WRITE_ACCESS_ENABLED = True
        _, key = APIKey.objects.create_key(name="monitoring query test")
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
        computer = ComputingEquipmentFactory(sku="F-WRITE-3")
        response = client.post(f"{URL}?zz=1", {"computer_sku": computer.sku, "action": "heartbeat"}, format="json")
        assert response.status_code == 400, response.content
        assert response.json()["error"]["code"] == "invalid_query"
        assert not MonitoringEvent.objects.exists()

    def test_inventory_snapshots_are_never_recorded_here(self, settings):
        settings.API_KEY_ACCESS_ENABLED = True
        settings.API_KEY_WRITE_ACCESS_ENABLED = True
        _, key = APIKey.objects.create_key(name="monitoring test")
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
        computer = ComputingEquipmentFactory(sku="F-WRITE-2")
        response = client.post(
            URL,
            {"computer_sku": computer.sku, "action": "inventory_snapshot", "payload": {"devices": []}},
            format="json",
        )
        assert response.status_code == 422, response.content
        fields = {detail["field"] for detail in response.json()["error"]["details"]}
        assert "action" in fields
        assert not MonitoringEvent.objects.exists()
