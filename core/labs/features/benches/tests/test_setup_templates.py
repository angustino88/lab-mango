"""Bench setup templates: CRUD and the inventory check (GET /api/labs/bench-setup-templates/...)."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.equipment.application import (
    ChangeConditionInput,
    PlaceEquipmentInput,
    ReserveEquipmentBatchInput,
    change_condition,
    place_equipment,
    reserve_equipment_batch,
)
from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import (
    Bench,
    BenchSetupTemplate,
    BenchSetupTemplateItem,
    EquipmentCategory,
    EquipmentKind,
    EquipmentManufacturer,
    EquipmentProductModel,
    EquipmentType,
    Room,
    Station,
)
from tests.factories import create_computing_equipment

User = get_user_model()
ROOT = "/api/labs/bench-setup-templates"


@pytest.fixture
def coordinator(db):
    client = APIClient()
    client.force_authenticate(grant_labs_role(User.objects.create_user(username="tpl-coord"), "coord"))
    return client


@pytest.fixture
def ref(db):
    category, _ = EquipmentCategory.objects.get_or_create(
        key="computing", defaults={"name": "Computing", "definition": "Computing", "active": True}
    )
    scope = EquipmentKind.objects.create(category=category, name="Oscilloscope")
    psu = EquipmentKind.objects.create(category=category, name="Power supply")
    scope_type = EquipmentType.objects.create(kind=scope, name="Mixed signal")
    keysight = EquipmentManufacturer.objects.create(name="Keysight")
    keysight.categories.add(category)
    model = EquipmentProductModel.objects.create(manufacturer=keysight, equipment_type=scope_type, name="DSOX1204G")
    return {"category": category, "scope": scope, "psu": psu, "keysight": keysight, "model": model, "type": scope_type}


@pytest.fixture
def site(db):
    room = Room.objects.create(sku="TPL-R1", name="Room 1")
    station = Station.objects.create(sku="TPL-S1", name="Station 1", room=room)
    bench = Bench.objects.create(sku="TPL-B1", name="Bench 1", setup_location=station)
    return {"room": room, "station": station, "bench": bench}


def unit(kind, name, **values):
    return create_computing_equipment(sku=f"TPL-{name}", name=name, kind=kind, **values)


def rest(equipment, **target):
    place_equipment(PlaceEquipmentInput(equipment_id=equipment.pk, **target), actor=None)


def template_body(ref, **extra):
    return {
        "name": "RF conducted test",
        "description": "Scope and two supplies",
        "items": [
            {"quantity": 1, "product_model_id": ref["model"].pk},
            {"quantity": 1, "kind_id": ref["scope"].pk, "label": "Any oscilloscope"},
            {"quantity": 2, "kind_id": ref["psu"].pk},
        ],
        **extra,
    }


# CRUD ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_create_read_replace_delete(coordinator, ref):
    created = coordinator.post(ROOT, template_body(ref), format="json")
    assert created.status_code == 201, created.data
    body = created.data["data"]
    template_id = body["id"]
    assert [i["quantity"] for i in body["items"]] == [1, 1, 2]
    assert body["items"][0]["criteria"] == "DSOX1204G"
    assert body["items"][0]["product_model"]["name"] == "DSOX1204G"
    assert body["items"][1]["criteria"] == "Any oscilloscope"

    listed = coordinator.get(ROOT, {"q": "conducted"})
    assert listed.status_code == 200 and [t["id"] for t in listed.data["data"]] == [template_id]

    replaced = coordinator.put(
        f"{ROOT}/{template_id}",
        {"name": "RF conducted test", "items": [{"quantity": 3, "kind_id": ref["psu"].pk, "is_optional": True}]},
        format="json",
    )
    assert replaced.status_code == 200, replaced.data
    assert [(i["quantity"], i["is_optional"]) for i in replaced.data["data"]["items"]] == [(3, True)]
    assert BenchSetupTemplateItem.objects.filter(template_id=template_id).count() == 1

    assert coordinator.delete(f"{ROOT}/{template_id}").status_code == 204
    assert coordinator.get(f"{ROOT}/{template_id}").status_code == 404
    assert not BenchSetupTemplateItem.objects.filter(template_id=template_id).exists()


@pytest.mark.django_db
def test_duplicate_name_is_a_conflict(coordinator, ref):
    assert coordinator.post(ROOT, template_body(ref), format="json").status_code == 201
    again = coordinator.post(ROOT, template_body(ref), format="json")
    assert again.status_code == 409, again.data
    assert BenchSetupTemplate.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"quantity": 1}],
        [{"quantity": 0, "kind_id": 1}],
        [{"quantity": 51, "kind_id": 1}],
        [{"quantity": 1, "kind_id": 999999}],
    ],
)
def test_invalid_lines_are_refused(coordinator, ref, items):
    response = coordinator.post(ROOT, {"name": "Bad", "items": items}, format="json")
    assert response.status_code in (400, 422), response.data
    assert not BenchSetupTemplate.objects.exists()


@pytest.mark.django_db
def test_database_refuses_a_line_without_criteria(ref):
    template = BenchSetupTemplate.objects.create(name="Raw")
    with pytest.raises(IntegrityError), transaction.atomic():
        BenchSetupTemplateItem.objects.create(template=template, quantity=1)


@pytest.mark.django_db
def test_lab_member_cannot_read_templates(ref):
    client = APIClient()
    client.force_authenticate(grant_labs_role(User.objects.create_user(username="tpl-member"), "member"))
    assert client.get(ROOT).status_code == 403


# Check -----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_check_counts_bench_units_allocates_and_reports_shortfall(coordinator, ref, site):
    template_id = coordinator.post(ROOT, template_body(ref), format="json").data["data"]["id"]
    # The Keysight scope is the only DSOX1204G; it must go to the product-model line, not "any scope".
    keysight = unit(ref["scope"], "Keysight scope", manufacturer=ref["keysight"], product_model=ref["model"])
    rest(keysight, room_id=site["room"].pk)
    rest(unit(ref["scope"], "Other scope"), station_id=site["station"].pk)
    rest(unit(ref["psu"], "PSU on bench"), bench_id=site["bench"].pk)
    broken_psu = unit(ref["psu"], "PSU broken")
    change_condition(
        ChangeConditionInput(
            equipment_id=broken_psu.pk, condition="out_of_service", reason="Test.", downtime_reason="fault"
        ),
        actor=None,
    )

    response = coordinator.get(f"{ROOT}/{template_id}/check", {"bench_id": site["bench"].pk})
    assert response.status_code == 200, response.data
    data = response.data["data"]
    assert data["bench"]["name"] == "Bench 1"
    assert data["is_ready"] is False
    model_line, any_scope, psu = data["lines"]

    assert model_line["status"] == "available"
    assert [u["name"] for u in model_line["ready"]] == ["Keysight scope"]
    assert model_line["ready"][0]["proximity"]["value"] == "same_room"

    assert any_scope["status"] == "available"
    assert [u["name"] for u in any_scope["ready"]] == ["Other scope"]
    assert any_scope["ready"][0]["proximity"]["value"] == "same_station"
    assert any_scope["ready_count"] == 2  # both scopes match; each is suggested once

    assert psu["status"] == "short"
    assert psu["missing"] == 1
    assert [u["name"] for u in psu["on_bench"]] == ["PSU on bench"]
    assert psu["ready"] == []
    assert psu["with_problems_count"] == 1
    assert psu["with_problems"][0]["warnings"][0]["code"] == "broken"


@pytest.mark.django_db
def test_check_without_bench_and_optional_lines(coordinator, ref):
    body = {
        "name": "Bring-up",
        "items": [
            {"quantity": 1, "kind_id": ref["scope"].pk},
            {"quantity": 1, "kind_id": ref["psu"].pk, "is_optional": True},
        ],
    }
    template_id = coordinator.post(ROOT, body, format="json").data["data"]["id"]
    reserved = unit(ref["scope"], "Reserved scope")
    starts = timezone.now() + timedelta(days=1)
    reserve_equipment_batch(
        ReserveEquipmentBatchInput(
            equipment_ids=(reserved.pk,), starts_at=starts, ends_at=starts + timedelta(days=1), borrower_name="Z"
        ),
        actor=None,
    )
    unit(ref["scope"], "Free scope")

    data = coordinator.get(f"{ROOT}/{template_id}/check").data["data"]
    assert data["bench"] is None
    scope, psu = data["lines"]
    assert scope["status"] == "available"
    assert [u["name"] for u in scope["ready"]] == ["Free scope"]
    assert [u["name"] for u in scope["with_problems"]] == ["Reserved scope"]
    assert psu["status"] == "short"
    # The optional line is short, but the set-up can still be done.
    assert data["is_ready"] is True


@pytest.mark.django_db
def test_check_query_count_does_not_grow_with_inventory(coordinator, ref, site):
    template_id = coordinator.post(ROOT, template_body(ref), format="json").data["data"]["id"]
    url = f"{ROOT}/{template_id}/check"
    coordinator.get(url, {"bench_id": site["bench"].pk})
    for index in range(2):
        unit(ref["psu"], f"Few {index}")
    with CaptureQueriesContext(connection) as few:
        assert coordinator.get(url, {"bench_id": site["bench"].pk}).status_code == 200
    for index in range(15):
        rest(unit(ref["psu"], f"Many {index}"), room_id=site["room"].pk)
    with CaptureQueriesContext(connection) as many:
        assert coordinator.get(url, {"bench_id": site["bench"].pk}).status_code == 200
    assert len(many.captured_queries) == len(few.captured_queries)


@pytest.mark.django_db
def test_check_unknown_template_or_bench_is_404(coordinator, ref):
    assert coordinator.get(f"{ROOT}/999999/check").status_code == 404
    template_id = coordinator.post(ROOT, template_body(ref), format="json").data["data"]["id"]
    assert coordinator.get(f"{ROOT}/{template_id}/check", {"bench_id": 999999}).status_code == 404
