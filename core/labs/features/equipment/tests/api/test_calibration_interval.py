"""Calibration set up on the equipment: ``calibration_interval_months`` (design note equipment-calibration-setup)."""

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import Equipment, EquipmentCategory, EquipmentKind

ROOT = "/api/labs/equipment"
User = get_user_model()


def _kind(key="laboratory", **flags):
    category, _ = EquipmentCategory.objects.get_or_create(
        key=key, defaults={"name": key.title(), "definition": key, **flags}
    )
    return EquipmentKind.objects.create(category=category, name=f"{key} kind {EquipmentKind.objects.count()}")


@pytest.fixture
def client(db):
    result = APIClient()
    result.force_authenticate(grant_labs_role(User.objects.create_user(username="calibration-coord"), "coord"))
    return result


def _field_errors(response):
    """Field names with errors. Application errors carry an index (``field[0]``, core/common/api/exceptions.py)."""
    return {detail["field"].split("[")[0] for detail in response.data["error"]["details"]}


@pytest.mark.django_db
def test_create_with_an_interval_returns_it_on_every_read(client):
    kind = _kind()
    created = client.post(
        ROOT,
        {
            "kind_id": kind.pk,
            "sku": "CAL-INT-1",
            "name": "Scope",
            "is_calibration_required": True,
            "calibration_interval_months": 12,
        },
        format="json",
    )
    assert created.status_code == 201, created.data
    body = created.data["data"]
    assert (body["is_calibration_required"], body["calibration_interval_months"]) == (True, 12)
    assert body["calibration_status"]["value"] == "needed"
    detail = client.get(f"{ROOT}/{body['id']}")
    assert detail.data["data"]["calibration_interval_months"] == 12
    listed = client.get(ROOT, {"category_id": kind.category_id})
    assert [row["calibration_interval_months"] for row in listed.data["data"]] == [12]


@pytest.mark.django_db
def test_interval_defaults_to_empty(client):
    created = client.post(ROOT, {"kind_id": _kind().pk, "sku": "CAL-INT-2", "name": "Meter"}, format="json")
    assert created.status_code == 201, created.data
    assert created.data["data"]["calibration_interval_months"] is None


@pytest.mark.django_db
def test_update_changes_and_clears_the_interval(client):
    unit = Equipment.objects.create(
        sku="CAL-INT-3", name="Scope", kind=_kind(), calibration_required=True, calibration_interval_months=12
    )
    changed = client.patch(f"{ROOT}/{unit.pk}", {"calibration_interval_months": 24}, format="json")
    assert changed.status_code == 200, changed.data
    assert changed.data["data"]["calibration_interval_months"] == 24
    off = client.patch(
        f"{ROOT}/{unit.pk}",
        {"is_calibration_required": False, "calibration_interval_months": None},
        format="json",
    )
    assert off.status_code == 200, off.data
    unit.refresh_from_db()
    assert (unit.calibration_required, unit.calibration_interval_months) == (False, None)


@pytest.mark.django_db
def test_turning_calibration_off_without_clearing_the_interval_is_refused(client):
    unit = Equipment.objects.create(
        sku="CAL-INT-4", name="Scope", kind=_kind(), calibration_required=True, calibration_interval_months=12
    )
    response = client.patch(f"{ROOT}/{unit.pk}", {"is_calibration_required": False}, format="json")
    assert response.status_code == 422, response.data
    assert "calibration_interval_months" in _field_errors(response)
    unit.refresh_from_db()
    assert (unit.calibration_required, unit.calibration_interval_months) == (True, 12)


@pytest.mark.django_db
@pytest.mark.parametrize("months", [0, 121])
def test_interval_out_of_range_is_refused(client, months):
    response = client.post(
        ROOT,
        {
            "kind_id": _kind().pk,
            "sku": f"CAL-INT-R{months}",
            "name": "Scope",
            "is_calibration_required": True,
            "calibration_interval_months": months,
        },
        format="json",
    )
    assert response.status_code in (400, 422), response.data
    assert "calibration_interval_months" in _field_errors(response)
    assert not Equipment.objects.filter(sku=f"CAL-INT-R{months}").exists()


@pytest.mark.django_db
def test_interval_on_a_category_that_is_not_calibrated_is_refused(client):
    kind = _kind("furniture", calibratable=False)
    response = client.post(
        ROOT,
        {
            "kind_id": kind.pk,
            "sku": "CAL-INT-5",
            "name": "Cabinet",
            "is_calibration_required": True,
            "calibration_interval_months": 12,
        },
        format="json",
    )
    assert response.status_code == 422, response.data
    assert "calibration_required" in _field_errors(response)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("required", "months", "constraint"),
    [
        (False, 12, "equipment_calibration_interval_requires_calibration"),
        (True, 0, "equipment_calibration_interval_range"),
        (True, 121, "equipment_calibration_interval_range"),
    ],
)
def test_database_refuses_an_invalid_interval(required, months, constraint):
    """The check constraints are the guard; writes that skip the application still cannot store it."""
    kind = _kind()
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        Equipment.objects.bulk_create(
            [
                Equipment(
                    sku="CAL-INT-DB",
                    name="Scope",
                    kind=kind,
                    calibration_required=required,
                    calibration_interval_months=months,
                )
            ]
        )
    assert getattr(getattr(error.value.__cause__, "diag", None), "constraint_name", None) == constraint
