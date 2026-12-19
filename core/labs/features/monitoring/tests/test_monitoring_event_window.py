"""The monitoring event time window: ``occurred_at_after`` / ``occurred_at_before`` (QRY-5, ADR 003)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from urllib.parse import urlencode

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import MonitoringEvent, MonitoringEventAction
from tests.factories import ComputingEquipmentFactory, UserFactory, grant_labs_role

URL = "/api/labs/monitoring-events"
NOON = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _event(computer, occurred_at: datetime) -> MonitoringEvent:
    return MonitoringEvent.objects.create(
        computer=computer,
        occurred_at=occurred_at,
        action=MonitoringEventAction.HEARTBEAT,
        agent_id="agent-01",
        event_id=uuid.uuid4(),
        reported_at=timezone.now(),
    )


@pytest.fixture
def coordinator(db):
    user = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def events(db):
    computer = ComputingEquipmentFactory(sku="F-WINDOW-1")
    return {
        "before": _event(computer, datetime(2026, 12, 1, 11, 59, tzinfo=UTC)),
        "start": _event(computer, NOON),
        "end": _event(computer, datetime(2026, 12, 1, 13, 0, tzinfo=UTC)),
    }


def _ids(response) -> set[int]:
    assert response.status_code == 200, response.json()
    return {item["id"] for item in response.json()["data"]}


@pytest.mark.django_db
@pytest.mark.parametrize("path", [URL, f"{URL}/export"])
class TestOccurredAtWindow:
    def test_window_includes_its_start_and_excludes_its_end(self, coordinator, events, path):
        query = urlencode({"occurred_at_after": "2026-12-01T12:00:00Z", "occurred_at_before": "2026-12-01T13:00:00Z"})
        assert _ids(coordinator.get(f"{path}?{query}")) == {events["start"].pk}

    def test_deprecated_names_keep_their_inclusive_end_for_one_release(self, coordinator, events, path):
        query = urlencode({"from_date": "2026-12-01T12:00:00Z", "to_date": "2026-12-01T13:00:00Z"})
        assert _ids(coordinator.get(f"{path}?{query}")) == {events["start"].pk, events["end"].pk}

    @pytest.mark.parametrize(
        ("query", "field", "code"),
        [
            (
                {"occurred_at_after": "2026-12-01T13:00:00Z", "occurred_at_before": "2026-12-01T12:00:00Z"},
                "occurred_at_before",
                "invalid_range",
            ),
            ({"occurred_at_after": "2026-12-01T12:00:00"}, "occurred_at_after", "invalid_format"),
            ({"occurred_at_after": "2026-12-01"}, "occurred_at_after", "invalid_format"),
            ({"occurred_at_after": ""}, "occurred_at_after", "blank"),
            ({"occurred_at_after": "2026-12-01T12:00:00Z", "to_date": "2026-12-01T13:00:00Z"}, "to_date", "invalid"),
        ],
    )
    def test_bad_windows_are_refused(self, coordinator, events, path, query, field, code):
        response = coordinator.get(f"{path}?{urlencode(query)}")
        assert response.status_code == 400, response.json()
        details = response.json()["error"]["details"]
        assert {(item["field"], item["code"]) for item in details} >= {(field, code)}
