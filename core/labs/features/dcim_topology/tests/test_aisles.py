"""Aisle zones derived from rack rows, and the bootstrap that draws them."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from rest_framework.test import APIClient

from core.labs.features.dcim_topology.application.aisles import COLD, HOT, AisleZone, Rack, derive_aisle_zones
from core.labs.models import ContainmentZoneType, DcimContainmentZone, Room, RoomSlot, Station
from tests.factories import UserFactory, grant_labs_role


def row(y: float, degrees: int, *, count: int = 4, x0: float = 3000, depth: float = 1200) -> list[Rack]:
    """Racks bayed side by side (600 mm wide) along X."""
    return [Rack(x0 + index * 600, y, 600, depth, degrees) for index in range(count)]


def by_type(zones: list[AisleZone], zone_type: str) -> list[AisleZone]:
    return [zone for zone in zones if zone.zone_type == zone_type]


def test_rows_facing_each_other_share_a_contained_cold_aisle():
    # Row 1 faces the front of the room; row 2 faces back: fronts 1200 mm apart (y 3000 to 4200).
    zones = derive_aisle_zones([*row(2400, 0), *row(4800, 180)], (10000, 8000))
    cold = by_type(zones, COLD)
    assert cold == [AisleZone(COLD, 3900, 3600, 2400, 1200, True)]
    # Each rear opens onto the perimeter: open hot zones, 1.2 m deep.
    assert by_type(zones, HOT) == [
        AisleZone(HOT, 3900, 1200, 2400, 1200, False),
        AisleZone(HOT, 3900, 6000, 2400, 1200, False),
    ]


def test_rows_back_to_back_share_a_hot_aisle_and_open_cold_fronts():
    zones = derive_aisle_zones([*row(2400, 180), *row(4800, 0)], (10000, 8000))
    assert by_type(zones, HOT) == [AisleZone(HOT, 3900, 3600, 2400, 1200, False)]
    assert [(zone.y_mm, zone.depth_mm, zone.is_enclosed) for zone in by_type(zones, COLD)] == [
        (1200, 1200, False),
        (6000, 1200, False),
    ]


def test_rows_facing_the_same_way_get_no_zone_between_them():
    zones = derive_aisle_zones([*row(3000, 0), *row(7000, 0)], (12000, 10000))
    # Back row: hot behind it, nothing in front (it faces the front row's rear). Front row: cold in front only.
    assert [(zone.zone_type, zone.y_mm) for zone in zones] == [(COLD, 8200), (HOT, 1800)]


def test_perimeter_zones_stop_at_the_wall_and_rows_split_at_wide_gaps():
    zones = derive_aisle_zones(row(900, 0, count=2), (6000, 6000))
    hot = by_type(zones, HOT)
    assert hot == [AisleZone(HOT, 3300, 150, 1200, 300, False)]  # rear face at 300 mm, wall at 0

    split = derive_aisle_zones([*row(2400, 0, count=2, x0=1000), *row(2400, 0, count=2, x0=5000)], (8000, 6000))
    assert len(by_type(split, COLD)) == 2  # 2.8 m gap along the row: two rows, two zones


def test_sideways_rows_and_off_grid_racks():
    zones = derive_aisle_zones(
        [Rack(2400, 3000 + index * 600, 600, 1200, 270) for index in range(3)]
        + [Rack(4800, 3000 + index * 600, 600, 1200, 90) for index in range(3)],
        (8000, 8000),
    )
    assert by_type(zones, COLD)[0] == AisleZone(COLD, 3600, 3600, 1200, 1800, True)
    assert derive_aisle_zones([Rack(3000, 3000, 600, 1200, 45)], (8000, 8000)) == []


@pytest.mark.django_db
def test_bootstrap_draws_containment_from_the_racks():
    room = Room.objects.create(
        sku="AISLE-1",
        name="Aisle Hall",
        layout_rows=2,
        layout_columns=3,
        width_m=Decimal("10.000"),
        length_m=Decimal("8.000"),
    )
    for row_index, (y, degrees) in enumerate(((2400, 0), (4800, 180))):
        for col in range(3):
            slot = RoomSlot.objects.create(
                room=room,
                row_index=row_index,
                col_index=col,
                slot_code=f"R{row_index}C{col}",
                x_mm=3300 + col * 600,
                y_mm=y,
                width_mm=600,
                depth_mm=1200,
                orientation_degrees=degrees,
            )
            Station.objects.create(
                sku=f"AISLE-{row_index}{col}",
                name=f"Rack {row_index}{col}",
                room=room,
                slot=slot,
                rack_units=42,
                width_mm=600,
                depth_mm=1200,
            )
    user: Any = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        f"/api/labs/rooms/{room.pk}/dcim-topology/actions/bootstrap", {"is_replace": False}, format="json"
    )
    assert response.status_code == 200, response.json()
    zones = {zone.code: zone for zone in DcimContainmentZone.objects.filter(room=room)}
    assert set(zones) == {"CAC-01", "HA-01", "HA-02"}
    cold = zones["CAC-01"]
    assert (cold.zone_type, cold.x_mm, cold.y_mm, cold.width_mm, cold.depth_mm, cold.is_enclosed) == (
        ContainmentZoneType.COLD_AISLE,
        3900,
        3600,
        1800,
        1200,
        True,
    )

    # The placement review agrees: every rack draws from the cold aisle, none from a hot one.
    review = client.get(f"/api/labs/rooms/{room.pk}/placement-review").json()["data"]
    codes = {finding["code"] for station in review["stations"] for finding in station["findings"]}
    assert not codes & {"intake_in_hot_aisle", "exhaust_into_cold_aisle", "intake_faces_exhaust"}
