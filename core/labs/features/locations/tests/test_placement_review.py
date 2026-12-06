"""Placement review: floor geometry rules and the room placement-review endpoint."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.features.locations.rooms.queries.placement import (
    Footprint,
    Placed,
    clear_distance,
    grid_location,
    overlaps,
    review,
    wall_distance,
)
from core.labs.models import (
    ContainmentZoneType,
    DcimContainmentZone,
    DcimInfrastructureNode,
    DcimNodeKind,
    Room,
    RoomSlot,
    Station,
)
from tests.factories import UserFactory, grant_labs_role


def rack(station_id: int, x: float, y: float, degrees: float = 0, *, is_rack: bool = True) -> Placed:
    return Placed(
        station_id=station_id,
        name=f"Rack {station_id}",
        slot_id=station_id,
        slot_code=f"S{station_id}",
        is_rack=is_rack,
        footprint=Footprint(x=x, y=y, width=600, depth=1200, degrees=degrees),
    )


def codes(item: Placed) -> set[str]:
    return {finding.code for finding in item.findings}


# --- Geometry -------------------------------------------------------------------------------------------------


def test_front_points_to_the_front_of_the_room_at_zero_and_turns_clockwise():
    assert Footprint(0, 0, 600, 1200, 0).front == pytest.approx((0, 1))
    assert Footprint(0, 0, 600, 1200, 180).front == pytest.approx((0, -1))
    assert Footprint(0, 0, 600, 1200, 90).front == pytest.approx((-1, 0))


def test_bayed_racks_touch_without_overlapping():
    assert not overlaps(Footprint(300, 600, 600, 1200, 0), Footprint(900, 600, 600, 1200, 0))
    assert overlaps(Footprint(300, 600, 600, 1200, 0), Footprint(800, 600, 600, 1200, 0))
    # Turned rectangles: the bounding boxes overlap in both cases, the footprints only in the first.
    assert overlaps(Footprint(0, 0, 600, 1200, 45), Footprint(500, 500, 600, 600, 0))
    assert not overlaps(Footprint(0, 0, 600, 1200, 45), Footprint(700, 700, 600, 600, 0))


def test_clear_distance_only_counts_obstacles_in_the_corridor_the_face_sweeps():
    subject = Footprint(1000, 1000, 600, 1200, 0)  # front face at y=1600
    assert clear_distance(subject, Footprint(1000, 3400, 600, 1200, 180)) == pytest.approx(1200)
    assert clear_distance(subject, Footprint(1000, -800, 600, 1200, 0), behind=True) == pytest.approx(600)
    assert clear_distance(subject, Footprint(1600, 3400, 600, 1200, 0)) is None  # beside the corridor, bayed edge
    assert clear_distance(subject, Footprint(1000, -800, 600, 1200, 0)) is None  # behind, not in front


def test_wall_distance_and_grid_location():
    subject = Footprint(1500, 2000, 600, 1200, 0)
    assert wall_distance(subject, (6000, 5000)) == pytest.approx(2400)
    assert wall_distance(subject, (6000, 5000), behind=True) == pytest.approx(1400)
    assert grid_location(subject) == "AC03"  # back-left corner (1200, 1400): third tile across, third back to front
    assert grid_location(Footprint(26 * 600 + 300, 300, 600, 600, 0)) == "BA01"


# --- Rules ----------------------------------------------------------------------------------------------------


def test_rows_facing_the_same_way_breathe_each_others_exhaust():
    back, front = rack(1, 3000, 3000), rack(2, 3000, 5400)
    review([back, front], room_size=(8000, 9000))
    assert "intake_faces_exhaust" in codes(back)
    assert next(f for f in back.findings if f.code == "intake_faces_exhaust").related_station_id == 2
    assert "intake_faces_exhaust" not in codes(front)


def test_hot_and_cold_aisle_rows_pass():
    # Row 1 faces row 2 across a 1200 mm cold aisle; both back onto 1200 mm or more.
    row_1 = [rack(index, 2000 + index * 600, 2400, 0) for index in range(3)]
    row_2 = [rack(10 + index, 2000 + index * 600, 4800, 180) for index in range(3)]
    placed = review([*row_1, *row_2], room_size=(6000, 7200))
    assert all(not item.findings for item in placed), [item.findings for item in placed]
    assert {item.front_clearance_mm for item in placed} == {1200}
    assert {item.rear_clearance_mm for item in placed} == {1800}


def test_clearances_against_walls_and_aisle_widths():
    tight = rack(1, 3000, 1000)  # rear face at y=400, front at 1600
    review([tight, rack(2, 3000, 2600, 180)], room_size=(6000, 6000))  # fronts 400 mm apart
    assert {"rear_clearance", "front_clearance"} <= codes(tight)
    assert tight.rear_clearance_mm == 400 and tight.front_clearance_mm == 400

    narrow = rack(3, 3000, 2000)
    review([narrow, rack(4, 3000, 4000, 180)], room_size=(6000, 7000))  # fronts at 2600 and 3400: 800 mm
    assert "front_clearance" in codes(narrow)

    roomy_but_short_of_tia = rack(5, 3000, 2000)
    review([roomy_but_short_of_tia, rack(6, 3000, 4200, 180)], room_size=(6000, 7000))  # 1000 mm cold aisle
    assert codes(roomy_but_short_of_tia) == {"narrow_cold_aisle"}


def test_benches_are_not_held_to_rack_airflow_or_rear_rules():
    bench = rack(1, 3000, 600, is_rack=False)  # back against the wall
    review([bench, rack(2, 3000, 3000, 0, is_rack=False)], room_size=(6000, 6000))
    assert codes(bench) == set()


def test_outside_room_overlap_and_rotation():
    outside, a, b = rack(1, 200, 3000), rack(2, 3000, 3000), rack(3, 3100, 3000)
    turned = rack(4, 5000, 5000, 30)
    review([outside, a, b, turned], room_size=(8000, 8000))
    assert "outside_room" in codes(outside)
    assert "overlap" in codes(a) and "overlap" in codes(b)
    assert "off_grid_rotation" in codes(turned)


def test_unmeasured_slot_is_reported_without_other_checks():
    item = Placed(station_id=1, name="Bench", slot_id=1, slot_code="R1C1", is_rack=False, footprint=None)
    review([item], room_size=None)
    assert codes(item) == {"unmeasured"} and item.front_clearance_mm is None


# --- Endpoint -------------------------------------------------------------------------------------------------


def _client(role: str | None) -> APIClient:
    user: Any = UserFactory()
    if role:
        grant_labs_role(user, role)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def hall():
    """Two rows of two racks, both rows facing the front of the room (the common mistake), and a UPS."""
    room = Room.objects.create(
        sku="PLC-1",
        name="Placement Hall",
        layout_rows=2,
        layout_columns=3,
        width_m=Decimal("8.000"),
        length_m=Decimal("9.000"),
    )
    stations = []
    for row in range(2):
        for col in range(2):
            slot = RoomSlot.objects.create(
                room=room,
                row_index=row,
                col_index=col,
                slot_code=f"R{row}C{col}",
                x_mm=2700 + col * 600,
                y_mm=2400 + row * 3000,
                width_mm=600,
                depth_mm=1200,
            )
            stations.append(
                Station.objects.create(
                    sku=f"PLC-RACK-{row}{col}",
                    name=f"Rack {row}{col}",
                    room=room,
                    slot=slot,
                    rack_units=42,
                    width_mm=600,
                    depth_mm=1200,
                    height_mm=2000,
                )
            )
    free = RoomSlot.objects.create(
        room=room,
        row_index=0,
        col_index=2,
        slot_code="R0C2",
        x_mm=4500,
        y_mm=2400,
        width_mm=600,
        depth_mm=1200,
    )
    return room, stations, free


@pytest.mark.django_db
def test_endpoint_reviews_the_room_and_previews_a_turn(hall):
    room, stations, _free = hall
    client = _client("coord")
    url = f"/api/labs/rooms/{room.pk}/placement-review"

    data = client.get(url).json()["data"]
    assert data["is_room_measured"] is True and data["tile_mm"] == 600
    by_id = {item["station_id"]: item for item in data["stations"]}
    back_row = by_id[stations[0].pk]
    assert back_row["grid_location"] == "AE04"  # back-left corner (2400, 1800)
    assert back_row["front_clearance_mm"] == 1800
    assert [f["code"] for f in back_row["findings"]] == ["intake_faces_exhaust"]
    assert data["summary"]["warning_count"] == 2

    # Turning a front-row rack to face the back row puts the fronts across a cold aisle.
    turned = client.get(
        url, {"station_id": stations[2].pk, "slot_id": stations[2].slot_id, "orientation_degrees": 180}
    )
    preview = turned.json()["data"]
    assert preview["preview_station_id"] == stations[2].pk
    by_id = {item["station_id"]: item for item in preview["stations"]}
    assert by_id[stations[0].pk]["findings"] == []
    assert by_id[stations[2].pk]["orientation_degrees"] == 180
    # Nothing was saved.
    stations[2].refresh_from_db()
    assert stations[2].orientation_degrees == 0


@pytest.mark.django_db
def test_endpoint_previews_a_move_and_rejects_bad_previews(hall):
    room, stations, free = hall
    client = _client("coord")
    url = f"/api/labs/rooms/{room.pk}/placement-review"
    DcimInfrastructureNode.objects.create(
        room=room,
        code="UPS-A",
        name="UPS",
        kind=DcimNodeKind.UPS,
        position_x_mm=4500,
        position_y_mm=600,
        width_mm=900,
        depth_mm=900,
        orientation_degrees=0,
    )
    DcimContainmentZone.objects.create(
        room=room,
        code="HAC-01",
        name="Hot aisle",
        zone_type=ContainmentZoneType.HOT_AISLE,
        x_mm=4000,
        y_mm=3900,
        width_mm=6000,
        depth_mm=1400,
    )

    moved = client.get(url, {"station_id": stations[1].pk, "slot_id": free.pk}).json()["data"]
    item = next(entry for entry in moved["stations"] if entry["station_id"] == stations[1].pk)
    found = {f["code"] for f in item["findings"]}
    assert item["slot_id"] == free.pk
    assert {"electrical_working_space", "intake_in_hot_aisle"} <= found

    taken = client.get(url, {"station_id": stations[1].pk, "slot_id": stations[0].slot_id})
    assert taken.status_code == 422
    assert client.get(url, {"station_id": stations[1].pk}).status_code == 422
    assert client.get(url, {"nope": 1}).status_code == 400
    assert client.get(f"/api/labs/rooms/{room.pk + 999}/placement-review").status_code == 404


@pytest.mark.django_db
def test_moves_that_cannot_happen_on_a_real_floor_are_refused(hall):
    room, stations, free = hall
    client = _client("coord")

    def place(station, **body):
        return client.post(f"/api/labs/stations/{station.pk}/actions/place", body, format="json")

    # A slot surveyed half a rack into Rack 00 and Rack 01.
    overlapping = RoomSlot.objects.create(
        room=room,
        row_index=1,
        col_index=2,
        slot_code="R1C2",
        x_mm=3000,
        y_mm=2400,
        width_mm=600,
        depth_mm=1200,
    )
    refused = place(stations[3], room_id=room.pk, slot_id=overlapping.pk)
    assert refused.status_code == 409
    assert "overlap Rack 00" in str(refused.json())

    # A free spot inside the room is fine; turning the rack so it crosses the wall is refused.
    assert place(stations[3], room_id=room.pk, slot_id=free.pk).status_code == 200
    turned = place(stations[3], orientation_degrees=90)
    assert turned.status_code == 200  # 1200 mm deep across X at x=4500: still inside an 8 m room

    edge = RoomSlot.objects.get(pk=free.pk)
    edge.x_mm = 7600
    edge.save(update_fields=["x_mm"])
    stations[3].refresh_from_db()
    assert place(stations[3], orientation_degrees=0).status_code == 200  # 600 mm wide at 7600: inside
    crossing = place(stations[3], orientation_degrees=90)  # 1200 mm across X at 7600: past the 8 m wall
    assert crossing.status_code == 409
    assert "past the room's walls" in str(crossing.json())
