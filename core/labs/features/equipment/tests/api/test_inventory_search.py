"""Inventory search matches whole numbers and every word, through the list and facets endpoints."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from core.labs.features.equipment.queries.equipment import list_equipment
from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import Equipment, EquipmentCategory, EquipmentKind, EquipmentManufacturer

BASE = "/api/labs/equipment"


@pytest.fixture
def furniture(db):
    actor = get_user_model().objects.create_user(username="search_actor", email="search@example.invalid")
    grant_labs_role(actor, "coord")
    client = APIClient()
    client.force_authenticate(actor)
    category = EquipmentCategory.objects.create(name="Search furniture", key="search-furniture", definition="Test")
    kind = EquipmentKind.objects.create(name="Furniture ESD Heavy Workbench", category=category)
    maker = EquipmentManufacturer.objects.create(name="Treston Labs 080")
    skus = ["EQ-FRN-001", "EQ-FRN-01", "EQ-FRN-010", "EQ-FRN-011", "EQ-FRN-019", "EQ-FRN-100", "EQ-FRN-101"]
    for sku in skus:
        number = sku.rsplit("-", 1)[1]
        padded = f"0{number}" if len(number) == 3 else number
        Equipment.objects.create(
            sku=sku,
            name=f"Furniture Unit {sku[-3:]}",
            kind=kind,
            manufacturer=maker,
            # Zero-padded serials: "SN-0010" contains "001", which the old substring search matched.
            serial_number=f"SN-{padded}",
            log_label=f"PC-{padded}",
        )
    return client, category


def _skus(response):
    assert response.status_code == 200, response.content
    return sorted(item["sku"] for item in response.data["data"])


@pytest.mark.parametrize(
    "q,expected",
    [
        # A code may continue into longer numbers, but never starts mid-number.
        ("EQ-FRN-01", ["EQ-FRN-01", "EQ-FRN-010", "EQ-FRN-011", "EQ-FRN-019"]),
        ("eq-frn-010", ["EQ-FRN-010"]),
        ("EQ-FRN-10", ["EQ-FRN-100", "EQ-FRN-101"]),
        # Letters still match as substrings, so a code prefix lists the family.
        ("EQ-FRN", ["EQ-FRN-001", "EQ-FRN-01", "EQ-FRN-010", "EQ-FRN-011", "EQ-FRN-019", "EQ-FRN-100", "EQ-FRN-101"]),
        # Every word must match some field, in any order.
        ("unit 011 furniture", ["EQ-FRN-011"]),
        ("workbench 100", ["EQ-FRN-100"]),
        ('"Unit 10"', ["EQ-FRN-100", "EQ-FRN-101"]),
        ("treston 101", ["EQ-FRN-101"]),
        ("nothing-like-this", []),
        # A number never matches inside a longer number in any searched field (SKU, serial, label, ...).
        ("001", ["EQ-FRN-001"]),
        ("0001", ["EQ-FRN-001"]),
        ("0010", ["EQ-FRN-010"]),
        ("10", []),
    ],
)
def test_category_list_search(furniture, q, expected):
    client, category = furniture
    response = client.get(BASE, {"category_id": category.pk, "q": q, "page_size": 50})
    assert _skus(response) == expected


def test_facets_use_the_same_search(furniture):
    client, category = furniture
    facets = client.get(f"{BASE}/facets", {"dimension": "category_id", "category_id": category.pk, "q": "EQ-FRN-01"})
    assert facets.status_code == 200, facets.content
    assert [bucket["equipment_count"] for bucket in facets.data["data"]] == [4]


def test_selector_search_uses_the_same_rules(furniture):
    assert list(list_equipment(search="EQ-FRN-01").values_list("sku", flat=True)) == [
        "EQ-FRN-01",
        "EQ-FRN-010",
        "EQ-FRN-011",
        "EQ-FRN-019",
    ]
    assert sorted(list_equipment(search="furniture 019").values_list("sku", flat=True)) == ["EQ-FRN-019"]
