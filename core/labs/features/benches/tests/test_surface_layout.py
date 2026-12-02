"""Shared work-surface geometry at the API boundary, including a race between two operators."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connection, connections
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from core.labs.models import Bench, EquipmentAssignment, ResourceChangeLog, Room, Station
from tests.factories import BenchFactory, ComputingEquipmentFactory, UserFactory, grant_labs_role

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
def bench():
    return BenchFactory(surface_width_mm=1000, surface_depth_mm=600, shelf_count=1)


def assign(bench, dimensions=None):
    equipment = ComputingEquipmentFactory(dimensions=dimensions or {})
    return EquipmentAssignment.objects.create(equipment=equipment, bench=bench, assigned_at=timezone.now())


def layout_url(bench):
    return f"/api/labs/benches/{bench.pk}/layout"


def get_layout(client, bench):
    response = client.get(layout_url(bench))
    assert response.status_code == 200, response.data
    return response.json()["data"]


def at(x, y, rotation=0, level=0):
    return {"x_mm": x, "y_mm": y, "rotation_deg": rotation, "level": level}


def item(placement, position):
    return {"equipment_id": placement.equipment_id, "assignment_id": placement.pk, "position": position}


def save(client, bench, previous, *items):
    body = {"version": previous["version"], "revision": previous["revision"], "items": items}
    return client.put(layout_url(bench), body, format="json")


def expect_error(response, status, code):
    assert response.status_code == status, response.data
    assert response.json()["error"]["code"] == code


def test_shared_layout_records_only_changed_devices_and_reset(bench, operator, reader):
    arranged = assign(bench, {"width_mm": 240, "length_mm": 120})
    automatic = assign(bench)
    client = client_for(operator)
    base = get_layout(client, bench)
    assert base["can_edit"]
    assert base["updated_by"] is None
    position = at(250, 300, 90)
    first_save = save(client, bench, base, item(arranged, position))
    assert first_save.status_code == 200, first_save.data
    current = first_save.json()["data"]
    assert current["version"] == base["version"] + 1
    assert current["updated_by"]["id"] == operator.pk
    assert current["updated_at"]
    other_view = get_layout(reader, bench)
    assert other_view["can_edit"] is False
    assert other_view["items"] == current["items"]
    by_id = {row["equipment_id"]: row for row in other_view["items"]}
    assert by_id[arranged.equipment_id]["position"] == position
    assert by_id[arranged.equipment_id]["footprint_mm"] == {"width": 240, "depth": 120}
    assert by_id[automatic.equipment_id]["position"] is None
    assert by_id[automatic.equipment_id]["footprint_mm"] == {"width": 160, "depth": 100}
    history = ResourceChangeLog.objects.for_resource(bench).filter(field_name="layout")
    audit = history.get()
    assert audit.creator_id == operator.pk
    assert audit.old_value == {str(arranged.equipment_id): None}
    assert audit.new_value == {str(arranged.equipment_id): position}
    assert audit.metadata["version"] == current["version"]

    repeated = save(client, bench, current, item(arranged, position), item(automatic, None))
    assert repeated.status_code == 200, repeated.data
    assert repeated.json()["data"] == current
    assert history.count() == 1

    reset = save(client, bench, current)
    assert reset.status_code == 200, reset.data
    assert all(row["position"] is None for row in reset.json()["data"]["items"])
    assert history.count() == 2


def test_only_operator_can_save_and_targets_are_scoped(bench, operator, reader):
    placement = assign(bench)
    outsider = assign(BenchFactory())
    client = client_for(operator)
    base = get_layout(reader, bench)
    expect_error(save(reader, bench, base), 403, "permission_denied")
    expect_error(client_for(UserFactory()).get(layout_url(bench)), 403, "permission_denied")
    expect_error(save(client, bench, base, item(outsider, at(350, 300))), 422, "not_on_bench")
    expect_error(save(client, bench, base, item(placement, None), item(placement, None)), 422, "duplicate_item")
    assert get_layout(reader, bench)["version"] == base["version"]


def test_api_key_editability_follows_write_setting(bench, settings):
    settings.API_KEY_ACCESS_ENABLED = True
    settings.API_KEY_WRITE_ACCESS_ENABLED = False
    _, key = APIKey.objects.create_key(name="bench layout test")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
    placement = assign(bench)
    original = get_layout(client, bench)
    assert original["can_edit"] is False
    denied = save(client, bench, original, item(placement, at(400, 300)))
    assert denied.status_code in (401, 403), denied.data
    settings.API_KEY_WRITE_ACCESS_ENABLED = True
    editable = get_layout(client, bench)
    assert editable["can_edit"] is True
    updated = save(client, bench, editable, item(placement, at(400, 300)))
    assert updated.status_code == 200, updated.data
    assert updated.json()["data"]["updated_by"] is None


def test_rotated_footprint_and_level_bound_the_save(bench, operator):
    placement = assign(bench, {"width_mm": 240, "length_mm": 120})
    client = client_for(operator)
    base = get_layout(client, bench)
    # At 90 degrees the footprint extends 60 mm in each X direction, 120 mm in each Y direction.
    for invalid in (at(59, 120, 90), at(60, 119, 90), at(60, 120, 90, level=1), at(250, 300, level=2)):
        expect_error(save(client, bench, base, item(placement, invalid)), 422, "out_of_bounds")
    valid = save(client, bench, base, item(placement, at(60, 120, 90)))
    assert valid.status_code == 200, valid.data


def test_stale_versions_assignments_and_surfaces_do_not_restore_old_positions(bench, operator):
    placement = assign(bench)
    client = client_for(operator)
    original = get_layout(client, bench)
    pos = at(500, 300)
    saved = save(client, bench, original, item(placement, pos))
    assert saved.status_code == 200, saved.data
    expect_error(save(client, bench, original), 409, "version_conflict")
    before_move = saved.json()["data"]
    placement_url = f"/api/labs/equipment/{placement.equipment_id}/placement"
    assert client.delete(placement_url).status_code == 204
    assert client.put(placement_url, {"bench_id": bench.pk}, format="json").status_code == 200
    returned = get_layout(client, bench)
    assert returned["items"][0]["assignment_id"] != placement.pk
    assert returned["items"][0]["position"] is None
    expect_error(save(client, bench, before_move, item(placement, pos)), 409, "version_conflict")
    expect_error(save(client, bench, returned, item(placement, pos)), 409, "version_conflict")
    Bench.objects.filter(pk=bench.pk).update(surface_depth_mm=650)
    expect_error(save(client, bench, returned), 409, "version_conflict")


@pytest.mark.django_db(transaction=True)
def test_concurrent_writers_commit_exactly_one_layout(bench, operator, monkeypatch):
    monkeypatch.setattr("core.websocket.publish_service._publish", lambda *args: None)
    placement = assign(bench)
    second = grant_labs_role(UserFactory(), "coord")
    original = get_layout(client_for(operator), bench)
    start = Barrier(2, timeout=15)

    def edit(user, x):
        close_old_connections()
        try:
            client = client_for(user)
            start.wait()
            response = save(client, bench, original, item(placement, at(x, 300)))
            return response.status_code, response.json()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(edit, actor, x) for actor, x in ((operator, 300), (second, 700))]
        results = dict(future.result(timeout=20) for future in requests)
    assert set(results) == {200, 409}, results
    assert results[409]["error"]["code"] == "version_conflict"
    current = get_layout(client_for(operator), bench)
    assert current["version"] == original["version"] + 1
    assert current["items"] == results[200]["data"]["items"]
    assert ResourceChangeLog.objects.for_resource(bench).filter(field_name="layout").count() == 1


def test_read_queries_are_constant_in_item_count(bench, reader):
    assign(bench)
    get_layout(reader, bench)  # Warm process-wide caches before counting SQL.
    with CaptureQueriesContext(connection) as small:
        assert len(get_layout(reader, bench)["items"]) == 1
    for _ in range(10):
        assign(bench)
    with CaptureQueriesContext(connection) as large:
        assert len(get_layout(reader, bench)["items"]) == 11
    assert len(large) == len(small)


def test_dashboard_member_can_discover_and_read_an_arranged_bench(bench, operator, reader):
    room = Room.objects.create(sku="LAY-ROOM", name="Layout room")
    station = Station.objects.create(sku="LAY-STATION", name="Test station", room=room)
    Bench.objects.filter(pk=bench.pk).update(setup_location=station)
    placement = assign(bench)
    client = client_for(operator)
    saved = save(client, bench, get_layout(client, bench), item(placement, at(250, 300)))
    assert saved.status_code == 200, saved.data

    rooms = reader.get("/api/labs/dashboard/rooms", {"page_size": 100})
    assert rooms.status_code == 200, rooms.data
    assert room.pk in [row["id"] for row in rooms.json()["data"]]
    mapping = reader.get(f"/api/labs/dashboard/rooms/{room.pk}/layout", {"page_size": 100})
    assert mapping.status_code == 200, mapping.data
    data = mapping.json()["data"]
    assert "licenses" not in data and "license_assignments" not in data
    [mapped_bench] = data["benches"]
    [mapped_device] = data["equipment"]
    assert mapped_bench["id"] == bench.pk
    opened = get_layout(reader, bench)
    assert mapped_bench["surfaces"] == opened["surfaces"]
    assert mapped_device["bench_assignment"]["layout"] == opened["items"][0]["position"]
    assert mapped_device["footprint_mm"] == opened["items"][0]["footprint_mm"]
    assert opened["can_edit"] is False
    expect_error(reader.get(f"/api/labs/rooms/{room.pk}/mapping"), 403, "permission_denied")


def test_shelf_removal_reports_affected_devices_until_reset(bench, operator):
    client = client_for(operator)
    placement = assign(bench, {"width_mm": 120, "length_mm": 100})
    base = get_layout(client, bench)
    position = at(120, 100, level=1)
    saved = save(client, bench, base, item(placement, position))
    assert saved.status_code == 200, saved.data
    assert saved.json()["data"]["items"][0]["is_out_of_bounds"] is False
    resized = client.patch(f"/api/labs/benches/{bench.pk}", {"shelf_count": 0}, format="json")
    assert resized.status_code == 200, resized.data
    after = get_layout(client, bench)
    assert after["items"][0]["position"] == position
    assert after["items"][0]["is_out_of_bounds"] is True
    expect_error(save(client, bench, saved.json()["data"]), 409, "version_conflict")
    assert save(client, bench, after).status_code == 200


def test_overlap_warns_only_for_same_level_and_publishes_after_commit(
    bench, operator, monkeypatch, django_capture_on_commit_callbacks
):
    first = assign(bench)
    second = assign(bench)
    third = assign(bench)
    client = client_for(operator)
    base = get_layout(client, bench)
    events = []
    monkeypatch.setattr("core.websocket.publish_service._publish", lambda channel, event: events.append(event))

    with django_capture_on_commit_callbacks(execute=True):
        saved = save(
            client,
            bench,
            base,
            item(first, at(500, 100)),
            item(second, at(508, 100)),
            item(third, at(500, 100, level=1)),
        )
        assert saved.status_code == 200, saved.data
        assert events == []
    result = saved.json()["data"]
    assert result["warnings"] == [{"code": "overlap", "equipment_ids": [first.equipment_id, second.equipment_id]}]
    assert [(event["event_type"], event["data"]) for event in events] == [
        ("bench_layout_updated", {"bench_id": bench.pk, "version": result["version"]})
    ]


@pytest.mark.django_db(transaction=True)
def test_layout_migration_preserves_preexisting_bench_and_supports_reverse():
    from django.db.migrations.executor import MigrationExecutor

    old = ("labs", "0012_purchase_sourcing_channel")
    new = ("labs", "0014_validate_bench_surface_layout")
    executor = MigrationExecutor(connection)
    leaf_nodes = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate([old])
        old_bench = executor.loader.project_state([old]).apps.get_model("labs", "Bench")
        pk = old_bench.objects.create(sku="LAY-MIG", name="Legacy workbench").pk
        MigrationExecutor(connection).migrate([new])
        upgraded = Bench.objects.get(pk=pk)
        assert (upgraded.layout_version, upgraded.shelf_count, upgraded.surface_width_mm) == (0, 0, None)
        MigrationExecutor(connection).migrate([old])
        assert old_bench.objects.get(pk=pk).name == "Legacy workbench"
        MigrationExecutor(connection).migrate([new])
        assert Bench.objects.get(pk=pk).layout_version == 0
    finally:
        MigrationExecutor(connection).migrate(leaf_nodes)


@pytest.mark.django_db(transaction=True)
def test_saving_while_device_leaves_cannot_resurrect_layout(bench, operator, monkeypatch):
    monkeypatch.setattr("core.websocket.publish_service._publish", lambda *args: None)
    placement = assign(bench)
    original = get_layout(client_for(operator), bench)
    start = Barrier(2, timeout=15)

    def request(action):
        close_old_connections()
        try:
            client = client_for(operator)
            start.wait()
            if action == "remove":
                return client.delete(f"/api/labs/equipment/{placement.equipment_id}/placement").status_code
            return save(client, bench, original, item(placement, at(500, 300))).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        remove, arrange = [pool.submit(request, action) for action in ("remove", "arrange")]
        assert remove.result(timeout=20) == 204
        assert arrange.result(timeout=20) in {200, 409}
    assert get_layout(client_for(operator), bench)["items"] == []
    placement.refresh_from_db()
    assert placement.unassigned_at is not None
    assert (placement.layout_x_mm, placement.layout_y_mm, placement.layout_level) == (None, None, None)
