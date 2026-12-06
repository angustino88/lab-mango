"""Idempotent baseline 2N power-chain, cooling, cabling, and containment bootstrapper for a room."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import transaction

from core.labs.features.locations.public import station_footprint
from core.labs.models import (
    AshraeClass,
    CablePathway,
    ContainmentZoneType,
    DcimContainmentZone,
    DcimInfrastructureNode,
    DcimLinkType,
    DcimNodeKind,
    DcimTopologyLink,
    PowerFeedBus,
    Station,
)

from ..contracts import BootstrapRoomTopologyInput
from ..queries import get_room_dcim_topology
from ._locks import lock_room, notify_topology_updated
from .aisles import COLD, Rack, derive_aisle_zones


def _room_dimensions_mm(room) -> tuple[int, int]:
    """Derive effective floor width and depth in millimetres matching the 3D floor layout."""
    if room.width_m and room.length_m:
        return int(Decimal(str(room.width_m)) * 1000), int(Decimal(str(room.length_m)) * 1000)
    cols = max(2, int(room.layout_columns or 4))
    rows = max(2, int(room.layout_rows or 3))
    # Grid mode uses ~2.5 m per column/row plus perimeter margin.
    return max(6000, cols * 2500 + 2000), max(6000, rows * 2500 + 2000)


@transaction.atomic
def bootstrap_room_topology(command: BootstrapRoomTopologyInput, *, actor) -> dict[str, Any]:
    """Scaffold a baseline 2N power chain, cooling units, fiber uplinks, and aisle containment for a room.

    Race guard: locks ``Room`` row first. Idempotent when ``is_replace=False`` and the room already has
    infrastructure nodes (returns existing topology untouched).
    """
    room = lock_room(command.room_id)
    has_existing = (
        DcimInfrastructureNode.objects.filter(room_id=room.pk).exists()
        or DcimContainmentZone.objects.filter(room_id=room.pk).exists()
    )
    if has_existing and not command.is_replace:
        return get_room_dcim_topology(room_id=room.pk)

    if command.is_replace:
        DcimTopologyLink.objects.filter(room_id=room.pk).delete()
        DcimInfrastructureNode.objects.filter(room_id=room.pk).delete()
        DcimContainmentZone.objects.filter(room_id=room.pk).delete()

    acting = actor if getattr(actor, "is_authenticated", False) else None
    width_mm, depth_mm = _room_dimensions_mm(room)
    stations = list(
        Station.objects.filter(room_id=room.pk, slot__isnull=False, deleted_at__isnull=True)
        .select_related("slot")
        .order_by("slot__row_index", "slot__col_index", "pk")
    )
    station_power_total = sum(int(st.power_capacity_w or 6000) for st in stations) or 24000
    per_bus_capacity_w = max(25000, int(station_power_total * 0.8))
    per_crac_cooling_w = max(20000, int(station_power_total * 0.7))

    # Perimeter positions in room coordinates (origin = back-left corner; +X = right, +Y = front).
    left_x = 700
    right_x = max(1800, width_mm - 700)
    back_y = 700
    mid_y = depth_mm // 2
    front_y = max(1800, depth_mm - 900)

    def make_node(**kwargs) -> DcimInfrastructureNode:
        return DcimInfrastructureNode.objects.create(
            room=room,
            creator=acting,
            last_modified_by=acting,
            **kwargs,
        )

    ups_a = make_node(
        code="UPS-A",
        name="Primary UPS A-Bus",
        kind=DcimNodeKind.UPS,
        power_feed=PowerFeedBus.FEED_A,
        position_x_mm=left_x,
        position_y_mm=back_y,
        elevation_mm=0,
        width_mm=900,
        depth_mm=900,
        height_mm=2100,
        rated_power_w=int(per_bus_capacity_w * 1.2),
        is_redundant=True,
    )
    ups_b = make_node(
        code="UPS-B",
        name="Secondary UPS B-Bus",
        kind=DcimNodeKind.UPS,
        power_feed=PowerFeedBus.FEED_B,
        position_x_mm=right_x,
        position_y_mm=back_y,
        elevation_mm=0,
        width_mm=900,
        depth_mm=900,
        height_mm=2100,
        rated_power_w=int(per_bus_capacity_w * 1.2),
        is_redundant=True,
    )
    pdu_a = make_node(
        code="PDU-A1",
        name="Floor PDU Feed A",
        kind=DcimNodeKind.PDU,
        power_feed=PowerFeedBus.FEED_A,
        position_x_mm=left_x,
        position_y_mm=mid_y,
        elevation_mm=0,
        width_mm=800,
        depth_mm=800,
        height_mm=2050,
        rated_power_w=per_bus_capacity_w,
        is_redundant=True,
    )
    pdu_b = make_node(
        code="PDU-B1",
        name="Floor PDU Feed B",
        kind=DcimNodeKind.PDU,
        power_feed=PowerFeedBus.FEED_B,
        position_x_mm=right_x,
        position_y_mm=mid_y,
        elevation_mm=0,
        width_mm=800,
        depth_mm=800,
        height_mm=2050,
        rated_power_w=per_bus_capacity_w,
        is_redundant=True,
    )
    busway_a = make_node(
        code="BUS-A",
        name="Overhead Busway A",
        kind=DcimNodeKind.BUSWAY,
        power_feed=PowerFeedBus.FEED_A,
        position_x_mm=width_mm // 2,
        position_y_mm=max(1200, int(depth_mm * 0.38)),
        elevation_mm=2550,
        width_mm=max(2400, width_mm - 2200),
        depth_mm=240,
        height_mm=160,
        rated_power_w=per_bus_capacity_w,
        is_redundant=True,
    )
    busway_b = make_node(
        code="BUS-B",
        name="Overhead Busway B",
        kind=DcimNodeKind.BUSWAY,
        power_feed=PowerFeedBus.FEED_B,
        position_x_mm=width_mm // 2,
        position_y_mm=max(1800, int(depth_mm * 0.62)),
        elevation_mm=2550,
        width_mm=max(2400, width_mm - 2200),
        depth_mm=240,
        height_mm=160,
        rated_power_w=per_bus_capacity_w,
        is_redundant=True,
    )
    crac_1 = make_node(
        code="CRAC-01",
        name="Precision Cooling Unit 1",
        kind=DcimNodeKind.CRAC,
        power_feed=PowerFeedBus.FEED_A,
        position_x_mm=left_x,
        position_y_mm=front_y,
        elevation_mm=0,
        width_mm=1100,
        depth_mm=900,
        height_mm=2150,
        orientation_degrees=90,
        rated_cooling_w=per_crac_cooling_w,
        supply_air_temp_c=Decimal("18.50"),
        airflow_cfm=6500,
        is_redundant=True,
    )
    crac_2 = make_node(
        code="CRAC-02",
        name="Precision Cooling Unit 2",
        kind=DcimNodeKind.CRAC,
        power_feed=PowerFeedBus.FEED_B,
        position_x_mm=right_x,
        position_y_mm=front_y,
        elevation_mm=0,
        width_mm=1100,
        depth_mm=900,
        height_mm=2150,
        orientation_degrees=270,
        rated_cooling_w=per_crac_cooling_w,
        supply_air_temp_c=Decimal("18.50"),
        airflow_cfm=6500,
        is_redundant=True,
    )
    core_switch = make_node(
        code="MDF-CORE",
        name="Core Fiber Patch & Spine Switch",
        kind=DcimNodeKind.PATCH_PANEL,
        power_feed=PowerFeedBus.DUAL,
        position_x_mm=width_mm // 2,
        position_y_mm=back_y,
        elevation_mm=0,
        width_mm=800,
        depth_mm=900,
        height_mm=2100,
        rated_power_w=4000,
        is_redundant=True,
    )
    make_node(
        code="TRAY-01",
        name="Central Overhead Fiber Ladder Tray",
        kind=DcimNodeKind.CABLE_TRAY,
        power_feed=PowerFeedBus.NONE,
        position_x_mm=width_mm // 2,
        position_y_mm=mid_y,
        elevation_mm=2720,
        width_mm=max(2400, width_mm - 2000),
        depth_mm=450,
        height_mm=100,
        is_redundant=False,
    )

    links_to_create: list[DcimTopologyLink] = [
        DcimTopologyLink(
            room=room,
            label="UPS-A → PDU-A1 Feeder",
            link_type=DcimLinkType.POWER,
            power_feed=PowerFeedBus.FEED_A,
            pathway=CablePathway.UNDERFLOOR,
            source_node=ups_a,
            target_node=pdu_a,
            rated_capacity_w=per_bus_capacity_w,
            source_port="OUT-A1",
            target_port="IN-MAIN",
            creator=acting,
            last_modified_by=acting,
        ),
        DcimTopologyLink(
            room=room,
            label="UPS-B → PDU-B1 Feeder",
            link_type=DcimLinkType.POWER,
            power_feed=PowerFeedBus.FEED_B,
            pathway=CablePathway.UNDERFLOOR,
            source_node=ups_b,
            target_node=pdu_b,
            rated_capacity_w=per_bus_capacity_w,
            source_port="OUT-B1",
            target_port="IN-MAIN",
            creator=acting,
            last_modified_by=acting,
        ),
        DcimTopologyLink(
            room=room,
            label="PDU-A1 → Busway A",
            link_type=DcimLinkType.POWER,
            power_feed=PowerFeedBus.FEED_A,
            pathway=CablePathway.OVERHEAD,
            source_node=pdu_a,
            target_node=busway_a,
            rated_capacity_w=per_bus_capacity_w,
            source_port="BKR-A01",
            target_port="TAP-IN",
            creator=acting,
            last_modified_by=acting,
        ),
        DcimTopologyLink(
            room=room,
            label="PDU-B1 → Busway B",
            link_type=DcimLinkType.POWER,
            power_feed=PowerFeedBus.FEED_B,
            pathway=CablePathway.OVERHEAD,
            source_node=pdu_b,
            target_node=busway_b,
            rated_capacity_w=per_bus_capacity_w,
            source_port="BKR-B01",
            target_port="TAP-IN",
            creator=acting,
            last_modified_by=acting,
        ),
        DcimTopologyLink(
            room=room,
            label="CRAC-01 Cold Supply Plenum",
            link_type=DcimLinkType.COOLING,
            power_feed=PowerFeedBus.NONE,
            pathway=CablePathway.UNDERFLOOR,
            source_node=crac_1,
            target_node=core_switch,
            source_port="PLENUM-L",
            target_port="COLD-TILE",
            creator=acting,
            last_modified_by=acting,
        ),
        DcimTopologyLink(
            room=room,
            label="CRAC-02 Cold Supply Plenum",
            link_type=DcimLinkType.COOLING,
            power_feed=PowerFeedBus.NONE,
            pathway=CablePathway.UNDERFLOOR,
            source_node=crac_2,
            target_node=core_switch,
            source_port="PLENUM-R",
            target_port="COLD-TILE",
            creator=acting,
            last_modified_by=acting,
        ),
    ]

    for index, station in enumerate(stations, start=1):
        circuit_w = max(3600, int(station.power_capacity_w or 7200))
        # Every station gets Feed A; give Feed B to racks & most stations (leave last non-rack single-fed if >2 to demo SPOF!).
        links_to_create.append(
            DcimTopologyLink(
                room=room,
                label=f"A-{index:02d} → {station.sku or station.name[:12]}",
                link_type=DcimLinkType.POWER,
                power_feed=PowerFeedBus.FEED_A,
                pathway=CablePathway.OVERHEAD,
                source_node=busway_a,
                target_station=station,
                rated_capacity_w=circuit_w,
                source_port=f"TAP-A{index:02d}",
                target_port="rPDU-A",
                creator=acting,
                last_modified_by=acting,
            )
        )
        give_dual = station.rack_units is not None or len(stations) <= 2 or index < len(stations)
        if give_dual:
            links_to_create.append(
                DcimTopologyLink(
                    room=room,
                    label=f"B-{index:02d} → {station.sku or station.name[:12]}",
                    link_type=DcimLinkType.POWER,
                    power_feed=PowerFeedBus.FEED_B,
                    pathway=CablePathway.OVERHEAD,
                    source_node=busway_b,
                    target_station=station,
                    rated_capacity_w=circuit_w,
                    source_port=f"TAP-B{index:02d}",
                    target_port="rPDU-B",
                    creator=acting,
                    last_modified_by=acting,
                )
            )
        links_to_create.append(
            DcimTopologyLink(
                room=room,
                label=f"OM4-{index:02d} Trunk",
                link_type=DcimLinkType.FIBER if station.rack_units else DcimLinkType.COPPER,
                power_feed=PowerFeedBus.NONE,
                pathway=CablePathway.OVERHEAD,
                source_node=core_switch,
                target_station=station,
                bandwidth_gbps=Decimal("100.00") if station.rack_units else Decimal("10.00"),
                source_port=f"Eth1/{index}",
                target_port="ToR-Uplink1" if station.rack_units else "SW-P1",
                creator=acting,
                last_modified_by=acting,
            )
        )

    DcimTopologyLink.objects.bulk_create(links_to_create)

    DcimContainmentZone.objects.bulk_create(
        _containment_zones(room, stations, width_mm=width_mm, depth_mm=depth_mm, acting=acting)
    )

    notify_topology_updated(room.pk)
    return get_room_dcim_topology(room_id=room.pk)


def _containment_zones(room, stations, *, width_mm: int, depth_mm: int, acting) -> list[DcimContainmentZone]:
    """Aisle zones derived from the racks' rows and facing (see ``aisles``).

    Without measured racks (a grid-only room) the zones fall back to one cold and one hot aisle across the room.
    """
    racks = []
    for station in stations:
        if station.rack_units is None or station.slot is None:
            continue
        footprint, _ = station_footprint(station, station.slot)
        if footprint is not None:
            racks.append(Rack(footprint.x, footprint.y, footprint.width, footprint.depth, int(footprint.degrees)))
    derived = derive_aisle_zones(racks, (width_mm, depth_mm)) if racks else []
    if not derived:
        return _fallback_zones(room, width_mm=width_mm, depth_mm=depth_mm, acting=acting)
    zones = []
    counters = {ContainmentZoneType.COLD_AISLE: 0, ContainmentZoneType.HOT_AISLE: 0}
    for aisle in derived:
        cold = aisle.zone_type == COLD
        kind = ContainmentZoneType.COLD_AISLE if cold else ContainmentZoneType.HOT_AISLE
        counters[kind] += 1
        number = counters[kind]
        if cold:
            code = f"{'CAC' if aisle.is_enclosed else 'CA'}-{number:02d}"
            name = f"Cold Aisle {number}" + (" (contained)" if aisle.is_enclosed else "")
        else:
            code = f"HA-{number:02d}"
            name = f"Hot Aisle {number}"
        zones.append(
            DcimContainmentZone(
                room=room,
                code=code,
                name=name,
                zone_type=kind,
                ashrae_class=AshraeClass.RECOMMENDED if cold else AshraeClass.A1,
                x_mm=aisle.x_mm,
                y_mm=aisle.y_mm,
                width_mm=aisle.width_mm,
                depth_mm=aisle.depth_mm,
                height_mm=2350,
                target_temp_min_c=Decimal("18.00") if cold else Decimal("26.00"),
                target_temp_max_c=Decimal("27.00") if cold else Decimal("38.00"),
                is_enclosed=aisle.is_enclosed,
                creator=acting,
                last_modified_by=acting,
            )
        )
    return zones


def _fallback_zones(room, *, width_mm: int, depth_mm: int, acting) -> list[DcimContainmentZone]:
    zone_w = max(2200, width_mm - 2600)
    return [
        DcimContainmentZone(
            room=room,
            code="CAC-01",
            name="Cold Aisle Containment 1",
            zone_type=ContainmentZoneType.COLD_AISLE,
            ashrae_class=AshraeClass.RECOMMENDED,
            x_mm=width_mm // 2,
            y_mm=int(depth_mm * 0.42),
            width_mm=zone_w,
            depth_mm=max(1200, int(depth_mm * 0.22)),
            height_mm=2350,
            target_temp_min_c=Decimal("18.00"),
            target_temp_max_c=Decimal("27.00"),
            is_enclosed=True,
            creator=acting,
            last_modified_by=acting,
        ),
        DcimContainmentZone(
            room=room,
            code="HAC-01",
            name="Hot Aisle Exhaust Zone 1",
            zone_type=ContainmentZoneType.HOT_AISLE,
            ashrae_class=AshraeClass.A1,
            x_mm=width_mm // 2,
            y_mm=int(depth_mm * 0.70),
            width_mm=zone_w,
            depth_mm=max(1000, int(depth_mm * 0.18)),
            height_mm=2350,
            target_temp_min_c=Decimal("26.00"),
            target_temp_max_c=Decimal("38.00"),
            is_enclosed=False,
            creator=acting,
            last_modified_by=acting,
        ),
    ]
