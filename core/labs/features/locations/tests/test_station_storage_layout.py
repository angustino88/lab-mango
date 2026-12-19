"""Interactive 3D station storage layout API, constraints, concurrency, and query budget tests."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from core.labs.features.equipment.public import PlaceEquipmentInput, place_equipment
from core.labs.features.resource_mappings.queries import get_resource_mapping
from core.labs.features.visual_models.application import store_asset
from core.labs.features.visual_models.contracts import AssetDetails
from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset
from core.labs.features.visual_models.tests.test_library import MemoryStorage
from core.labs.models import EquipmentAssignment, ResourceChangeLog, Room, Station
from tests.factories import ComputingEquipmentFactory, UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def operator():
    return grant_labs_role(UserFactory(), "coord")


@pytest.fixture
def reader():
    return client_for(grant_labs_role(UserFactory(), "member"))


@pytest.fixture
def drawer_asset():
    model = next(item for item in REFERENCE_MODELS if item.key == "component-drawer-cabinet")
    content, spec = build_reference_asset(model)
    asset, _ = store_asset(
        content,
        AssetDetails(name=model.name, surface=model.surface),
        storage=MemoryStorage(),
        reference_key=model.key,
        storage_spec=spec,
    )
    return asset


@pytest.fixture
def cabinet_station(drawer_asset):
    room = Room.objects.create(sku="STG-ROOM", name="Storage Room")
    return Station.objects.create(
        sku="STG-CAB-1",
        name="ESD Drawer Cabinet",
        room=room,
        visual_model=drawer_asset,
        width_mm=950,
        depth_mm=580,
        height_mm=1450,
    )


def layout_url(station):
    return f"/api/labs/stations/{station.pk}/storage-layout"


def get_layout(client, station):
    response = client.get(layout_url(station))
    assert response.status_code == 200, response.data
    return response.json()["data"]


def place_in(station, actor, *, dimensions=None, compartment=""):
    equipment = ComputingEquipmentFactory(dimensions=dimensions or {})
    return place_equipment(
        PlaceEquipmentInput(equipment_id=equipment.pk, station_id=station.pk, storage_compartment=compartment),
        actor=actor,
    )


def save_layout(client, station, previous, *items):
    body = {"version": previous["version"], "revision": previous["revision"], "items": items}
    return client.put(layout_url(station), body, format="json")


def expect_error(response, status, code):
    assert response.status_code == status, response.data
    assert response.json()["error"]["code"] == code


def test_storage_layout_read_save_idempotency_audit_and_etag(cabinet_station, operator, reader, monkeypatch):
    events = []
    monkeypatch.setattr(
        "core.websocket.publish_service._publish",
        lambda event_type, data: events.append((event_type, data)),
    )
    first = place_in(cabinet_station, operator, dimensions={"width_mm": 240, "length_mm": 120, "height_mm": 80})
    second = place_in(cabinet_station, operator)
    client = client_for(operator)

    initial_resp = client.get(layout_url(cabinet_station))
    assert initial_resp.status_code == 200
    assert initial_resp["ETag"]
    assert client.get(layout_url(cabinet_station), HTTP_IF_NONE_MATCH=initial_resp["ETag"]).status_code == 304

    base = initial_resp.json()["data"]
    assert base["can_edit"] is True
    assert base["spec_source"] == {"value": "visual_model", "label": "Visual model"}
    assert len(base["compartments"]) == 7
    assert len(base["actuators"]) == 7
    assert base["updated_by"] is None

    saved = save_layout(
        client,
        cabinet_station,
        base,
        {
            "equipment_id": first.equipment_id,
            "assignment_id": first.pk,
            "compartment_id": "drawer_1",
            "position": {"x_mm": 250, "y_mm": 200, "rotation_deg": 90},
        },
        {
            "equipment_id": second.equipment_id,
            "assignment_id": second.pk,
            "compartment_id": "drawer_2",
            "position": None,
        },
    )
    assert saved.status_code == 200, saved.data
    current = saved.json()["data"]
    assert current["version"] == base["version"] + 1
    assert current["updated_by"]["id"] == operator.pk
    assert current["updated_at"] is not None

    member_view = get_layout(reader, cabinet_station)
    assert member_view["can_edit"] is False
    by_id = {row["equipment_id"]: row for row in member_view["items"]}
    assert by_id[first.equipment_id]["compartment_id"] == "drawer_1"
    assert by_id[first.equipment_id]["position"] == {"x_mm": 250, "y_mm": 200, "rotation_deg": 90}
    assert by_id[first.equipment_id]["height_mm"] == 80.0
    assert by_id[second.equipment_id]["compartment_id"] == "drawer_2"
    assert by_id[second.equipment_id]["position"] is None

    history = ResourceChangeLog.objects.for_resource(cabinet_station).filter(field_name="storage_layout")
    audit = history.get()
    assert audit.creator_id == operator.pk
    assert audit.metadata["version"] == current["version"]

    # Idempotent no-op save keeps version and does not add a second changelog row (WRT-5).
    repeated = save_layout(
        client,
        cabinet_station,
        current,
        {
            "equipment_id": first.equipment_id,
            "assignment_id": first.pk,
            "compartment_id": "drawer_1",
            "position": {"x_mm": 250, "y_mm": 200, "rotation_deg": 90},
        },
        {
            "equipment_id": second.equipment_id,
            "assignment_id": second.pk,
            "compartment_id": "drawer_2",
            "position": None,
        },
    )
    assert repeated.status_code == 200
    assert repeated.json()["data"] == current
    assert history.count() == 1

    # Reset clears compartments and coordinates cleanly.
    reset = save_layout(client, cabinet_station, current)
    assert reset.status_code == 200
    assert all(row["compartment_id"] is None and row["position"] is None for row in reset.json()["data"]["items"])
    assert history.count() == 2


def test_storage_layout_permissions_and_api_key(cabinet_station, operator, reader, settings):
    placement = place_in(cabinet_station, operator)
    base = get_layout(reader, cabinet_station)
    expect_error(save_layout(reader, cabinet_station, base), 403, "permission_denied")
    expect_error(client_for(UserFactory()).get(layout_url(cabinet_station)), 403, "permission_denied")

    settings.API_KEY_ACCESS_ENABLED = True
    settings.API_KEY_WRITE_ACCESS_ENABLED = False
    _, key = APIKey.objects.create_key(name="storage layout test")
    api_client = APIClient()
    api_client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
    read_only = get_layout(api_client, cabinet_station)
    assert read_only["can_edit"] is False
    assert save_layout(api_client, cabinet_station, read_only).status_code in (401, 403)

    settings.API_KEY_WRITE_ACCESS_ENABLED = True
    writable = get_layout(api_client, cabinet_station)
    assert writable["can_edit"] is True
    updated = save_layout(
        api_client,
        cabinet_station,
        writable,
        {
            "equipment_id": placement.equipment_id,
            "assignment_id": placement.pk,
            "compartment_id": "drawer_1",
            "position": {"x_mm": 300, "y_mm": 200, "rotation_deg": 0},
        },
    )
    assert updated.status_code == 200, updated.data


def test_storage_layout_validation_warnings_and_fallback(cabinet_station, operator):
    first = place_in(cabinet_station, operator, dimensions={"width_mm": 240, "length_mm": 120, "height_mm": 260})
    second = place_in(cabinet_station, operator, dimensions={"width_mm": 240, "length_mm": 120, "height_mm": 80})
    other_station = Station.objects.create(
        sku="STG-FALLBACK", name="Plain Shelf", width_mm=1000, depth_mm=500, height_mm=1600
    )
    outsider = place_in(other_station, operator)
    client = client_for(operator)

    # Fallback schematic spec when station has no visual model.
    fallback = get_layout(client, other_station)
    assert fallback["spec_source"] == {"value": "fallback", "label": "Fallback"}
    assert len(fallback["compartments"]) == 4
    assert fallback["actuators"] == []

    base = get_layout(client, cabinet_station)
    # Invalid compartment ID.
    expect_error(
        save_layout(
            client,
            cabinet_station,
            base,
            {
                "equipment_id": first.equipment_id,
                "assignment_id": first.pk,
                "compartment_id": "drawer_99",
                "position": None,
            },
        ),
        422,
        "invalid_compartment",
    )
    # Position without compartment.
    expect_error(
        save_layout(
            client,
            cabinet_station,
            base,
            {
                "equipment_id": first.equipment_id,
                "assignment_id": first.pk,
                "compartment_id": None,
                "position": {"x_mm": 200, "y_mm": 200, "rotation_deg": 0},
            },
        ),
        422,
        "compartment_required",
    )
    # Rotated footprint out of bounds (at 90 deg, x_radius = 60 mm, y_radius = 120 mm).
    expect_error(
        save_layout(
            client,
            cabinet_station,
            base,
            {
                "equipment_id": first.equipment_id,
                "assignment_id": first.pk,
                "compartment_id": "drawer_1",
                "position": {"x_mm": 55, "y_mm": 120, "rotation_deg": 90},
            },
        ),
        422,
        "out_of_bounds",
    )
    # Device not in this station / duplicate device.
    expect_error(
        save_layout(
            client,
            cabinet_station,
            base,
            {
                "equipment_id": outsider.equipment_id,
                "assignment_id": outsider.pk,
                "compartment_id": "drawer_1",
                "position": None,
            },
        ),
        422,
        "not_in_station",
    )
    expect_error(
        save_layout(
            client,
            cabinet_station,
            base,
            {
                "equipment_id": first.equipment_id,
                "assignment_id": first.pk,
                "compartment_id": "drawer_1",
                "position": None,
            },
            {
                "equipment_id": first.equipment_id,
                "assignment_id": first.pk,
                "compartment_id": "drawer_2",
                "position": None,
            },
        ),
        422,
        "duplicate_item",
    )

    # Overlap + height_exceeded warnings in same drawer (non-blocking).
    saved = save_layout(
        client,
        cabinet_station,
        base,
        {
            "equipment_id": first.equipment_id,
            "assignment_id": first.pk,
            "compartment_id": "drawer_1",
            "position": {"x_mm": 200, "y_mm": 200, "rotation_deg": 0},
        },
        {
            "equipment_id": second.equipment_id,
            "assignment_id": second.pk,
            "compartment_id": "drawer_1",
            "position": {"x_mm": 260, "y_mm": 200, "rotation_deg": 0},
        },
    )
    assert saved.status_code == 200, saved.data
    warning_codes = {(w["code"], tuple(w["equipment_ids"])) for w in saved.json()["data"]["warnings"]}
    assert ("height_exceeded", (first.equipment_id,)) in warning_codes
    assert ("overlap", (first.equipment_id, second.equipment_id)) in warning_codes

    # Moving second device to drawer_2 at the exact same X/Y clears the overlap warning.
    separated = save_layout(
        client,
        cabinet_station,
        saved.json()["data"],
        {
            "equipment_id": first.equipment_id,
            "assignment_id": first.pk,
            "compartment_id": "drawer_1",
            "position": {"x_mm": 200, "y_mm": 200, "rotation_deg": 0},
        },
        {
            "equipment_id": second.equipment_id,
            "assignment_id": second.pk,
            "compartment_id": "drawer_2",
            "position": {"x_mm": 260, "y_mm": 200, "rotation_deg": 0},
        },
    )
    assert separated.status_code == 200
    assert all(w["code"] != "overlap" for w in separated.json()["data"]["warnings"])

    # Stale revision/version fails with 409 version_conflict.
    expect_error(save_layout(client, cabinet_station, base), 409, "version_conflict")


def test_place_equipment_with_storage_compartment_and_constraints(cabinet_station, operator):
    client = client_for(operator)
    unit = ComputingEquipmentFactory()
    url = f"/api/labs/equipment/{unit.pk}/placement"

    # Place directly into drawer_3 via equipment placement API.
    resp = client.put(url, {"station_id": cabinet_station.pk, "storage_compartment": "drawer_3"}, format="json")
    assert resp.status_code == 200, resp.data
    assert resp.json()["data"]["storage_compartment"] == "drawer_3"

    # Reject unknown compartment.
    bad = client.put(url, {"station_id": cabinet_station.pk, "storage_compartment": "no_such_drawer"}, format="json")
    assert bad.status_code == 422

    # Reject mixing rack_unit and storage_compartment.
    rack_station = Station.objects.create(sku="STG-RACK", name="42U Rack", rack_units=42)
    mixed = client.put(
        url,
        {
            "station_id": rack_station.pk,
            "rack_unit": 1,
            "rack_unit_height": 2,
            "rack_face": "front",
            "storage_compartment": "shelf_1",
        },
        format="json",
    )
    assert mixed.status_code == 422

    # Verify DB check constraints guard raw ORM updates.
    active = EquipmentAssignment.all_placements.get(equipment=unit, unassigned_at__isnull=True)
    with pytest.raises(IntegrityError) as err, transaction.atomic():
        EquipmentAssignment.all_placements.filter(pk=active.pk).update(
            layout_x_mm=100, layout_y_mm=100, layout_level=0
        )
    assert err.value.__cause__.diag.constraint_name == "equipment_placement_layout_complete"

    with pytest.raises(IntegrityError) as err2, transaction.atomic():
        EquipmentAssignment.all_placements.filter(pk=active.pk).update(
            rack_unit=1, rack_unit_height=1, rack_face="front", rack_mount_type="rails"
        )
    assert err2.value.__cause__.diag.constraint_name == "equipment_placement_storage_not_rack"


def test_storage_layout_query_budget_and_mapping_count(cabinet_station, operator):
    client = client_for(operator)
    # Warm up ContentType / permission lookup caches before comparing constant query count.
    assert client.get(layout_url(cabinet_station)).status_code == 200
    for idx in range(3):
        place_in(cabinet_station, operator, compartment=f"drawer_{idx + 1}")
    with CaptureQueriesContext(connection) as first_ctx:
        assert client.get(layout_url(cabinet_station)).status_code == 200
    for idx in range(3, 6):
        place_in(cabinet_station, operator, compartment=f"drawer_{idx + 1}")
    with CaptureQueriesContext(connection) as second_ctx:
        assert client.get(layout_url(cabinet_station)).status_code == 200
    assert len(first_ctx) == len(second_ctx)
    assert len(first_ctx) <= 6

    # resource_mappings reports storage_items_count excluding rack-mounted items.
    mapping = get_resource_mapping(resource_type="rooms", resource_id=cabinet_station.room_id)["data"]
    station_row = next(row for row in mapping["stations"] if row["id"] == cabinet_station.pk)
    assert station_row["storage_items_count"] == 6


@pytest.mark.django_db(transaction=True)
def test_concurrent_remove_and_save_cannot_resurrect_storage_layout(cabinet_station, operator, monkeypatch):
    monkeypatch.setattr("core.websocket.publish_service._publish", lambda *args: None)
    placement = place_in(cabinet_station, operator)
    original = get_layout(client_for(operator), cabinet_station)
    start = Barrier(2, timeout=15)

    def run(action):
        close_old_connections()
        try:
            client = client_for(operator)
            start.wait()
            if action == "remove":
                return client.delete(f"/api/labs/equipment/{placement.equipment_id}/placement").status_code
            return save_layout(
                client,
                cabinet_station,
                original,
                {
                    "equipment_id": placement.equipment_id,
                    "assignment_id": placement.pk,
                    "compartment_id": "drawer_1",
                    "position": {"x_mm": 200, "y_mm": 200, "rotation_deg": 0},
                },
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        remove_fut, save_fut = pool.submit(run, "remove"), pool.submit(run, "save")
        assert remove_fut.result(timeout=20) == 204
        assert save_fut.result(timeout=20) in {200, 409}

    assert get_layout(client_for(operator), cabinet_station)["items"] == []
    placement.refresh_from_db()
    assert placement.unassigned_at is not None
    assert (placement.layout_x_mm, placement.layout_y_mm, placement.layout_level) == (None, None, None)


def test_rack_bench_uses_the_rack_storage_compartments_as_its_tiers(drawer_asset, operator):
    from core.labs.models import Bench, StationSlot, StationType

    rack_type = StationType.objects.create(name="Storage rack", kind="rack", default_rack_units=42)
    room = Room.objects.create(sku="RACK-ROOM", name="Rack Room")
    rack = Station.objects.create(sku="RACK-1", name="Rack", room=room, type=rack_type, visual_model=drawer_asset)
    slot = StationSlot.objects.create(station=rack, position_index=1, slot_code="S1")
    bench = Bench.objects.create(sku="RACK-BN", name="Rack Bench", setup_location=rack, station_slot=slot)
    unit = ComputingEquipmentFactory(dimensions={"width_mm": 200, "length_mm": 150, "height_mm": 60})
    EquipmentAssignment.objects.create(equipment=unit, bench=bench, assigned_at=timezone.now())
    client = client_for(operator)

    url = f"/api/labs/benches/{bench.pk}/layout"
    layout = client.get(url).json()["data"]
    compartments = get_layout(client, rack)["compartments"]
    assert [s["compartment_id"] for s in layout["surfaces"]] == [c["id"] for c in compartments]
    assert [(s["level"], s["name"], s["width_mm"], s["depth_mm"]) for s in layout["surfaces"]] == [
        (level, c["label"], c["width_mm"], c["depth_mm"]) for level, c in enumerate(compartments)
    ]
    assert {s["source"] for s in layout["surfaces"]} == {"storage_compartment"}

    # A device saved on the third compartment stays there and is checked against that compartment's floor.
    target = layout["surfaces"][2]
    position = {"x_mm": 120, "y_mm": 100, "rotation_deg": 90, "level": 2}
    item = {"equipment_id": unit.pk, "assignment_id": layout["items"][0]["assignment_id"], "position": position}
    body = {"version": layout["version"], "revision": layout["revision"], "items": [item]}
    saved = client.put(url, body, format="json")
    assert saved.status_code == 200, saved.data
    reopened = client.get(url).json()["data"]
    assert reopened["items"][0]["position"] == position
    assert reopened["items"][0]["is_out_of_bounds"] is False
    too_far = {**position, "x_mm": target["width_mm"]}
    body = {"version": reopened["version"], "revision": reopened["revision"], "items": [{**item, "position": too_far}]}
    assert client.put(url, body, format="json").status_code == 422


def test_bench_outside_a_rack_keeps_its_own_surfaces(drawer_asset):
    from core.labs.features.equipment.queries.bench_layout import rack_compartment_surfaces
    from core.labs.models import StationType

    cabinet = StationType.objects.create(name="Cabinet type", kind="cabinet")
    station = Station.objects.create(sku="CAB-2", name="Cabinet", type=cabinet, visual_model=drawer_asset)
    assert rack_compartment_surfaces(station) == []
    assert rack_compartment_surfaces(None) == []


def test_storage_layout_draws_a_device_at_its_product_models_published_size(cabinet_station, operator):
    from core.labs.models import EquipmentManufacturer, EquipmentProductModel, EquipmentType

    assignment = place_in(cabinet_station, operator, compartment="drawer_1")
    equipment = assignment.equipment
    maker = EquipmentManufacturer.objects.create(name="Mini PC Maker")
    maker.categories.add(equipment.kind.category)
    model = EquipmentProductModel.objects.create(
        manufacturer=maker,
        equipment_type=EquipmentType.objects.create(kind=equipment.kind, name="Mini PC"),
        name="MPC-13",
        width_mm=117,
        depth_mm=112,
        height_mm=54,
    )
    item = next(row for row in get_layout(client_for(operator), cabinet_station)["items"] if row["equipment_id"] == equipment.pk)
    assert item["dimensions_source"]["value"] == "category_typical"

    equipment.product_model = model
    equipment.save(update_fields=["product_model"])
    item = next(row for row in get_layout(client_for(operator), cabinet_station)["items"] if row["equipment_id"] == equipment.pk)
    assert item["footprint_mm"] == {"width": 117, "depth": 112}
    assert item["height_mm"] == 54
    assert item["dimensions_source"] == {"value": "product_model", "label": "Manufacturer model"}


@pytest.mark.django_db
def test_storage_layout_save_with_a_stale_if_match_is_412(cabinet_station, operator):
    client = client_for(operator)
    read = client.get(layout_url(cabinet_station))
    layout = read.json()["data"]
    body = {"version": layout["version"], "revision": layout["revision"], "items": []}

    stale = client.put(layout_url(cabinet_station), body, format="json", HTTP_IF_MATCH='"not-the-current-version"')
    current = client.put(layout_url(cabinet_station), body, format="json", HTTP_IF_MATCH=read["ETag"])

    expect_error(stale, 412, "precondition_failed")
    assert current.status_code == 200, current.data
