"""Room geometry, raised-floor tiles, floor load, and DCIM node models in the room reads."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from core.labs.features.locations.rooms.geometry import (
    InvalidRoomGeometry,
    validate_floor_tiles,
    validate_room_geometry,
)
from core.labs.models import DcimNodeKind, Room
from core.labs.models.visual_models import VisualModelAsset
from tests.factories import UserFactory, grant_labs_role

WALLS = {
    "schema_version": 1,
    "walls": [
        {
            "from": [0, 0],
            "to": [12000, 0],
            "thickness_mm": 250,
            "openings": [
                {"kind": "window", "offset_mm": 6000, "width_mm": 1500},
                {"kind": "double_door", "offset_mm": 1000, "width_mm": 1800},
            ],
        },
        {"from": [12000, 0], "to": [12000, 9000]},
    ],
    "columns": [{"x_mm": 6000, "y_mm": 4500, "width_mm": 600, "depth_mm": 600}],
}
TILES = {
    "schema_version": 1,
    "tiles": [
        {"col": 3, "row": 1, "kind": "perforated", "open_percent": 40},
        {"col": 1, "row": 1, "kind": "grate"},
        {"col": 0, "row": 0, "kind": "solid"},
        {"col": 5, "row": 0, "kind": "cutout"},
    ],
}


def test_geometry_is_normalized():
    normalized = validate_room_geometry(WALLS)
    first, second = normalized["walls"]
    # Openings sorted along the wall, defaults filled in.
    assert [o["kind"] for o in first["openings"]] == ["double_door", "window"]
    assert first["openings"][0] == {
        "kind": "double_door",
        "offset_mm": 1000,
        "width_mm": 1800,
        "sill_mm": 0,
        "height_mm": 2100,
    }
    assert first["openings"][1]["sill_mm"] == 900 and first["openings"][1]["height_mm"] == 1200
    assert second["thickness_mm"] == 200 and second["openings"] == []
    assert validate_room_geometry({}) == {} and validate_room_geometry(None) == {}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema_version": 2}, "schema_version"),
        ({"walls": [{"from": [0, 0], "to": [50, 0]}]}, "100 mm"),
        (
            {
                "walls": [
                    {
                        "from": [0, 0],
                        "to": [2000, 0],
                        "openings": [{"kind": "door", "offset_mm": 1500, "width_mm": 900}],
                    }
                ]
            },
            "past the end",
        ),
        (
            {
                "walls": [
                    {
                        "from": [0, 0],
                        "to": [5000, 0],
                        "openings": [
                            {"kind": "door", "offset_mm": 0, "width_mm": 900},
                            {"kind": "door", "offset_mm": 500, "width_mm": 900},
                        ],
                    }
                ]
            },
            "overlap",
        ),
        (
            {
                "walls": [
                    {"from": [0, 0], "to": [5000, 0], "openings": [{"kind": "hatch", "offset_mm": 0, "width_mm": 900}]}
                ]
            },
            "kind",
        ),
        ({"columns": [{"x_mm": 0, "y_mm": 0, "width_mm": 50, "depth_mm": 600}]}, "width_mm"),
        ({"walls": [{"from": [0.5, 0], "to": [5000, 0]}]}, "whole number"),
    ],
)
def test_geometry_refuses_bad_input(change, message):
    with pytest.raises(InvalidRoomGeometry, match=message):
        validate_room_geometry({**WALLS, **change})


def test_floor_tiles_keep_only_special_tiles_in_row_order():
    normalized = validate_floor_tiles(TILES)
    assert normalized["tile_mm"] == 600
    assert normalized["tiles"] == [
        {"col": 5, "row": 0, "kind": "cutout"},
        {"col": 1, "row": 1, "kind": "grate", "open_percent": 56},
        {"col": 3, "row": 1, "kind": "perforated", "open_percent": 40},
    ]
    with pytest.raises(InvalidRoomGeometry, match="repeats"):
        validate_floor_tiles({"schema_version": 1, "tiles": [{"col": 0, "row": 0, "kind": "grate"}] * 2})
    with pytest.raises(InvalidRoomGeometry, match="only applies"):
        validate_floor_tiles(
            {"schema_version": 1, "tiles": [{"col": 0, "row": 0, "kind": "cutout", "open_percent": 20}]}
        )
    with pytest.raises(InvalidRoomGeometry, match="tile_mm"):
        validate_floor_tiles({"schema_version": 1, "tile_mm": 700, "tiles": []})


def _client() -> APIClient:
    user: Any = UserFactory()
    grant_labs_role(user, "coord")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
def test_room_api_stores_normalized_geometry_and_the_mapping_sends_it():
    room = Room.objects.create(sku="GEO-R-1", name="Geometry room", layout_rows=2, layout_columns=2)
    client = _client()
    response = client.patch(
        f"/api/labs/rooms/{room.pk}",
        {"geometry": WALLS, "floor_tiles": TILES, "floor_load_kn_m2": "12.50", "usable_height_m": "3.200"},
        format="json",
    )
    assert response.status_code == 200, response.json()
    body = response.json()["data"]
    assert body["geometry"] == validate_room_geometry(WALLS)
    assert body["floor_tiles"]["tiles"][0] == {"col": 5, "row": 0, "kind": "cutout"}
    assert body["floor_load_kn_m2"] == "12.50"

    bad = client.patch(f"/api/labs/rooms/{room.pk}", {"geometry": {"schema_version": 1, "walls": "x"}}, format="json")
    assert bad.status_code == 422

    mapped = client.get(f"/api/labs/rooms/{room.pk}/mapping").json()["data"]["rooms"][0]
    assert mapped["geometry"] == validate_room_geometry(WALLS)
    assert mapped["floor_tiles"] == validate_floor_tiles(TILES)
    assert mapped["floor_load_kn_m2"] == "12.50" and mapped["usable_height_m"] == "3.200"


@pytest.mark.django_db
@override_settings(MINIO_ENABLED=False)
def test_dcim_nodes_take_a_model_and_the_topology_sends_its_asset():
    room = Room.objects.create(sku="GEO-R-2", name="Node room")
    asset = VisualModelAsset.objects.create(name="Cooler", file="models/cooler.glb", sha256="c" * 64, size=1)
    client = _client()
    created = client.post(
        f"/api/labs/rooms/{room.pk}/dcim-nodes",
        {"code": "IRC-1", "name": "In-row cooler 1", "kind": DcimNodeKind.IN_ROW_COOLER, "visual_model_id": asset.pk},
        format="json",
    )
    assert created.status_code == 201, created.json()
    assert created.json()["data"]["visual_model_id"] == asset.pk
    missing = client.post(
        f"/api/labs/rooms/{room.pk}/dcim-nodes",
        {"code": "LEAK-1", "name": "Leak sensor", "kind": DcimNodeKind.LEAK_SENSOR, "visual_model_id": 999999},
        format="json",
    )
    assert missing.status_code == 422
    topology = client.get(f"/api/labs/rooms/{room.pk}/dcim-topology").json()["data"]
    assert [m["id"] for m in topology["visual_models"]] == [asset.pk]
    assert topology["visual_models"][0]["url"]
