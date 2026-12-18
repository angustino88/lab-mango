"""GET /api/labs/benches/{id}/equipment-candidates: what can be set up on a bench, closest first."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.equipment.application import (
    ChangeConditionInput,
    ChangeLifecycleInput,
    HandOverEquipmentInput,
    PlaceEquipmentInput,
    ReserveEquipmentBatchInput,
    change_condition,
    change_lifecycle,
    hand_over_equipment,
    place_equipment,
    reserve_equipment_batch,
)
from core.labs.features.equipment.tests.roles import grant_labs_role
from core.labs.models import Bench, EquipmentCategory, EquipmentKind, Room, Station
from tests.factories import create_computing_equipment

User = get_user_model()


def url(bench_id: int) -> str:
    return f"/api/labs/benches/{bench_id}/equipment-candidates"


@pytest.fixture
def coordinator(db):
    client = APIClient()
    client.force_authenticate(grant_labs_role(User.objects.create_user(username="cand-coord"), "coord"))
    return client


@pytest.fixture
def kind(db):
    category, _ = EquipmentCategory.objects.get_or_create(
        key="computing", defaults={"name": "Computing", "definition": "Computing", "active": True}
    )
    return EquipmentKind.objects.create(category=category, name="Candidate PC")


@pytest.fixture
def site(db):
    room = Room.objects.create(sku="CAND-R1", name="Room 1")
    other_room = Room.objects.create(sku="CAND-R2", name="Room 2")
    station = Station.objects.create(sku="CAND-S1", name="Station 1", room=room)
    neighbour = Station.objects.create(sku="CAND-S2", name="Station 2", room=room)
    bench = Bench.objects.create(sku="CAND-B1", name="Bench 1", setup_location=station)
    return {"room": room, "other_room": other_room, "station": station, "neighbour": neighbour, "bench": bench}


def unit(kind, name, **values):
    return create_computing_equipment(sku=f"CAND-{name}", name=name, kind=kind, **values)


def rest(equipment, **target):
    place_equipment(PlaceEquipmentInput(equipment_id=equipment.pk, **target), actor=None)


def names(response) -> list[str]:
    assert response.status_code == 200, response.data
    return [row["name"] for row in response.data["data"]]


@pytest.mark.django_db
def test_lists_assignable_units_closest_first(coordinator, kind, site):
    rest(unit(kind, "A elsewhere"), room_id=site["other_room"].pk)
    rest(unit(kind, "B same room"), station_id=site["neighbour"].pk)
    rest(unit(kind, "C same station"), station_id=site["station"].pk)
    rest(unit(kind, "D room floor"), room_id=site["room"].pk, location_note="Shelf 3")
    unit(kind, "E nowhere")

    response = coordinator.get(url(site["bench"].pk))

    assert names(response) == ["C same station", "B same room", "D room floor", "A elsewhere", "E nowhere"]
    rows = {row["name"]: row for row in response.data["data"]}
    assert rows["C same station"]["proximity"]["value"] == "same_station"
    assert rows["C same station"]["resting_place"] == {
        "station": {"id": site["station"].pk, "name": "Station 1"},
        "room": {"id": site["room"].pk, "name": "Room 1"},
        "location_note": "",
    }
    assert rows["D room floor"]["proximity"]["value"] == "same_room"
    assert rows["D room floor"]["resting_place"]["station"] is None
    assert rows["D room floor"]["resting_place"]["location_note"] == "Shelf 3"
    assert rows["E nowhere"]["proximity"]["value"] == "unknown"
    assert rows["E nowhere"]["resting_place"] is None
    assert all(row["warnings"] == [] for row in rows.values())
    assert rows["A elsewhere"]["display_status"]["value"] == "available"
    assert response.data["meta"]["pagination"]["count"] == 5


@pytest.mark.django_db
def test_hard_rules_match_assign_equipment(coordinator, kind, site):
    unit(kind, "Ok")
    other_bench = Bench.objects.create(sku="CAND-B2", name="Bench 2")
    rest(unit(kind, "On a bench"), bench_id=other_bench.pk)
    hand_over_equipment(
        HandOverEquipmentInput(
            equipment_id=unit(kind, "On loan").pk, due_at=timezone.now() + timedelta(days=1), borrower_name="X"
        ),
        actor=None,
    )
    change_lifecycle(
        ChangeLifecycleInput(equipment_id=unit(kind, "Retired").pk, lifecycle_state="retired", reason="Worn out."),
        actor=None,
    )
    fixed = EquipmentCategory.objects.create(
        key="furniture-fixed", name="Fixed", definition="Not on benches", placeable_on_bench=False
    )
    unit(EquipmentKind.objects.create(category=fixed, name="Cabinet"), "Not placeable")

    assert names(coordinator.get(url(site["bench"].pk), {"readiness": "all"})) == ["Ok"]


@pytest.mark.django_db
def test_ready_hides_soft_problems_and_all_shows_them_with_warnings(coordinator, kind, site):
    unit(kind, "Fine")
    change_condition(
        ChangeConditionInput(
            equipment_id=unit(kind, "Broken").pk, condition="out_of_service", reason="Test.", downtime_reason="fault"
        ),
        actor=None,
    )
    change_condition(
        ChangeConditionInput(
            equipment_id=unit(kind, "Repair").pk,
            condition="in_maintenance",
            reason="Test.",
            downtime_reason="maintenance",
        ),
        actor=None,
    )
    reserved = unit(kind, "Reserved")
    starts = timezone.now() + timedelta(days=2)
    reserve_equipment_batch(
        ReserveEquipmentBatchInput(
            equipment_ids=(reserved.pk,), starts_at=starts, ends_at=starts + timedelta(days=1), borrower_name="Y"
        ),
        actor=None,
    )

    assert names(coordinator.get(url(site["bench"].pk))) == ["Fine"]

    response = coordinator.get(url(site["bench"].pk), {"readiness": "all"})
    rows = {row["name"]: row for row in response.data["data"]}
    assert set(rows) == {"Fine", "Broken", "Repair", "Reserved"}
    assert [w["code"] for w in rows["Broken"]["warnings"]] == ["broken"]
    assert [w["code"] for w in rows["Repair"]["warnings"]] == ["maintenance"]
    assert [w["code"] for w in rows["Reserved"]["warnings"]] == ["reserved"]
    assert rows["Reserved"]["reservation_starts_at"] is not None
    assert rows["Fine"]["warnings"] == [] and rows["Fine"]["reservation_starts_at"] is None


@pytest.mark.django_db
def test_filters(coordinator, kind, site):
    rest(unit(kind, "Here"), station_id=site["station"].pk)
    rest(unit(kind, "Next door"), station_id=site["neighbour"].pk)
    rest(unit(kind, "Far"), room_id=site["other_room"].pk)
    other_kind = EquipmentKind.objects.create(category=kind.category, name="Scope")
    rest(unit(other_kind, "Scope here"), station_id=site["station"].pk)
    bench = site["bench"].pk

    assert names(coordinator.get(url(bench), {"near": "station"})) == ["Here", "Scope here"]
    assert names(coordinator.get(url(bench), {"near": "room"})) == ["Here", "Scope here", "Next door"]
    assert names(coordinator.get(url(bench), {"kind": str(other_kind.pk)})) == ["Scope here"]
    assert names(coordinator.get(url(bench), {"q": "far"})) == ["Far"]
    assert names(coordinator.get(url(bench), {"category": str(kind.category.pk), "near": "station"})) == [
        "Here",
        "Scope here",
    ]


@pytest.mark.django_db
def test_unplaced_bench_has_no_near_units(coordinator, kind):
    bench = Bench.objects.create(sku="CAND-B3", name="Loose bench")
    unit(kind, "Any")
    response = coordinator.get(url(bench.pk))
    assert names(response) == ["Any"]
    assert response.data["data"][0]["proximity"]["value"] == "unknown"
    assert names(coordinator.get(url(bench.pk), {"near": "room"})) == []


@pytest.mark.django_db
def test_query_count_does_not_grow_with_rows(coordinator, kind, site):
    for index in range(3):
        rest(unit(kind, f"Few {index}"), station_id=site["station"].pk)
    coordinator.get(url(site["bench"].pk))  # warms the per-user role cache
    with CaptureQueriesContext(connection) as few:
        assert coordinator.get(url(site["bench"].pk)).status_code == 200
    for index in range(12):
        rest(unit(kind, f"Many {index}"), room_id=site["room"].pk)
    with CaptureQueriesContext(connection) as many:
        assert coordinator.get(url(site["bench"].pk)).status_code == 200
    # The bench, the page count and the rows.
    assert len(many.captured_queries) == len(few.captured_queries) == 3


@pytest.mark.django_db
@pytest.mark.parametrize(
    "params", [{"readiness": "maybe"}, {"near": "building"}, {"kind": "0"}, {"kind": "1,1"}, {"page_size": "101"}]
)
def test_rejects_bad_filters(coordinator, site, params):
    assert coordinator.get(url(site["bench"].pk), params).status_code == 400


@pytest.mark.django_db
def test_unknown_bench_is_404(coordinator):
    assert coordinator.get(url(999999)).status_code == 404


@pytest.mark.django_db
def test_lab_member_is_refused(site):
    client = APIClient()
    client.force_authenticate(grant_labs_role(User.objects.create_user(username="cand-user"), "member"))
    assert client.get(url(site["bench"].pk)).status_code == 403
