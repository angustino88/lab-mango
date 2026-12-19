"""Group F audit fixes on the monitoring event API: strict query (F-01), bounded export (F-02), closed writes (F-24)."""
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
@pytest.mark.parametrize("path", [URL, f"{URL}/export"])
class TestStrictQuery:
    """F-01: the list and the export validate their query like every other list."""

    def test_malformed_ids_are_refused_not_dropped(self, coordinator, two_computers, path):
        for query in ("bench_id=abc", "computing_id=-3", "bench_id=0"):
            response = coordinator.get(f"{path}?{query}")
            assert response.status_code == 400, query
            assert response.json()["error"]["code"] == "validation_failed"

    def test_unknown_parameter_is_refused(self, coordinator, two_computers, path):
        response = coordinator.get(f"{path}?computer=1")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_query"

    def test_malformed_date_is_refused(self, coordinator, two_computers, path):
        response = coordinator.get(f"{path}?occurred_at_after=yesterday")
        assert response.status_code == 400

    def test_valid_filters_still_filter(self, coordinator, two_computers, path):
        first, _ = two_computers
        since = (timezone.now() - timedelta(hours=1)).isoformat()
        response = coordinator.get(path, {"computing_id": first.pk, "occurred_at_after": since})
        assert response.status_code == 200
        assert [row["computer"]["id"] for row in response.json()["data"]] == [first.pk]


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
        assert response.status_code in (400, 422)
        assert not MonitoringEvent.objects.exists()
