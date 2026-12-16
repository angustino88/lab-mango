"""Read-only selectors and server-side power-chain & ASHRAE TC 9.9 topology analytics."""

from __future__ import annotations

import math
from typing import Any

from core.labs.features.equipment.public import station_installed_totals
from core.labs.features.locations.public import station_mapping_rows
from core.labs.features.telemetry.public import current_conditions, room_feed_power
from core.labs.features.visual_models.public import visual_render_assets
from core.labs.models import (
    DcimContainmentZone,
    DcimInfrastructureNode,
    DcimLinkType,
    DcimNodeKind,
    DcimTopologyLink,
    PowerFeedBus,
    Room,
)

from .exceptions import DcimTopologyNotFound

MAX_TOPOLOGY_NODES = 250
MAX_TOPOLOGY_LINKS = 500
MAX_TOPOLOGY_ZONES = 100
# Node kinds that remove heat from the room: room units and close-coupled coolers.
COOLING_NODE_KINDS = frozenset(
    {DcimNodeKind.CRAC, DcimNodeKind.CRAH, DcimNodeKind.IN_ROW_COOLER, DcimNodeKind.REAR_DOOR_HEAT_EXCHANGER}
)

# ASHRAE TC 9.9 (5th Ed.) Recommended Envelope for A-class IT equipment.
ASHRAE_RECOMMENDED_TEMP_MIN_C = 18.0
ASHRAE_RECOMMENDED_TEMP_MAX_C = 27.0
ASHRAE_RECOMMENDED_DEWPOINT_MIN_C = -9.0
ASHRAE_RECOMMENDED_DEWPOINT_MAX_C = 15.0
ASHRAE_RECOMMENDED_MAX_RH = 60.0


def compute_dew_point_c(temp_c: float, rh_percent: float) -> float:
    """Magnus-Tetens dew point approximation in degrees Celsius."""
    clamped_rh = max(1.0, min(100.0, rh_percent))
    a = 17.625
    b = 243.04
    alpha = math.log(clamped_rh / 100.0) + (a * temp_c) / (b + temp_c)
    return round((b * alpha) / (a - alpha), 2)


def get_dcim_node(*, node_id: int) -> DcimInfrastructureNode:
    node = (
        DcimInfrastructureNode.objects.select_related("room").filter(pk=node_id, room__deleted_at__isnull=True).first()
    )
    if node is None:
        raise DcimTopologyNotFound("Facility infrastructure node was not found.")
    return node


def get_dcim_link(*, link_id: int) -> DcimTopologyLink:
    link = DcimTopologyLink.objects.select_related("room").filter(pk=link_id, room__deleted_at__isnull=True).first()
    if link is None:
        raise DcimTopologyNotFound("DCIM topology link was not found.")
    return link


def get_dcim_containment_zone(*, zone_id: int) -> DcimContainmentZone:
    zone = DcimContainmentZone.objects.select_related("room").filter(pk=zone_id, room__deleted_at__isnull=True).first()
    if zone is None:
        raise DcimTopologyNotFound("Thermal containment zone was not found.")
    return zone


def _compute_summaries(
    *,
    room: Room,
    nodes: list[DcimInfrastructureNode],
    links: list[DcimTopologyLink],
    stations: list[dict[str, Any]],
    installed_totals: dict[int, dict[str, Any]],
    station_conditions: dict[int, Any],
    facility_power_w: float | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    placed_stations = [station for station in stations if station.get("slot_id") is not None]
    station_load_w: dict[int, float] = {}
    metered_station_ids: set[int] = set()
    for station in placed_stations:
        sid = station["id"]
        cond = station_conditions.get(sid)
        live_w = getattr(cond, "power_w", None) if cond is not None else None
        if live_w is not None and live_w > 0:
            station_load_w[sid] = float(live_w)
            metered_station_ids.add(sid)
        else:
            installed_w = float(installed_totals.get(sid, {}).get("power_w", 0.0) or 0.0)
            reserved_w = float(station.get("power_reserved_w") or 0.0)
            station_load_w[sid] = installed_w + reserved_w

    # Determine A/B power feed coverage per placed station from power topology links.
    station_feeds: dict[int, set[str]] = {station["id"]: set() for station in placed_stations}
    node_by_id = {node.pk: node for node in nodes}
    for link in links:
        if link.link_type != DcimLinkType.POWER or link.target_station_id not in station_feeds:
            continue
        feed = link.power_feed
        if feed == PowerFeedBus.NONE and link.source_node_id in node_by_id:
            feed = node_by_id[link.source_node_id].power_feed
        if feed == PowerFeedBus.DUAL:
            station_feeds[link.target_station_id].update({PowerFeedBus.FEED_A, PowerFeedBus.FEED_B})
        elif feed in (PowerFeedBus.FEED_A, PowerFeedBus.FEED_B):
            station_feeds[link.target_station_id].add(feed)
        else:
            station_feeds[link.target_station_id].add("untagged")

    feed_a_load_w = 0.0
    feed_b_load_w = 0.0
    spof_station_ids: list[int] = []
    redundant_count = 0
    unfed_count = 0
    for sid, feeds in sorted(station_feeds.items()):
        load = station_load_w.get(sid, 0.0)
        has_a = PowerFeedBus.FEED_A in feeds
        has_b = PowerFeedBus.FEED_B in feeds
        if has_a and has_b:
            redundant_count += 1
            feed_a_load_w += load * 0.5
            feed_b_load_w += load * 0.5
        elif has_a:
            spof_station_ids.append(sid)
            feed_a_load_w += load
        elif has_b:
            spof_station_ids.append(sid)
            feed_b_load_w += load
        elif feeds:
            spof_station_ids.append(sid)
            feed_a_load_w += load
        else:
            unfed_count += 1

    it_load_w = sum(station_load_w.values())
    pdu_capacity_w = sum(
        int(node.rated_power_w) for node in nodes if node.kind == DcimNodeKind.PDU and node.rated_power_w
    )
    ups_capacity_w = sum(
        int(node.rated_power_w) for node in nodes if node.kind == DcimNodeKind.UPS and node.rated_power_w
    )
    total_power_capacity_w = pdu_capacity_w or ups_capacity_w or int(room.power_capacity_w or 0)

    cooling_capacity_w = sum(
        int(node.rated_cooling_w) for node in nodes if node.kind in COOLING_NODE_KINDS and node.rated_cooling_w
    ) or int(room.cooling_capacity_w or 0)

    # Estimate facility overhead for PUE when IT load is non-zero.
    crac_count = sum(1 for node in nodes if node.kind in COOLING_NODE_KINDS)
    estimated_pue: float | None = None
    if it_load_w > 0:
        cooling_overhead_w = it_load_w * (0.22 if crac_count > 0 else 0.30)
        ups_loss_w = it_load_w * 0.07
        lighting_misc_w = max(400.0, it_load_w * 0.03)
        estimated_pue = round((it_load_w + cooling_overhead_w + ups_loss_w + lighting_misc_w) / it_load_w, 2)

    # Measured PUE needs both sides metered: the room's incoming feed and every placed station's IT draw.
    # A feed reading below the IT load means the meters do not cover the same circuits, so it is not used.
    measured_pue: float | None = None
    is_fully_metered = bool(placed_stations) and len(metered_station_ids) == len(placed_stations)
    if facility_power_w is not None and is_fully_metered and 0 < it_load_w <= facility_power_w:
        measured_pue = round(facility_power_w / it_load_w, 2)
    pue_basis = "measured" if measured_pue is not None else ("estimated" if estimated_pue is not None else None)

    compliant_count = 0
    excursion_count = 0
    dew_points: list[float] = []
    temps: list[float] = []
    for station in placed_stations:
        cond = station_conditions.get(station["id"])
        temp_c = getattr(cond, "temperature_c", None) if cond is not None else None
        rh = getattr(cond, "humidity_percent", None) if cond is not None else None
        if temp_c is None:
            continue
        temps.append(float(temp_c))
        temp_ok = ASHRAE_RECOMMENDED_TEMP_MIN_C <= float(temp_c) <= ASHRAE_RECOMMENDED_TEMP_MAX_C
        hum_ok = True
        if rh is not None:
            dp = compute_dew_point_c(float(temp_c), float(rh))
            dew_points.append(dp)
            hum_ok = (
                ASHRAE_RECOMMENDED_DEWPOINT_MIN_C <= dp <= ASHRAE_RECOMMENDED_DEWPOINT_MAX_C
                and float(rh) <= ASHRAE_RECOMMENDED_MAX_RH
            )
        if temp_ok and hum_ok:
            compliant_count += 1
        else:
            excursion_count += 1

    power_summary = {
        "capacity_w": total_power_capacity_w,
        "it_load_w": round(it_load_w, 1),
        "feed_a_load_w": round(feed_a_load_w, 1),
        "feed_b_load_w": round(feed_b_load_w, 1),
        "estimated_pue": estimated_pue,
        "measured_pue": measured_pue,
        "pue_basis": pue_basis,
        "facility_power_w": facility_power_w,
        "metered_station_count": len(metered_station_ids),
        "redundant_station_count": redundant_count,
        "unfed_station_count": unfed_count,
        "spof_station_ids": spof_station_ids,
    }
    thermal_summary = {
        "cooling_capacity_w": cooling_capacity_w,
        "heat_load_w": round(it_load_w, 1),
        "cooling_utilization_ratio": (round(it_load_w / cooling_capacity_w, 3) if cooling_capacity_w > 0 else None),
        "ashrae_compliant_count": compliant_count,
        "ashrae_excursion_count": excursion_count,
        "avg_dew_point_c": round(sum(dew_points) / len(dew_points), 2) if dew_points else None,
        "max_inlet_temp_c": round(max(temps), 2) if temps else None,
    }
    return power_summary, thermal_summary


def get_room_dcim_topology(*, room_id: int) -> dict[str, Any]:
    """Return one bounded DCIM facility topology projection for a room.

    Query budget: 1 room + 3 topology collections + 1 station query + 1 installed totals + telemetry rollup
    (constant regardless of node, link, zone, or station count).
    """
    room = (
        Room.objects.filter(pk=room_id, deleted_at__isnull=True)
        .only("id", "power_capacity_w", "cooling_capacity_w", "length_m", "width_m")
        .first()
    )
    if room is None:
        raise DcimTopologyNotFound("Room was not found.")

    nodes = list(
        DcimInfrastructureNode.objects.filter(room_id=room.pk).order_by("kind", "code", "pk")[:MAX_TOPOLOGY_NODES]
    )
    links = list(DcimTopologyLink.objects.filter(room_id=room.pk).order_by("link_type", "pk")[:MAX_TOPOLOGY_LINKS])
    zones = list(
        DcimContainmentZone.objects.filter(room_id=room.pk).order_by("zone_type", "code", "pk")[:MAX_TOPOLOGY_ZONES]
    )
    stations = list(station_mapping_rows(room_ids=[room.pk]))
    station_ids = [station["id"] for station in stations]
    installed = station_installed_totals(station_ids=station_ids) if station_ids else {}
    conditions = current_conditions(room_ids=[room.pk], station_ids=station_ids)
    facility_power_w = room_feed_power(room_ids=[room.pk]).get(room.pk)

    power_summary, thermal_summary = _compute_summaries(
        room=room,
        nodes=nodes,
        links=links,
        stations=stations,
        installed_totals=installed,
        station_conditions=conditions["stations"],
        facility_power_w=facility_power_w,
    )

    return {
        "room_id": room.pk,
        "nodes": nodes,
        "visual_models": [
            dict(asset) for asset in visual_render_assets({n.visual_model_id for n in nodes if n.visual_model_id})
        ],
        "links": links,
        "containment_zones": zones,
        "power_summary": power_summary,
        "thermal_summary": thermal_summary,
    }


__all__ = (
    "compute_dew_point_c",
    "get_dcim_containment_zone",
    "get_dcim_link",
    "get_dcim_node",
    "get_room_dcim_topology",
)
