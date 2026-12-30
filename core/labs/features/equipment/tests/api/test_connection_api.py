"""HTTP contract of /equipment-connections and of a unit's and a bench's connections."""

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from core.labs.features.equipment.application import (
    DeleteEquipmentInput,
    ForceDeleteEquipmentInput,
    PlaceEquipmentInput,
    RemovePlacementInput,
    delete_equipment,
    force_delete_equipment,
    place_equipment,
    remove_placement,
)
from core.labs.features.equipment.queries import connections as queries
from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import Bench, EquipmentConnection, EquipmentConnectionType, EquipmentKind, Room
from tests.factories import EquipmentKindFactory, create_computing_equipment

ROOT = "/api/labs/equipment-connections"
User = get_user_model()

pytestmark = pytest.mark.django_db


@pytest.fixture
def client():
    client = APIClient()
    client.force_authenticate(grant_labs_role(User.objects.create_user(username="cn-coord"), "coord"))
    return client


@pytest.fixture
def kind() -> EquipmentKind:
    return EquipmentKindFactory.create()


@pytest.fixture
def lab(kind):
    """PC to debugger to ECU on BN-001; the supply of the ECU stands on BN-002 and also feeds a unit there."""
    room = Room.objects.create(sku="CN-R", name="Room")
    one, two = (Bench.objects.create(sku=f"CN-B{n}", name=f"BN-00{n}") for n in (1, 2))

    def unit(name, bench):
        row = create_computing_equipment(sku=f"CN-{name}", name=name, kind=kind)
        place_equipment(PlaceEquipmentInput(equipment_id=row.pk, bench_id=bench.pk), actor=None)
        return row

    return {
        "room": room,
        "one": one,
        "two": two,
        "pc": unit("PC", one),
        "debugger": unit("Debugger", one),
        "ecu": unit("ECU", one),
        "psu": unit("PSU", two),
        "other": unit("Other ECU", two),
        "unit": unit,
    }


def body(source, target, connection_type, **extra):
    return {"source_id": source.pk, "target_id": target.pk, "connection_type": connection_type, **extra}


@pytest.fixture
def wired(client, lab):
    rows = {}
    for name, source, target, connection_type in (
        ("usb", "pc", "debugger", "usb"),
        ("debug", "debugger", "ecu", "debug"),
        ("power", "psu", "ecu", "power"),
        ("other_power", "psu", "other", "power"),
    ):
        response = client.post(ROOT, body(lab[source], lab[target], connection_type), format="json")
        assert response.status_code == 201, response.data
        rows[name] = response.data["data"]
    return {**lab, "rows": rows}


def test_every_connection_type_is_accepted_and_named(client, lab):
    for value, label in EquipmentConnectionType.choices:
        response = client.post(ROOT, body(lab["pc"], lab["ecu"], value), format="json")
        assert response.status_code == 201, response.data
        assert response.data["data"]["connection_type"] == {"value": value, "label": str(label)}


def test_create_read_edit_disconnect(client, lab):
    created = client.post(
        ROOT, body(lab["psu"], lab["ecu"], "power", source_port=" CH1 ", cable_label="P-01"), format="json"
    )
    assert created.status_code == 201, created.data
    row = created.data["data"]
    assert created["Location"].endswith(f"{ROOT}/{row['id']}")
    assert row["source"] == {"id": lab["psu"].pk, "name": "PSU"}
    assert row["target"] == {"id": lab["ecu"].pk, "name": "ECU"}
    assert row["connection_type"] == {"value": "power", "label": "DC power"}
    assert (row["source_port"], row["target_port"], row["cable_label"]) == ("CH1", "", "P-01")
    assert (row["disconnected_at"], row["end_reason"]) == (None, None)
    assert EquipmentConnection.objects.filter(creator__username="cn-coord").exists()

    url = f"{ROOT}/{row['id']}"
    assert client.get(url).data["data"] == row
    edited = client.patch(url, {"note": "Current limit 5 A"}, format="json")
    assert edited.status_code == 200, edited.data
    assert (edited.data["data"]["note"], edited.data["data"]["cable_label"]) == ("Current limit 5 A", "P-01")

    ended = client.post(f"{url}/actions/disconnect")
    assert ended.status_code == 200, ended.data
    assert ended.data["data"]["end_reason"]["value"] == "removed"
    assert client.post(f"{url}/actions/disconnect").data["data"] == ended.data["data"]
    late = client.patch(url, {"note": "Late"}, format="json")
    assert (late.status_code, late.data["error"]["code"]) == (409, "equipment_connection_ended")


def test_sending_the_same_connection_again_returns_it(client, lab):
    first = client.post(ROOT, body(lab["pc"], lab["debugger"], "usb"), format="json")
    again = client.post(ROOT, body(lab["pc"], lab["debugger"], "usb"), format="json")
    assert (again.status_code, again.data["data"]) == (201, first.data["data"])


def test_conflicts_have_their_own_codes(client, wired):
    reversed_ = client.post(ROOT, body(wired["ecu"], wired["psu"], "power"), format="json")
    assert (reversed_.status_code, reversed_.data["error"]["code"]) == (409, "equipment_connection_reversed")
    relabelled = client.post(ROOT, body(wired["psu"], wired["ecu"], "power", note="x"), format="json")
    assert (relabelled.status_code, relabelled.data["error"]["code"]) == (409, "equipment_already_connected")
    homeless = create_computing_equipment(sku="CN-H", name="Homeless", kind=wired["pc"].kind)
    nowhere = client.post(ROOT, body(homeless, wired["ecu"], "usb"), format="json")
    assert (nowhere.status_code, nowhere.data["error"]["code"]) == (409, "equipment_not_connectable")


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"connection_type": "telepathy"}, "connection_type"),
        ({"source_id": 999999}, "source_id"),
        ({"source_port": "x" * 65}, "source_port"),
        ({"bench_id": 1}, "bench_id"),
        ({"end_reason": "removed"}, "end_reason"),
    ],
)
def test_create_refuses_invalid_input(client, lab, change, field):
    response = client.post(ROOT, {**body(lab["psu"], lab["ecu"], "power"), **change}, format="json")
    assert response.status_code == 422, response.data
    assert [detail["field"] for detail in response.data["error"]["details"]] == [field]
    assert not EquipmentConnection.objects.exists()


@pytest.mark.parametrize("change", [{"source_id": 1}, {"connection_type": "usb"}, {"disconnected_at": None}])
def test_patch_changes_labels_only(client, wired, change):
    response = client.patch(f"{ROOT}/{wired['rows']['power']['id']}", change, format="json")
    assert response.status_code == 422, response.data


def test_bench_shows_its_units_and_a_shared_supply(client, wired):
    data = client.get(f"/api/labs/benches/{wired['one'].pk}/connections").data["data"]
    assert data["bench"] == {"id": wired["one"].pk, "name": "BN-001"}
    assert data["is_truncated"] is False
    units = {unit["name"]: unit for unit in data["equipment"]}
    assert [unit["name"] for unit in data["equipment"]][:3] == ["PC", "Debugger", "ECU"]
    assert set(units) == {"PC", "Debugger", "ECU", "PSU"}
    assert units["PSU"]["placement"]["bench"]["name"] == "BN-002"
    assert units["PSU"]["other_benches"] == [{"id": wired["two"].pk, "name": "BN-002"}]
    assert units["ECU"]["other_benches"] == [{"id": wired["two"].pk, "name": "BN-002"}]
    assert units["PC"]["other_benches"] == []
    assert {(row["source"]["name"], row["target"]["name"]) for row in data["connections"]} == {
        ("PC", "Debugger"),
        ("Debugger", "ECU"),
        ("PSU", "ECU"),
    }


def test_the_other_bench_sees_the_shared_supply_too(client, wired):
    data = client.get(f"/api/labs/benches/{wired['two'].pk}/connections").data["data"]
    units = {unit["name"]: unit for unit in data["equipment"]}
    assert set(units) == {"PSU", "Other ECU", "ECU"}
    assert units["PSU"]["other_benches"] == [{"id": wired["one"].pk, "name": "BN-001"}]
    assert units["ECU"]["placement"]["bench"]["name"] == "BN-001"
    assert len(data["connections"]) == 2


def test_a_unit_that_was_once_on_the_bench_still_counts_for_another(client, wired):
    """History must not hide a bench: the other ECU stood on BN-001 before."""
    for bench in (wired["one"], wired["two"]):
        place_equipment(PlaceEquipmentInput(equipment_id=wired["other"].pk, bench_id=bench.pk), actor=None)
    assert client.post(ROOT, body(wired["psu"], wired["other"], "power"), format="json").status_code == 201
    data = client.get(f"/api/labs/benches/{wired['one'].pk}/connections").data["data"]
    psu = next(unit for unit in data["equipment"] if unit["name"] == "PSU")
    assert psu["other_benches"] == [{"id": wired["two"].pk, "name": "BN-002"}]


def test_a_bench_without_connections_lists_its_units(client, lab):
    data = client.get(f"/api/labs/benches/{lab['one'].pk}/connections").data["data"]
    assert (len(data["equipment"]), data["connections"]) == (3, [])


def test_a_long_answer_is_cut_and_says_so(client, wired, monkeypatch):
    monkeypatch.setattr(queries, "BENCH_CONNECTIONS_CAP", 2)
    data = client.get(f"/api/labs/benches/{wired['one'].pk}/connections").data["data"]
    assert data["is_truncated"] is True
    assert len(data["connections"]) == 2
    named = {unit["id"] for unit in data["equipment"]}
    assert {row[end]["id"] for row in data["connections"] for end in ("source", "target")} <= named


def test_unit_lists_both_directions_and_history_on_request(client, wired):
    url = f"/api/labs/equipment/{wired['ecu'].pk}/connections"
    listed = client.get(url).data
    assert {row["connected_equipment"]["name"] for row in listed["data"]} == {"Debugger", "PSU"}
    supply = next(row for row in listed["data"] if row["connected_equipment"]["name"] == "PSU")
    assert supply["connected_equipment"]["placement"]["bench"]["name"] == "BN-002"

    client.post(f"{ROOT}/{wired['rows']['power']['id']}/actions/disconnect")
    assert [row["connected_equipment"]["name"] for row in client.get(url).data["data"]] == ["Debugger"]
    history = client.get(url, {"include_ended": "true"}).data["data"]
    assert [row["connected_equipment"]["name"] for row in history] == ["Debugger", "PSU"]


@pytest.mark.parametrize("forced", [False, True])
def test_history_still_names_a_unit_that_was_deleted(client, lab, forced):
    supply = create_computing_equipment(sku="CN-OLD", name="Old PSU", kind=lab["psu"].kind)
    place_equipment(PlaceEquipmentInput(equipment_id=supply.pk, room_id=lab["room"].pk), actor=None)
    created = client.post(ROOT, body(supply, lab["ecu"], "power"), format="json").data["data"]
    if forced:
        force_delete_equipment(ForceDeleteEquipmentInput(equipment_id=supply.pk, reason="Scrapped"), actor=None)
    else:
        client.post(f"{ROOT}/{created['id']}/actions/disconnect")
        remove_placement(RemovePlacementInput(equipment_id=supply.pk), actor=None)
        delete_equipment(DeleteEquipmentInput(equipment_id=supply.pk), actor=None)
    url = f"/api/labs/equipment/{lab['ecu'].pk}/connections"
    assert client.get(url).data["data"] == []
    response = client.get(url, {"include_ended": "true"})
    assert response.status_code == 200, response.data
    (row,) = response.data["data"]
    assert (row["source"]["name"], row["connected_equipment"]["placement"]) == ("Old PSU", None)
    assert row["end_reason"]["value"] == ("unit_gone" if forced else "removed")


def test_query_counts_do_not_grow(client, wired):
    bench_url = f"/api/labs/benches/{wired['one'].pk}/connections"
    unit_url = f"/api/labs/equipment/{wired['ecu'].pk}/connections"

    def counts():
        found = []
        for url in (bench_url, unit_url):
            with CaptureQueriesContext(connection) as captured:
                assert client.get(url).status_code == 200
            found.append(len(captured.captured_queries))
        return found

    client.get(bench_url)
    before = counts()
    for index in range(30):
        unit = wired["unit"](f"Extra {index}", wired["one"] if index % 2 else wired["two"])
        connect = client.post(ROOT, body(unit, wired["ecu"], "can"), format="json")
        assert connect.status_code == 201, connect.data
    assert counts() == before
    assert before == [7, 7]


def test_unknown_ids_are_404_and_unknown_parameters_400(client, lab):
    for url in (
        f"{ROOT}/999999",
        "/api/labs/benches/999999/connections",
        "/api/labs/equipment/999999/connections",
    ):
        assert client.get(url).status_code == 404, url
    assert client.post(f"{ROOT}/999999/actions/disconnect").status_code == 404
    assert client.patch(f"{ROOT}/999999", {"note": "x"}, format="json").status_code == 404
    assert client.get(f"/api/labs/benches/{lab['one'].pk}/connections", {"x": 1}).status_code == 400
    assert client.get(f"/api/labs/equipment/{lab['ecu'].pk}/connections", {"x": 1}).status_code == 400


@pytest.mark.parametrize("role", ["member", None])
def test_only_lab_operators_see_or_change_connections(wired, role):
    user = User.objects.create_user(username="cn-reader")
    other = APIClient()
    other.force_authenticate(grant_labs_role(user, role) if role else user)
    connection_url = f"{ROOT}/{wired['rows']['power']['id']}"
    answers = [
        other.get(f"/api/labs/benches/{wired['one'].pk}/connections"),
        other.get(f"/api/labs/equipment/{wired['ecu'].pk}/connections"),
        other.get(connection_url),
        other.post(ROOT, body(wired["pc"], wired["ecu"], "usb"), format="json"),
        other.patch(connection_url, {"note": "x"}, format="json"),
        other.post(f"{connection_url}/actions/disconnect"),
    ]
    assert [answer.status_code for answer in answers] == [403] * 6
    assert EquipmentConnection.objects.filter(disconnected_at__isnull=True).count() == 4


def test_a_visitor_without_an_account_is_refused(wired):
    assert APIClient().get(f"/api/labs/benches/{wired['one'].pk}/connections").status_code == 401


# QA: rules that no test above would notice when broken ------------------------------------------------


def test_a_bench_with_more_units_than_the_cap_says_so(client, lab, monkeypatch):
    monkeypatch.setattr(queries, "BENCH_CONNECTIONS_CAP", 2)
    data = client.get(f"/api/labs/benches/{lab['one'].pk}/connections").data["data"]
    assert (data["is_truncated"], len(data["equipment"])) == (True, 2)


def test_ended_connections_and_former_places_do_not_show_on_a_bench(client, wired):
    # The supply of BN-002 no longer feeds the ECU of BN-001.
    ended = client.post(f"{ROOT}/{wired['rows']['power']['id']}/actions/disconnect")
    assert ended.status_code == 200, ended.data
    # A unit that has left BN-001 is used on BN-002 now.
    place_equipment(PlaceEquipmentInput(equipment_id=wired["pc"].pk, bench_id=wired["two"].pk), actor=None)
    assert client.post(ROOT, body(wired["pc"], wired["other"], "usb"), format="json").status_code == 201

    one = client.get(f"/api/labs/benches/{wired['one'].pk}/connections").data["data"]
    assert [unit["name"] for unit in one["equipment"]] == ["Debugger", "ECU"]
    assert [(row["source"]["name"], row["target"]["name"]) for row in one["connections"]] == [("Debugger", "ECU")]
    two = client.get(f"/api/labs/benches/{wired['two'].pk}/connections").data["data"]
    assert {unit["name"]: unit["other_benches"] for unit in two["equipment"]} == {
        "PSU": [],
        "Other ECU": [],
        "PC": [],
    }


def test_a_label_cannot_be_null(client, wired):
    response = client.patch(f"{ROOT}/{wired['rows']['power']['id']}", {"note": None}, format="json")
    assert response.status_code == 422, response.data
    assert [detail["field"] for detail in response.data["error"]["details"]] == ["note"]
