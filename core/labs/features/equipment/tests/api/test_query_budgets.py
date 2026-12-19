"""List and detail query counts do not grow with rows (audit A-42; response standard PRF-1, PRF-2)."""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import EquipmentCategory, EquipmentKind
from tests.factories import create_computing_equipment

ROOT = "/api/labs/"
User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture
def coord(db):
    client = APIClient()
    client.force_authenticate(grant_labs_role(User.objects.create_user(username="budget-coord"), "coord"))
    return client


@pytest.fixture
def kind(db):
    category, _ = EquipmentCategory.objects.get_or_create(
        key="computing", defaults={"name": "Computing", "definition": "Computing", "active": True}
    )
    return EquipmentKind.objects.create(category=category, name="Budget kind")


def _units(kind, prefix, count):
    return [create_computing_equipment(sku=f"{prefix}-{i}", name=f"{prefix} {i}", kind=kind) for i in range(count)]


def _reserve(coord, units, start_hours):
    start = timezone.now() + timedelta(hours=start_hours)
    body = {
        "equipment_ids": [unit.pk for unit in units],
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=2)).isoformat(),
        "borrower_name": "Budget",
    }
    response = coord.post(ROOT + "equipment-reservations", body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert response.status_code == 201, response.data
    return response.data["data"]


def _lend(coord, units):
    body = {
        "equipment_ids": [unit.pk for unit in units],
        "borrower_name": "Budget",
        "due_at": (timezone.now() + timedelta(days=2)).isoformat(),
    }
    response = coord.post(ROOT + "equipment-loans", body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert response.status_code == 201, response.data
    return response.data["data"]


def _queries(coord, path):
    with CaptureQueriesContext(connection) as captured:
        response = coord.get(ROOT + path)
    assert response.status_code == 200, response.data
    return len(captured)


def test_reservation_list_query_count_does_not_grow_with_rows(coord, kind):
    _reserve(coord, _units(kind, "RSV-A", 1), start_hours=24)
    few = _queries(coord, "equipment-reservations")
    for index in range(3):
        _reserve(coord, _units(kind, f"RSV-B{index}", 2), start_hours=48 + index * 4)
    assert _queries(coord, "equipment-reservations") == few


def test_loan_list_query_count_does_not_grow_with_rows(coord, kind):
    _lend(coord, _units(kind, "LON-A", 1))
    few = _queries(coord, "equipment-loans")
    for index in range(3):
        _lend(coord, _units(kind, f"LON-B{index}", 2))
    assert _queries(coord, "equipment-loans") == few


def test_equipment_detail_query_count_does_not_grow_with_its_reservations(coord, kind):
    unit = _units(kind, "DET", 1)[0]
    _reserve(coord, [unit], start_hours=24)
    few = _queries(coord, f"equipment/{unit.pk}")
    for index in range(3):
        _reserve(coord, [unit], start_hours=48 + index * 4)
    assert _queries(coord, f"equipment/{unit.pk}") == few
