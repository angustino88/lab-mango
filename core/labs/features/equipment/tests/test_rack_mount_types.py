"""Rack mount details: mount type, 0U side channels, unit depth and sharing a unit on both faces."""

import pytest
from django.core.exceptions import ValidationError

from core.labs.features.equipment.public import PlaceEquipmentInput, place_equipment
from core.labs.features.resource_mappings.queries import get_resource_mapping
from core.labs.features.visual_models.application import store_asset
from core.labs.features.visual_models.contracts import AssetDetails
from core.labs.features.visual_models.tests.test_library import glb
from core.labs.models import Equipment, Room, Station
from tests.factories import ComputingEquipmentFactory, UserFactory

pytestmark = pytest.mark.django_db


class MemoryStorage:
    def save(self, content: bytes) -> str:
        return "visual_models/test.glb"

    def delete(self, name: str) -> None:
        pass


@pytest.fixture
def actor():
    return UserFactory.create(is_superuser=True)


@pytest.fixture
def rack():
    room = Room.objects.create(sku="RM-R", name="Rack room")
    # 1070 mm deep: 950 mm usable after the 120 mm for posts, doors and cables.
    return Station.objects.create(sku="RM-S", name="Rack", room=room, rack_units=42, width_mm=600, depth_mm=1070)


def _mount(actor, rack, unit=10, height=1, face="front", **mount):
    equipment = ComputingEquipmentFactory.create()
    return place_equipment(
        PlaceEquipmentInput(
            equipment_id=equipment.pk,
            station_id=rack.pk,
            rack_unit=unit,
            rack_unit_height=height,
            rack_face=face,
            **mount,
        ),
        actor=actor,
    )


def _error(call) -> dict:
    with pytest.raises(ValidationError) as error:
        call()
    return error.value.message_dict


def test_mount_type_defaults_to_rails_and_details_are_stored(actor, rack):
    rails = _mount(actor, rack, unit=1)
    shelf = _mount(actor, rack, unit=3, mount_type="shelf", depth_mm=400, shelf_offset_mm=50)
    assert (rails.rack_mount_type, rails.rack_depth_mm) == ("rails", None)
    assert (shelf.rack_mount_type, shelf.rack_depth_mm, shelf.rack_shelf_offset_mm) == ("shelf", 400, 50)


@pytest.mark.parametrize(
    ("mount", "field"),
    [
        ({"mount_type": "zero_u"}, "zero_u_side"),
        ({"mount_type": "rails", "zero_u_side": "left"}, "zero_u_side"),
        ({"mount_type": "rails", "shelf_offset_mm": 20}, "shelf_offset_mm"),
        ({"mount_type": "hook"}, "mount_type"),
        ({"depth_mm": 1000}, "depth_mm"),  # deeper than the 950 mm usable
    ],
)
def test_invalid_mount_details_are_refused(actor, rack, mount, field):
    assert field in _error(lambda: _mount(actor, rack, **mount))


def test_mount_details_need_a_rack_position(actor, rack):
    equipment = ComputingEquipmentFactory.create()
    assert "mount_type" in _error(
        lambda: place_equipment(
            PlaceEquipmentInput(equipment_id=equipment.pk, station_id=rack.pk, mount_type="rails"), actor=actor
        )
    )


def test_units_on_one_face_never_share_a_unit(actor, rack):
    _mount(actor, rack, unit=10, height=2, depth_mm=300)
    assert "rack_unit" in _error(lambda: _mount(actor, rack, unit=11, depth_mm=300))


def test_half_depth_units_share_a_unit_on_opposite_faces(actor, rack):
    _mount(actor, rack, unit=10, height=2, face="front", depth_mm=450)
    rear = _mount(actor, rack, unit=11, face="rear", depth_mm=500)  # 450 + 500 = 950 mm: just fits
    assert rear.rack_face == "rear"


@pytest.mark.parametrize(
    ("front", "rear"),
    [
        ({"depth_mm": 600}, {"depth_mm": 400}),  # 1000 mm > 950 mm
        ({}, {"depth_mm": 300}),  # the front unit's depth is unknown
        ({"depth_mm": 300}, {}),
        ({"mount_type": "shelf", "depth_mm": 400, "shelf_offset_mm": 200}, {"depth_mm": 400}),  # offset counts
    ],
)
def test_opposite_faces_need_known_depths_that_fit(actor, rack, front, rear):
    _mount(actor, rack, unit=10, face="front", **front)
    assert "rack_unit" in _error(lambda: _mount(actor, rack, unit=10, face="rear", **rear))


def test_opposite_faces_need_a_known_rack_depth(actor, rack):
    Station.objects.filter(pk=rack.pk).update(depth_mm=None)
    rack.refresh_from_db()
    _mount(actor, rack, unit=10, face="front", depth_mm=300)
    assert "rack_unit" in _error(lambda: _mount(actor, rack, unit=10, face="rear", depth_mm=300))


def test_zero_u_units_use_side_channels_not_rack_units(actor, rack):
    _mount(actor, rack, unit=1, height=42, face="front")  # fills every unit on the front
    left = _mount(actor, rack, unit=1, height=20, face="rear", mount_type="zero_u", zero_u_side="left")
    right = _mount(actor, rack, unit=1, height=20, face="rear", mount_type="zero_u", zero_u_side="right")
    assert (left.rack_zero_u_side, right.rack_zero_u_side) == ("left", "right")
    assert "rack_unit" in _error(
        lambda: _mount(actor, rack, unit=15, height=10, face="rear", mount_type="zero_u", zero_u_side="left")
    )
    assert "rack_unit" in _error(
        lambda: _mount(actor, rack, unit=43, height=1, face="rear", mount_type="zero_u", zero_u_side="right")
    )


def test_room_mapping_sends_mount_details_and_counts_shared_units_once(actor, rack):
    _mount(actor, rack, unit=10, height=2, face="front", depth_mm=450)
    _mount(actor, rack, unit=10, height=1, face="rear", depth_mm=400)
    _mount(actor, rack, unit=1, height=20, face="rear", mount_type="zero_u", zero_u_side="left")

    data = get_resource_mapping(resource_type="rooms", resource_id=rack.room_id)["data"]

    [row] = data["stations"]
    assert row["capacity"]["rack_units_used"] == 2
    details = sorted(
        (item["rack_unit"], item["rack_face"], item["mount_type"], item["zero_u_side"], item["depth_mm"])
        for item in row["rack"]
    )
    assert details == [
        (1, "rear", "zero_u", "left", None),
        (10, "front", "rails", None, 450),
        (10, "rear", "rails", None, 400),
    ]
    assert all("visual_model_id" in item and "shelf_offset_mm" in item for item in row["rack"])


def test_room_read_sends_the_asset_of_a_rack_item_model(actor, rack):
    asset, _ = store_asset(glb(), AssetDetails(name="Server 1U"), storage=MemoryStorage())
    placement = _mount(actor, rack, unit=5)
    Equipment.objects.filter(pk=placement.equipment_id).update(visual_model=asset)

    data = get_resource_mapping(resource_type="rooms", resource_id=rack.room_id)["data"]

    [item] = data["stations"][0]["rack"]
    assert item["visual_model_id"] == asset.pk
    assert asset.pk in {model["id"] for model in data["visual_models"]}
