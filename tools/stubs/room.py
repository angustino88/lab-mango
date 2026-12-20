"""Seed a stub DCIM room: a furnished embedded systems lab for the 3D room view.

The room in ``room.json`` is 9 x 7 m with walls, a door, a window and perforated floor tiles. Its stations are the
built-in reference models: the mobile embedded test rack, two lab workbenches, an ESD assembly table, a two-tier
instrument bench, storage and dry cabinets, a tool drawer cabinet, a pegboard, server and network racks, the HIL
cabinet and a mobile HIL cart. Each holds equipment drawn with its own model (monitors, PCs, keyboards, mice,
Vector interfaces, a TRACE32 debugger, power supplies, oscilloscopes, DUTs and boards) at a position on its tier,
in a storage compartment, or at a rack unit.

Runs inside Django with the same guard as the other stubs (``ENTRA_STUB_ISSUER_ENABLED`` in DEBUG) and touches only
``STUB-ROOM-`` rows. Every write goes through the features' own commands (rooms, stations, benches, equipment
placement, bench and storage layouts), so their validation and race guards apply. Equipment rows are created the
way ``lab.py`` and ``tests/factories.py`` create them, because labs has no public command for that.

    python -m tools.stubs room seed     # safe to rerun; adds the reference models to the library when missing
    python -m tools.stubs room list     # stub key -> id for the room, its stations and benches
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from tools.stubs.common import ROOM_FILE
from tools.stubs.identities import setup_django
from tools.stubs.lab import require_stub_mode

SKU_PREFIX = "STUB-ROOM-"


def _sku(key: str) -> str:
    return f"{SKU_PREFIX}{key.upper()}"


@dataclass
class SeedReport:
    created: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)

    def note(self, key: str, created: bool) -> None:
        (self.created if created else self.unchanged).append(key)


def load_spec(path: Path = ROOM_FILE) -> dict[str, Any]:
    return json.loads(path.read_text())


def reference_keys(spec: dict[str, Any]) -> set[str]:
    """Every built-in model the room uses."""
    return {station["model"] for station in spec["stations"]} | {
        device["model"] for device in spec["devices"].values()
    }


def ensure_reference_models(keys: set[str], *, storage=None) -> list[str]:
    """Add the built-in models to the library when any is missing. Returns the keys that were missing."""
    from core.labs.features.visual_models.public import seed_reference_models
    from core.labs.models import VisualModelAsset

    present = set(VisualModelAsset.objects.filter(reference_key__in=keys).values_list("reference_key", flat=True))
    missing = sorted(keys - present)
    if missing:
        seed_reference_models(storage=storage, assign_defaults=False)
    return missing


def seed(path: Path = ROOM_FILE, *, storage=None) -> SeedReport:
    """Create what is missing and put every device where ``room.json`` says. Idempotent."""
    from django.db import transaction

    require_stub_mode()
    spec = load_spec(path)
    unknown = ensure_reference_models(reference_keys(spec), storage=storage)
    from core.labs.models import VisualModelAsset

    still_missing = set(unknown) - set(
        VisualModelAsset.objects.filter(reference_key__in=unknown).values_list("reference_key", flat=True)
    )
    if still_missing:
        raise ValueError(f"No built-in model named: {', '.join(sorted(still_missing))}")

    report = SeedReport()
    with transaction.atomic():
        room = _room(spec["room"], report)
        slots = _room_slots(room, spec["stations"], spec.get("spare_slots", []))
        devices = _Devices(spec["devices"], report)
        for station_spec, slot in zip(spec["stations"], slots, strict=True):
            station = _station(room, slot, station_spec, report)
            for item in station_spec.get("rack", []):
                _mount(station, item, devices)
            if station_spec.get("storage"):
                _store(station, station_spec["storage"], devices)
            if station_spec.get("bench"):
                bench = _bench(station, station_spec, report)
                _arrange(bench, station_spec["bench"]["items"], devices)
    return report


# Room and floor plan ----------------------------------------------------------------------------------------


def _room(spec: dict[str, Any], report: SeedReport):
    from core.labs.features.locations.public import create_room, generate_room_slots, update_room
    from core.labs.features.locations.rooms.geometry import validate_floor_tiles, validate_room_geometry
    from core.labs.models import Room

    fields = {
        "name": spec["name"],
        "width_m": Decimal(spec["width_mm"]) / 1000,
        "length_m": Decimal(spec["length_mm"]) / 1000,
        "usable_height_m": Decimal(spec["height_mm"]) / 1000,
        "floor_load_kn_m2": Decimal(spec["floor_load_kn_m2"]),
        "layout_rows": spec["layout_rows"],
        "layout_columns": spec["layout_columns"],
        "geometry": validate_room_geometry(spec["geometry"]),
        "floor_tiles": validate_floor_tiles(spec["floor_tiles"]),
    }
    room = Room.objects.filter(sku=_sku(spec["key"]), deleted_at__isnull=True).first()
    report.note(spec["key"], room is None)
    if room is None:
        room = create_room(actor=None, sku=_sku(spec["key"]), **fields)
    else:
        changed = {name: value for name, value in fields.items() if getattr(room, name) != value}
        if changed:
            room = update_room(room_id=room.pk, actor=None, **changed)
    generate_room_slots(room_id=room.pk, actor=None)
    return room


def _room_slots(room, stations: list[dict[str, Any]], spares: list[dict[str, Any]]) -> list:
    """One grid slot per station, in grid order, standing where the station stands; the rest at the spare positions.

    Every slot gets a position: the 3D view draws a room to scale only when all its slots stand on the plan.
    """
    from core.labs.features.locations.rooms.application.services import place_room_slots
    from core.labs.models import RoomSlot

    slots = list(RoomSlot.objects.filter(room=room).order_by("row_index", "col_index"))
    if len(slots) != len(stations) + len(spares):
        raise ValueError(
            f"The room grid has {len(slots)} slots for {len(stations)} stations and {len(spares)} spare positions."
        )
    used = slots[: len(stations)]
    placements = []
    for slot, place in zip(slots, [*stations, *spares], strict=True):
        x_mm, y_mm = place["at"]
        width, depth = place["size_mm"][:2]
        wanted = (x_mm, y_mm, width, depth, place["orientation"])
        if (slot.x_mm, slot.y_mm, slot.width_mm, slot.depth_mm, slot.orientation_degrees) != wanted:
            placements.append(
                {
                    "slot_id": slot.pk,
                    "x_mm": x_mm,
                    "y_mm": y_mm,
                    "width_mm": width,
                    "depth_mm": depth,
                    "orientation_degrees": place["orientation"],
                }
            )
    if placements:
        place_room_slots(room_id=room.pk, actor=None, slots=placements)
    return list(RoomSlot.objects.filter(pk__in=[slot.pk for slot in used]).order_by("row_index", "col_index"))


# Stations and benches ---------------------------------------------------------------------------------------


def _station_type(spec: dict[str, Any]):
    from core.labs.features.locations.public import create_station_type
    from core.labs.models import StationType

    existing = StationType.objects.filter(name=spec["name"]).first()
    if existing is not None:
        return existing
    options: dict[str, Any] = {"kind": spec["kind"]}
    if "default_rack_units" in spec:
        options["default_rack_units"] = spec["default_rack_units"]
    return create_station_type(actor=None, name=spec["name"], **options)


def _station(room, slot, spec: dict[str, Any], report: SeedReport):
    from core.labs.features.locations.public import create_station, place_station
    from core.labs.features.visual_models.public import select_reference_model
    from core.labs.models import Station

    station_type = _station_type(spec["type"])
    width, depth, height = spec["size_mm"]
    station = Station.objects.filter(sku=_sku(spec["key"]), deleted_at__isnull=True).first()
    report.note(spec["key"], station is None)
    if station is None:
        station = create_station(
            actor=None,
            sku=_sku(spec["key"]),
            name=spec["name"],
            type_id=station_type.pk,
            room_id=room.pk,
            slot_id=slot.pk,
            width_mm=width,
            depth_mm=depth,
            height_mm=height,
            orientation_degrees=spec["orientation"],
        )
    elif (station.room_id, station.slot_id, station.orientation_degrees) != (
        room.pk,
        slot.pk,
        spec["orientation"],
    ):
        station = place_station(
            station_id=station.pk,
            actor=None,
            room_id=room.pk,
            slot_id=slot.pk,
            orientation_degrees=spec["orientation"],
        )
    select_reference_model("stations", station.pk, spec["model"])
    station.refresh_from_db()
    return station


def _bench(station, spec: dict[str, Any], report: SeedReport):
    from core.labs.features.benches.public import create_bench
    from core.labs.features.locations.public import create_station_slot
    from core.labs.models import Bench, StationSlot

    bench_spec = spec["bench"]
    bench = Bench.objects.filter(sku=_sku(f"{spec['key']}-bench"), deleted_at__isnull=True).first()
    report.note(f"{spec['key']}-bench", bench is None)
    if bench is not None:
        return bench
    station_slot = StationSlot.objects.filter(station=station, position_index=1).first()
    if station_slot is None:
        station_slot = create_station_slot(
            station_id=station.pk, actor=None, position_index=1, slot_code="S1", label="Bench position"
        )
    fields: dict[str, Any] = {}
    if "surface_mm" in bench_spec:
        fields["surface_width_mm"], fields["surface_depth_mm"] = bench_spec["surface_mm"]
        fields["shelf_count"] = bench_spec.get("shelf_count", 0)
    return create_bench(
        actor=None,
        sku=_sku(f"{spec['key']}-bench"),
        name=bench_spec["name"],
        setup_location_id=station.pk,
        station_slot_id=station_slot.pk,
        **fields,
    )


# Equipment --------------------------------------------------------------------------------------------------


class _Devices:
    """Creates equipment from the device catalogue, one unit per stub key, drawn with its built-in model."""

    def __init__(self, catalogue: dict[str, dict[str, Any]], report: SeedReport):
        self.catalogue = catalogue
        self.report = report
        self.kinds: dict[str, Any] = {}

    def _kind(self, category_name: str):
        from django.utils.text import slugify

        from core.labs.models import EquipmentCategory, EquipmentKind

        if category_name not in self.kinds:
            category = EquipmentCategory.objects.filter(name=category_name).first()
            if category is None:
                category = EquipmentCategory.objects.create(
                    key=f"stub-{slugify(category_name)}",
                    name=category_name,
                    definition=f"{category_name} (stub room)",
                )
            kind, _ = EquipmentKind.objects.get_or_create(category=category, name=f"STUB {category_name}")
            self.kinds[category_name] = kind
        return self.kinds[category_name]

    def unit(self, key: str, device: str):
        from core.labs.features.visual_models.public import select_reference_model
        from core.labs.models import Equipment

        entry = self.catalogue[device]
        width, depth, height = entry["size_mm"]
        dimensions = {"width_mm": width, "length_mm": depth, "height_mm": height}
        equipment = Equipment.objects.filter(sku=_sku(key), deleted_at__isnull=True).first()
        self.report.note(key, equipment is None)
        if equipment is None:
            equipment = Equipment.objects.create(
                sku=_sku(key), name=entry["name"], kind=self._kind(entry["category"]), dimensions=dimensions
            )
        elif equipment.dimensions != dimensions:
            equipment.dimensions = dimensions
            equipment.save(update_fields=["dimensions"])
        select_reference_model("equipment", equipment.pk, entry["model"])
        return equipment


def _place(equipment, **target) -> None:
    from core.labs.features.equipment.public import PlaceEquipmentInput, place_equipment

    place_equipment(PlaceEquipmentInput(equipment_id=equipment.pk, **target), actor=None)


def _mount(station, item: dict[str, Any], devices: _Devices) -> None:
    equipment = devices.unit(item["key"], item["device"])
    _place(
        equipment,
        station_id=station.pk,
        rack_unit=item["unit"],
        rack_unit_height=item["height"],
        rack_face="front",
        mount_type="rails",
        depth_mm=devices.catalogue[item["device"]]["size_mm"][1],
    )


def _store(station, items: list[dict[str, Any]], devices: _Devices) -> None:
    from core.labs.features.equipment.contracts import SaveStationStorageLayoutInput
    from core.labs.features.equipment.public import get_station_storage_layout, save_station_storage_layout

    wanted = {}
    for item in items:
        equipment = devices.unit(item["key"], item["device"])
        _place(equipment, station_id=station.pk, storage_compartment=item["compartment"])
        x_mm, y_mm = item["at"]
        wanted[equipment.pk] = (
            item["compartment"],
            {"x_mm": x_mm, "y_mm": y_mm, "rotation_deg": item.get("rotation", 0)},
        )
    layout = get_station_storage_layout(station_id=station.pk)
    rows = [
        {
            "equipment_id": row["equipment_id"],
            "assignment_id": row["assignment_id"],
            # Units the room file does not name keep where they are.
            "compartment_id": wanted.get(row["equipment_id"], (row["compartment_id"], None))[0],
            "position": wanted.get(row["equipment_id"], (None, row["position"]))[1],
        }
        for row in layout["items"]
    ]
    save_station_storage_layout(
        SaveStationStorageLayoutInput(
            station_id=station.pk, version=layout["version"], revision=layout["revision"], items=tuple(rows)
        ),
        actor=None,
    )


def _arrange(bench, items: list[dict[str, Any]], devices: _Devices) -> None:
    from core.labs.features.equipment.contracts import SaveBenchLayoutInput
    from core.labs.features.equipment.public import get_bench_layout, save_bench_layout

    wanted = {}
    for item in items:
        equipment = devices.unit(item["key"], item["device"])
        _place(equipment, bench_id=bench.pk)
        x_mm, y_mm, level = item["at"]
        wanted[equipment.pk] = {"x_mm": x_mm, "y_mm": y_mm, "level": level, "rotation_deg": item.get("rotation", 0)}
    layout = get_bench_layout(bench_id=bench.pk)
    rows = [
        {
            "equipment_id": row["equipment_id"],
            "assignment_id": row["assignment_id"],
            "position": wanted.get(row["equipment_id"], row["position"]),
        }
        for row in layout["items"]
    ]
    save_bench_layout(
        SaveBenchLayoutInput(
            bench_id=bench.pk, version=layout["version"], revision=layout["revision"], items=tuple(rows)
        ),
        actor=None,
    )


# Listing and CLI --------------------------------------------------------------------------------------------


def rows(path: Path = ROOM_FILE) -> list[tuple[str, str, int]]:
    from core.labs.models import Bench, Room, Station

    require_stub_mode()
    spec = load_spec(path)
    found = []
    room = Room.objects.filter(sku=_sku(spec["room"]["key"]), deleted_at__isnull=True).values_list("pk", flat=True)
    found += [("room", spec["room"]["key"], pk) for pk in room]
    for station in spec["stations"]:
        pk = Station.objects.filter(sku=_sku(station["key"]), deleted_at__isnull=True).values_list("pk", flat=True)
        found += [("station", station["key"], value) for value in pk]
        bench = Bench.objects.filter(sku=_sku(f"{station['key']}-bench"), deleted_at__isnull=True).values_list(
            "pk", flat=True
        )
        found += [("bench", f"{station['key']}-bench", value) for value in bench]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.stubs room", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed")
    commands.add_parser("list")
    args = parser.parse_args(argv)

    setup_django()
    from core.users.public import StubIdentitiesDisabled

    try:
        if args.command == "seed":
            report = seed()
            print(f"created {len(report.created)}, unchanged {len(report.unchanged)}")
            for key in report.created:
                print(f"created   {key}")
        else:
            for kind, key, pk in rows():
                print(f"{kind:<8} {key:<20} id={pk}")
    except StubIdentitiesDisabled as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
