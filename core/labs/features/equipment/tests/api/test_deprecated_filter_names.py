"""A-11: the old relation filter names keep working for one release, marked deprecated (CMP-3, VER-3)."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from core.labs.features.equipment.api.deprecated_query import DEPRECATION, SUNSET
from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import Equipment, EquipmentCategory, EquipmentKind

ROOT = "/api/labs/equipment"


@pytest.fixture
def client(db):
    result = APIClient()
    result.force_authenticate(grant_labs_role(get_user_model().objects.create_user(username="old-names"), "coord"))
    return result


@pytest.fixture
def kinds(db):
    display, _ = EquipmentCategory.objects.get_or_create(
        key="display", defaults={"name": "Display", "definition": "d"}
    )
    sample, _ = EquipmentCategory.objects.get_or_create(key="sample", defaults={"name": "Sample", "definition": "s"})
    monitor = EquipmentKind.objects.create(name="Old name monitor", category=display)
    probe = EquipmentKind.objects.create(name="Old name probe", category=sample)
    Equipment.objects.create(sku="OLD-NAME-1", name="Monitor", kind=monitor)
    Equipment.objects.create(sku="OLD-NAME-2", name="Probe", kind=probe)
    return monitor, probe


def _skus(response):
    return {row["sku"] for row in response.data["data"]}


@pytest.mark.django_db
def test_old_filter_name_is_accepted_and_marked_deprecated(client, kinds):
    monitor, _ = kinds
    new = client.get(ROOT, {"category_id": monitor.category_id})
    old = client.get(ROOT, {"category": monitor.category_id})
    assert new.status_code == 200 and old.status_code == 200, old.data
    assert _skus(old) == _skus(new) == {"OLD-NAME-1"}
    assert old["Deprecation"] == DEPRECATION and old["Sunset"] == SUNSET
    assert "Deprecation" not in new and "Sunset" not in new


@pytest.mark.django_db
def test_old_kind_name_and_dimension_value_work_on_facets(client, kinds):
    monitor, _ = kinds
    old = client.get(f"{ROOT}/facets", {"dimension": "kind", "category": monitor.category_id})
    new = client.get(f"{ROOT}/facets", {"dimension": "kind_id", "category_id": monitor.category_id})
    assert old.status_code == 200 and new.status_code == 200, old.data
    assert old.data["data"] == new.data["data"]
    assert old["Deprecation"] == DEPRECATION


@pytest.mark.django_db
def test_old_category_name_works_on_status_summary_and_reference_data(client, kinds):
    monitor, _ = kinds
    for path in ("status-summary", "reference-data"):
        old = client.get(f"{ROOT}/{path}", {"category": monitor.category_id})
        new = client.get(f"{ROOT}/{path}", {"category_id": monitor.category_id})
        assert old.status_code == 200 and old.data == new.data, (path, old.data)
        assert old["Sunset"] == SUNSET


@pytest.mark.django_db
def test_both_spellings_of_one_filter_are_refused(client, kinds):
    monitor, _ = kinds
    response = client.get(ROOT, {"category": monitor.category_id, "category_id": monitor.category_id})
    assert response.status_code == 400
    assert [detail["field"] for detail in response.data["error"]["details"]] == ["category"]
