"""Bench setup templates: CRUD and the inventory check (GET /api/labs/bench-setup-templates/...)."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.common.cache import get_namespace_version
from core.common.db.transactions import constraint_name
from core.labs.cache_invalidation import BENCHES_CACHE_NS
from core.labs.features.benches.api.serializers import BenchUpdateSerializer
from core.labs.features.benches.application.setup_templates import delete_setup_template
from core.labs.features.equipment.application import (
    ChangeConditionInput,
    PlaceEquipmentInput,
    ReserveEquipmentBatchInput,
    change_condition,
    place_equipment,
    reserve_equipment_batch,
)
from core.labs.features.equipment.application.connections import (
    ConnectEquipmentInput,
    connect_equipment,
    disconnect_equipment,
)
from core.labs.features.equipment.tests.application.test_connections import _in_thread, _wait_until_blocked
from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import (
    Bench,
    BenchSetupTemplate,
    BenchSetupTemplateConnection,
    BenchSetupTemplateItem,
    EquipmentCategory,
    EquipmentKind,
    EquipmentManufacturer,
    EquipmentProductModel,
    EquipmentType,
    Room,
    Station,
)
from core.labs.models.resource.equipment.connection import EquipmentConnectionType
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


# Connections -----------------------------------------------------------------------------------------


def connect(source, target, connection_type="power"):
    return connect_equipment(
        ConnectEquipmentInput(source_id=source.pk, target_id=target.pk, connection_type=connection_type), actor=None
    )


def wired_body(ref, **extra):
    """A supply feeds each scope; the scope line comes first."""
    return {
        "name": "Powered scope",
        "items": [{"kind_id": ref["scope"].pk}, {"kind_id": ref["psu"].pk}],
        "connections": [{"source_position": 1, "target_position": 0, "connection_type": "power"}],
        **extra,
    }


def lines_of(data):
    return [
        (row["source_position"], row["target_position"], row["connection_type"]["value"], row["is_optional"])
        for row in data["connections"]
    ]


@pytest.mark.django_db
def test_template_connections_are_saved_and_replaced(coordinator, ref):
    created = coordinator.post(ROOT, wired_body(ref), format="json")
    assert created.status_code == 201, created.data
    assert lines_of(created.data["data"]) == [(1, 0, "power", False)]
    url = f"{ROOT}/{created.data['data']['id']}"
    replaced = coordinator.put(
        url,
        wired_body(
            ref,
            connections=[
                {"source_position": 0, "target_position": 1, "connection_type": "measurement", "is_optional": True}
            ],
        ),
        format="json",
    )
    assert lines_of(replaced.data["data"]) == [(0, 1, "measurement", True)]
    cleared = coordinator.put(url, wired_body(ref, connections=[]), format="json")
    assert lines_of(cleared.data["data"]) == []
    assert not BenchSetupTemplateConnection.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"target_position": 1}, "connections[0]"),
        ({"target_position": 5}, "connections[0].target_position"),
        ({"connection_type": "telepathy"}, "connections.0.connection_type"),
        ({"colour": "red"}, "connections.0.colour"),
    ],
)
def test_template_connection_must_make_sense(coordinator, ref, change, field):
    row = {"source_position": 1, "target_position": 0, "connection_type": "power", **change}
    response = coordinator.post(ROOT, wired_body(ref, connections=[row]), format="json")
    assert response.status_code == 422, response.data
    assert [detail["field"] for detail in response.data["error"]["details"]] == [field]
    assert not BenchSetupTemplate.objects.exists()


@pytest.mark.django_db
def test_the_same_template_connection_twice_is_refused(coordinator, ref):
    row = {"source_position": 1, "target_position": 0, "connection_type": "power"}
    response = coordinator.post(ROOT, wired_body(ref, connections=[row, row]), format="json")
    assert response.status_code == 422, response.data


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"same_line": True}, "bench_setup_connection_two_lines"),
        ({"connection_type": "telepathy"}, "bench_setup_connection_type_valid"),
        ({}, "bench_setup_connection_unique"),
    ],
)
def test_database_refuses_impossible_template_connections(coordinator, ref, changes, constraint):
    coordinator.post(ROOT, wired_body(ref), format="json")
    row = BenchSetupTemplateConnection.objects.get()
    target = row.source_item if changes.pop("same_line", False) else row.target_item
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        BenchSetupTemplateConnection.objects.create(
            **{"source_item": row.source_item, "target_item": target, "connection_type": "power", **changes}
        )
    assert constraint_name(error.value) == constraint


@pytest.mark.django_db
def test_a_client_that_does_not_know_connections_keeps_them(coordinator, ref):
    url = f"{ROOT}/{coordinator.post(ROOT, wired_body(ref), format='json').data['data']['id']}"
    body = wired_body(ref)
    del body["connections"]
    # Reordered, another quantity, and a line added: the two connected lines are still recognisable.
    body["items"] = [
        {"manufacturer_id": ref["keysight"].pk},
        {"kind_id": ref["psu"].pk, "quantity": 2},
        {"kind_id": ref["scope"].pk, "label": "Any scope"},
    ]
    kept = coordinator.put(url, body, format="json")
    assert kept.status_code == 200, kept.data
    assert lines_of(kept.data["data"]) == [(1, 2, "power", False)]


@pytest.mark.django_db
@pytest.mark.parametrize("lines", ["removed", "ambiguous"])
def test_a_save_that_would_lose_connections_silently_is_refused(coordinator, ref, lines):
    url = f"{ROOT}/{coordinator.post(ROOT, wired_body(ref), format='json').data['data']['id']}"
    body = wired_body(ref)
    del body["connections"]
    scope = {"kind_id": ref["scope"].pk}
    body["items"] = [scope] if lines == "removed" else [scope, scope, {"kind_id": ref["psu"].pk}]
    refused = coordinator.put(url, body, format="json")
    assert refused.status_code == 422, refused.data
    assert [detail["field"] for detail in refused.data["error"]["details"]] == ["connections"]
    assert lines_of(coordinator.get(url).data["data"]) == [(1, 0, "power", False)]


@pytest.fixture
def wired_check(coordinator, ref, site):
    def check(**extra):
        response = coordinator.post(ROOT, wired_body(ref, **extra), format="json")
        assert response.status_code == 201, response.data
        url = f"{ROOT}/{response.data['data']['id']}/check"
        answer = coordinator.get(url, {"bench_id": site["bench"].pk})
        assert answer.status_code == 200, answer.data
        return answer.data["data"]

    return check


def statuses(data):
    return [row["status"]["value"] for row in data["connections"]]


@pytest.mark.django_db
def test_check_reports_a_missing_and_a_present_connection(ref, site, wired_check):
    scope, psu = unit(ref["scope"], "Scope"), unit(ref["psu"], "PSU")
    for equipment in (scope, psu):
        rest(equipment, bench_id=site["bench"].pk)
    before = wired_check(name="Before")
    assert (statuses(before), before["is_connected"], before["is_ready"]) == (["missing"], False, True)
    assert [row["name"] for row in before["connections"][0]["units_without"]] == ["Scope"]

    connect(psu, scope, "usb")  # another type does not count
    assert statuses(wired_check(name="USB")) == ["missing"]
    connect(psu, scope)
    after = wired_check(name="After")
    assert (statuses(after), after["is_connected"]) == (["present"], True)
    assert after["connections"][0]["units_without"] == []


@pytest.mark.django_db
def test_a_template_and_its_check_know_every_connection_type(ref, site, wired_check):
    scope, psu = unit(ref["scope"], "Scope"), unit(ref["psu"], "PSU")
    for equipment in (scope, psu):
        rest(equipment, bench_id=site["bench"].pk)
    for value in EquipmentConnectionType.values:
        connect(psu, scope, value)
    rows = [
        {"source_position": 1, "target_position": 0, "connection_type": value}
        for value in EquipmentConnectionType.values
    ]
    data = wired_check(connections=rows)
    types = [row["connection"]["connection_type"] for row in data["connections"]]
    assert {row["value"]: row["label"] for row in types} == {
        value: str(label) for value, label in EquipmentConnectionType.choices
    }
    assert set(statuses(data)) == {"present"}


@pytest.mark.django_db
def test_check_counts_a_shared_supply_that_stands_elsewhere(ref, site, wired_check):
    other = Bench.objects.create(sku="TPL-B2", name="Bench 2")
    scope, psu = unit(ref["scope"], "Scope"), unit(ref["psu"], "Shared PSU")
    rest(scope, bench_id=site["bench"].pk)
    rest(psu, bench_id=other.pk)
    alone = wired_check(name="Alone")
    assert (alone["is_ready"], statuses(alone)) == (False, ["missing"])
    connect(psu, scope)
    shared = wired_check(name="Shared")
    supply = shared["lines"][1]
    assert (supply["status"], supply["on_bench"], supply["missing"]) == ("on_bench", [], 0)
    assert [row["name"] for row in supply["connected"]] == ["Shared PSU"]
    assert (shared["is_ready"], shared["is_connected"], statuses(shared)) == (True, True, ["present"])


@pytest.mark.django_db
def test_check_needs_the_connection_for_every_unit_of_the_line(ref, site, wired_check):
    psu = unit(ref["psu"], "PSU")
    scopes = [unit(ref["scope"], f"Scope {n}") for n in (1, 2)]
    for equipment in (psu, *scopes):
        rest(equipment, bench_id=site["bench"].pk)
    connect(psu, scopes[0])
    data = wired_check(items=[{"kind_id": ref["scope"].pk, "quantity": 2}, {"kind_id": ref["psu"].pk}])
    assert statuses(data) == ["missing"]
    assert [row["name"] for row in data["connections"][0]["units_without"]] == ["Scope 2"]


@pytest.mark.django_db
def test_a_chain_through_a_shared_unit_elsewhere_counts(ref, site, wired_check):
    """The shared scope is fed on the other bench, and sends data to a unit here."""
    other = Bench.objects.create(sku="TPL-B2", name="Bench 2")
    scope, far_psu = unit(ref["scope"], "Shared scope"), unit(ref["psu"], "Far PSU")
    near = unit(EquipmentKind.objects.create(category=ref["category"], name="Frame"), "Near frame")
    for equipment in (scope, far_psu):
        rest(equipment, bench_id=other.pk)
    rest(near, bench_id=site["bench"].pk)
    connect(scope, near, "measurement")
    unfed = wired_check(name="Unfed")
    assert (statuses(unfed), unfed["is_ready"]) == (["missing"], False)
    connect(far_psu, scope)
    data = wired_check(name="Fed")
    assert [[row["name"] for row in line["connected"]] for line in data["lines"]] == [["Shared scope"], ["Far PSU"]]
    assert (statuses(data), data["is_ready"], data["is_connected"]) == (["present"], True, True)


@pytest.mark.django_db
def test_a_unit_this_bench_feeds_elsewhere_does_not_complete_it(ref, site, wired_check):
    """One scope, fed from here but standing on the other bench, must not complete two benches."""
    other = Bench.objects.create(sku="TPL-B2", name="Bench 2")
    scope, psu = unit(ref["scope"], "Far scope"), unit(ref["psu"], "PSU")
    rest(scope, bench_id=other.pk)
    rest(psu, bench_id=site["bench"].pk)
    connect(psu, scope)
    data = wired_check()
    assert (data["lines"][0]["connected"], data["is_ready"], data["is_connected"]) == ([], False, False)
    assert statuses(data) == ["not_checked"]


@pytest.mark.django_db
def test_the_connected_one_of_two_units_that_fit_is_meant(ref, site, wired_check):
    psu, spare, used = unit(ref["psu"], "PSU"), unit(ref["scope"], "A spare"), unit(ref["scope"], "B in use")
    for equipment in (psu, spare, used):
        rest(equipment, bench_id=site["bench"].pk)
    connect(psu, used)
    data = wired_check()
    assert [row["name"] for row in data["lines"][0]["on_bench"]] == ["B in use"]
    assert statuses(data) == ["present"]


@pytest.mark.django_db
def test_a_shared_unit_in_use_is_not_offered_again(ref, site, wired_check):
    scope, psu = unit(ref["scope"], "Scope"), unit(ref["psu"], "Shared PSU")
    rest(scope, bench_id=site["bench"].pk)
    rest(psu, room_id=site["room"].pk)
    assert wired_check(name="Before")["lines"][1]["ready_count"] == 1
    connect(psu, scope)
    line = wired_check(name="After")["lines"][1]
    assert ([row["name"] for row in line["connected"]], line["ready_count"], line["with_problems"]) == (
        ["Shared PSU"],
        0,
        [],
    )


@pytest.mark.django_db
def test_optional_and_unfilled_connections(ref, site, wired_check):
    rest(unit(ref["psu"], "PSU"), bench_id=site["bench"].pk)
    row = {"source_position": 1, "target_position": 0, "connection_type": "power"}
    needed = wired_check(name="Scope needed")
    assert (statuses(needed), needed["is_connected"]) == (["not_checked"], False)
    optional_line = wired_check(
        name="Scope optional",
        items=[{"kind_id": ref["scope"].pk, "is_optional": True}, {"kind_id": ref["psu"].pk}],
    )
    assert (statuses(optional_line), optional_line["is_connected"]) == (["not_checked"], True)
    rest(unit(ref["scope"], "Scope"), bench_id=site["bench"].pk)
    optional = wired_check(name="Lead optional", connections=[{**row, "is_optional": True}])
    assert (statuses(optional), optional["is_connected"]) == (["missing"], True)


@pytest.mark.django_db
def test_check_without_a_bench_checks_no_connection(coordinator, ref):
    template_id = coordinator.post(ROOT, wired_body(ref), format="json").data["data"]["id"]
    data = coordinator.get(f"{ROOT}/{template_id}/check").data["data"]
    assert (statuses(data), data["is_connected"]) == (["not_checked"], None)


@pytest.mark.django_db
def test_connection_check_query_count_does_not_grow(coordinator, ref, site):
    template_id = coordinator.post(ROOT, wired_body(ref), format="json").data["data"]["id"]
    url = f"{ROOT}/{template_id}/check"

    def add(prefix, count):
        for index in range(count):
            scope, psu = unit(ref["scope"], f"{prefix} S{index}"), unit(ref["psu"], f"{prefix} P{index}")
            rest(scope, bench_id=site["bench"].pk)
            rest(psu, station_id=site["station"].pk)
            connect(psu, scope)

    def count():
        with CaptureQueriesContext(connection) as captured:
            assert coordinator.get(url, {"bench_id": site["bench"].pk}).status_code == 200
        return len(captured.captured_queries)

    add("Few", 1)
    count()
    few = count()
    add("Many", 10)
    assert count() == few


# The template a bench follows ------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_bench_follows_a_template(coordinator, ref, site):
    template_id = coordinator.post(ROOT, wired_body(ref), format="json").data["data"]["id"]
    url = f"/api/labs/benches/{site['bench'].pk}"
    assert coordinator.get(url).data["data"]["setup_template"] is None
    saved = coordinator.patch(url, {"setup_template_id": template_id}, format="json")
    assert saved.status_code == 200, saved.data
    assert saved.data["data"]["setup_template"] == {"id": template_id, "name": "Powered scope"}

    # A template may still be deleted; its benches then follow none.
    assert coordinator.delete(f"{ROOT}/{template_id}").status_code == 204
    assert coordinator.get(url).data["data"]["setup_template"] is None


@pytest.mark.django_db
def test_a_bench_only_starts_to_follow_an_active_template(coordinator, ref, site):
    url = f"/api/labs/benches/{site['bench'].pk}"
    unknown = coordinator.patch(url, {"setup_template_id": 999999}, format="json")
    assert unknown.status_code == 422, unknown.data
    template = BenchSetupTemplate.objects.create(name="Old", is_active=False)
    refused = coordinator.patch(url, {"setup_template_id": template.pk}, format="json")
    assert refused.status_code == 422, refused.data
    Bench.objects.filter(pk=site["bench"].pk).update(setup_template=template)
    kept = coordinator.patch(url, {"setup_template_id": template.pk, "description": "x"}, format="json")
    assert kept.status_code == 200, kept.data


@pytest.mark.django_db(transaction=True)
def test_a_bench_that_waited_for_a_deleted_template_is_refused(ref, site):
    template = BenchSetupTemplate.objects.create(name="Going")
    actor = grant_labs_role(User.objects.create_user(username="tpl-coord"), "coord")

    def follow():
        client = APIClient()
        client.force_authenticate(actor)
        url = f"/api/labs/benches/{site['bench'].pk}"
        return client.patch(url, {"setup_template_id": template.pk}, format="json")

    with transaction.atomic():
        delete_setup_template(template_id=template.pk, actor=None)
        thread, outcome = _in_thread(follow)
        _wait_until_blocked()
    thread.join()
    assert outcome[0].status_code == 422, outcome


def test_replacing_a_bench_without_the_template_field_does_not_clear_it():
    """A client that does not know the field sends a PUT without it."""
    serializer = BenchUpdateSerializer(data={"sku": "TPL-B1", "name": "Bench 1"})
    assert serializer.is_valid(), serializer.errors
    assert "setup_template_id" not in serializer.validated_data
    assert serializer.validated_data["bench_group_id"] is None


# QA: rules that no test above would notice when broken ------------------------------------------------


@pytest.mark.django_db
def test_a_template_has_at_most_40_connections(coordinator, ref):
    items = [{"kind_id": ref["scope"].pk}, {"kind_id": ref["psu"].pk}, {"category_id": ref["category"].pk}]
    rows = [
        {"source_position": source, "target_position": target, "connection_type": connection_type}
        for connection_type in EquipmentConnectionType.values
        for source in range(3)
        for target in range(3)
        if source != target
    ]
    refused = coordinator.post(ROOT, wired_body(ref, items=items, connections=rows[:41]), format="json")
    assert refused.status_code == 422, refused.data
    assert not BenchSetupTemplate.objects.exists()
    accepted = coordinator.post(ROOT, wired_body(ref, items=items, connections=rows[:40]), format="json")
    assert accepted.status_code == 201, accepted.data
    assert len(accepted.data["data"]["connections"]) == 40


@pytest.mark.django_db
def test_kept_connections_keep_their_type_and_flag_and_follow_the_label(coordinator, ref):
    scope = {"kind_id": ref["scope"].pk}
    body = wired_body(
        ref,
        items=[{**scope, "label": "Left"}, {**scope, "label": "Right"}, {"kind_id": ref["psu"].pk}],
        connections=[
            {"source_position": 0, "target_position": 1, "connection_type": "measurement", "is_optional": True}
        ],
    )
    url = f"{ROOT}/{coordinator.post(ROOT, body, format='json').data['data']['id']}"
    del body["connections"]
    body["items"].reverse()
    kept = coordinator.put(url, body, format="json")
    assert kept.status_code == 200, kept.data
    assert lines_of(kept.data["data"]) == [(2, 1, "measurement", True)]


@pytest.mark.django_db
def test_check_ignores_ended_connections_and_the_wrong_kind_of_source(ref, site, wired_check):
    other = Bench.objects.create(sku="TPL-B2", name="Bench 2")
    scope, psu, far_scope = unit(ref["scope"], "Scope"), unit(ref["psu"], "PSU"), unit(ref["scope"], "Far scope")
    rest(scope, bench_id=site["bench"].pk)
    for equipment in (psu, far_scope):
        rest(equipment, bench_id=other.pk)
    connect(far_scope, scope)  # a scope feeds the scope: not the supply the template asks for
    disconnect_equipment(connect(psu, scope).pk, actor=None)
    data = wired_check()
    assert (statuses(data), data["is_connected"]) == (["missing"], False)
    assert data["lines"][1]["connected"] == []


@pytest.mark.django_db
def test_a_new_bench_can_follow_a_template_and_stop(coordinator, ref):
    template_id = coordinator.post(ROOT, wired_body(ref), format="json").data["data"]["id"]
    created = coordinator.post(
        "/api/labs/benches", {"sku": "TPL-B9", "name": "Bench 9", "setup_template_id": template_id}, format="json"
    )
    assert created.status_code == 201, created.data
    assert created.data["data"]["setup_template"]["id"] == template_id
    url = f"/api/labs/benches/{created.data['data']['id']}"
    unrelated = coordinator.patch(url, {"description": "x"}, format="json")
    assert unrelated.data["data"]["setup_template"]["id"] == template_id
    stopped = coordinator.patch(url, {"setup_template_id": None}, format="json")
    assert stopped.status_code == 200, stopped.data
    assert stopped.data["data"]["setup_template"] is None


@pytest.mark.django_db
def test_bench_list_query_count_does_not_grow_with_templates(coordinator):
    def count(number):
        Bench.objects.create(
            sku=f"TPL-Q{number}",
            name=f"Q{number}",
            setup_template=BenchSetupTemplate.objects.create(name=f"T{number}"),
        )
        with CaptureQueriesContext(connection) as captured:
            assert coordinator.get("/api/labs/benches").status_code == 200
        return len(captured.captured_queries)

    count(0)
    one = count(1)
    count(2)
    assert count(3) == one


@pytest.mark.django_db
def test_renaming_a_template_refreshes_the_cached_bench_list(django_capture_on_commit_callbacks):
    """The cached list of benches shows the template's name."""
    with django_capture_on_commit_callbacks(execute=True):
        template = BenchSetupTemplate.objects.create(name="Before")
    before = get_namespace_version(BENCHES_CACHE_NS)
    with django_capture_on_commit_callbacks(execute=True):
        template.name = "After"
        template.save()
    assert get_namespace_version(BENCHES_CACHE_NS) != before


@pytest.mark.django_db
def test_a_shared_unit_counts_for_one_line_only(ref, site, wired_check):
    other = Bench.objects.create(sku="TPL-B2", name="Bench 2")
    scope, *supplies = unit(ref["scope"], "Scope"), unit(ref["psu"], "PSU 1"), unit(ref["psu"], "PSU 2")
    rest(scope, bench_id=site["bench"].pk)
    psu = {"kind_id": ref["psu"].pk}
    items = [{"kind_id": ref["scope"].pk}, {**psu, "label": "First"}, {**psu, "label": "Second"}]
    seen = []
    for supply in supplies:
        rest(supply, bench_id=other.pk)
        connect(supply, scope)
        data = wired_check(name=supply.name, items=items)
        seen.append([[row["name"] for row in line["connected"]] for line in data["lines"][1:]])
    assert seen == [[["PSU 1"], []], [["PSU 1"], ["PSU 2"]]]
