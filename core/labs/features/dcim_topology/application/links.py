"""Application commands for DCIM power circuits, fiber/copper cables, and cooling links."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction

from core.labs.models import DcimInfrastructureNode, DcimTopologyLink, Station

from ..contracts import UNSET, CreateDcimLinkInput, DeleteDcimLinkInput, UpdateDcimLinkInput
from ..exceptions import DcimTopologyNotFound, DcimTopologyValidationError
from ..queries import MAX_TOPOLOGY_LINKS
from ._locks import lock_room, map_integrity_error, normalize_validation_error, notify_topology_updated


def _resolve_endpoints(
    *,
    room_id: int,
    source_node_id: int | None,
    source_station_id: int | None,
    target_node_id: int | None,
    target_station_id: int | None,
) -> tuple[DcimInfrastructureNode | None, Station | None, DcimInfrastructureNode | None, Station | None]:
    errors: dict[str, str] = {}
    if (source_node_id is None) == (source_station_id is None):
        errors["source_node_id"] = "Provide either source_node_id or source_station_id, not both or neither."
    if (target_node_id is None) == (target_station_id is None):
        errors["target_node_id"] = "Provide either target_node_id or target_station_id, not both or neither."
    if errors:
        raise DcimTopologyValidationError("Invalid topology link endpoints.", details=errors)

    node_ids = sorted({nid for nid in (source_node_id, target_node_id) if nid is not None})
    nodes_by_id = {node.pk: node for node in DcimInfrastructureNode.objects.filter(pk__in=node_ids, room_id=room_id)}
    station_ids = sorted({sid for sid in (source_station_id, target_station_id) if sid is not None})
    stations_by_id = {
        station.pk: station
        for station in Station.objects.filter(pk__in=station_ids, room_id=room_id, deleted_at__isnull=True)
    }

    source_node = nodes_by_id.get(source_node_id) if source_node_id is not None else None
    target_node = nodes_by_id.get(target_node_id) if target_node_id is not None else None
    source_station = stations_by_id.get(source_station_id) if source_station_id is not None else None
    target_station = stations_by_id.get(target_station_id) if target_station_id is not None else None

    if source_node_id is not None and source_node is None:
        errors["source_node_id"] = "Source facility node does not exist in this room."
    if target_node_id is not None and target_node is None:
        errors["target_node_id"] = "Target facility node does not exist in this room."
    if source_station_id is not None and source_station is None:
        errors["source_station_id"] = "Source station does not exist in this room."
    if target_station_id is not None and target_station is None:
        errors["target_station_id"] = "Target station does not exist in this room."
    if errors:
        raise DcimTopologyValidationError("Topology link endpoints must belong to this room.", details=errors)
    return source_node, source_station, target_node, target_station


@transaction.atomic
def create_dcim_link(command: CreateDcimLinkInput, *, actor) -> DcimTopologyLink:
    """Create a directed power, fiber, copper, or cooling link inside a room.

    Race guard: ``Room`` row lock + PostgreSQL endpoint & self-loop check constraints.
    """
    room = lock_room(command.room_id)
    if DcimTopologyLink.objects.filter(room_id=room.pk).count() >= MAX_TOPOLOGY_LINKS:
        raise DcimTopologyValidationError(
            f"A room may hold at most {MAX_TOPOLOGY_LINKS} DCIM topology links.",
            code="max_links",
        )
    source_node, source_station, target_node, target_station = _resolve_endpoints(
        room_id=room.pk,
        source_node_id=command.source_node_id,
        source_station_id=command.source_station_id,
        target_node_id=command.target_node_id,
        target_station_id=command.target_station_id,
    )
    link = DcimTopologyLink(
        room=room,
        label=command.label,
        link_type=command.link_type,
        power_feed=command.power_feed,
        pathway=command.pathway,
        source_node=source_node,
        source_station=source_station,
        target_node=target_node,
        target_station=target_station,
        rated_capacity_w=command.rated_capacity_w,
        bandwidth_gbps=command.bandwidth_gbps,
        source_port=command.source_port,
        target_port=command.target_port,
        waypoints_mm=[list(pt) for pt in command.waypoints_mm],
        creator=actor if getattr(actor, "is_authenticated", False) else None,
        last_modified_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    try:
        link.full_clean(exclude=["room", "source_node", "source_station", "target_node", "target_station"])
        link.clean()
    except DjangoValidationError as exc:
        raise normalize_validation_error(exc) from exc
    try:
        with transaction.atomic():
            link.save()
    except IntegrityError as exc:
        map_integrity_error(exc)
    notify_topology_updated(room.pk)
    return link


@transaction.atomic
def update_dcim_link(command: UpdateDcimLinkInput, *, actor) -> DcimTopologyLink:
    """Update a DCIM topology link under the owning room's row lock."""
    room_id = (
        DcimTopologyLink.objects.filter(pk=command.link_id, room__deleted_at__isnull=True)
        .values_list("room_id", flat=True)
        .first()
    )
    if room_id is None:
        raise DcimTopologyNotFound("DCIM topology link was not found.")
    lock_room(room_id)
    link = DcimTopologyLink.objects.select_for_update(of=("self",)).filter(pk=command.link_id).first()
    if link is None:
        raise DcimTopologyNotFound("DCIM topology link was not found.")

    endpoint_changed = any(
        getattr(command, f) is not UNSET
        for f in ("source_node_id", "source_station_id", "target_node_id", "target_station_id")
    )
    update_fields: list[str] = []
    if endpoint_changed:
        sn_id = link.source_node_id if command.source_node_id is UNSET else command.source_node_id
        ss_id = link.source_station_id if command.source_station_id is UNSET else command.source_station_id
        tn_id = link.target_node_id if command.target_node_id is UNSET else command.target_node_id
        ts_id = link.target_station_id if command.target_station_id is UNSET else command.target_station_id
        source_node, source_station, target_node, target_station = _resolve_endpoints(
            room_id=room_id,
            source_node_id=sn_id,
            source_station_id=ss_id,
            target_node_id=tn_id,
            target_station_id=ts_id,
        )
        link.source_node = source_node
        link.source_station = source_station
        link.target_node = target_node
        link.target_station = target_station
        update_fields.extend(("source_node", "source_station", "target_node", "target_station"))

    for field in (
        "label",
        "link_type",
        "power_feed",
        "pathway",
        "rated_capacity_w",
        "bandwidth_gbps",
        "source_port",
        "target_port",
        "waypoints_mm",
    ):
        value = getattr(command, field)
        if value is UNSET:
            continue
        if field == "waypoints_mm":
            value = [list(pt) for pt in value]
        if getattr(link, field) != value:
            setattr(link, field, value)
            update_fields.append(field)

    if not update_fields:
        return link

    try:
        link.full_clean(exclude=["room", "source_node", "source_station", "target_node", "target_station"])
        link.clean()
    except DjangoValidationError as exc:
        raise normalize_validation_error(exc) from exc

    link.last_modified_by = actor if getattr(actor, "is_authenticated", False) else None
    update_fields.extend(("last_modified_by", "modified"))
    try:
        with transaction.atomic():
            link.save(update_fields=list(dict.fromkeys(update_fields)))
    except IntegrityError as exc:
        map_integrity_error(exc)
    notify_topology_updated(room_id)
    return link


@transaction.atomic
def delete_dcim_link(command: DeleteDcimLinkInput, *, actor) -> None:
    """Remove a DCIM topology link."""
    del actor
    room_id = (
        DcimTopologyLink.objects.filter(pk=command.link_id, room__deleted_at__isnull=True)
        .values_list("room_id", flat=True)
        .first()
    )
    if room_id is None:
        raise DcimTopologyNotFound("DCIM topology link was not found.")
    lock_room(room_id)
    link = DcimTopologyLink.objects.select_for_update(of=("self",)).filter(pk=command.link_id).first()
    if link is None:
        raise DcimTopologyNotFound("DCIM topology link was not found.")
    link.delete()
    notify_topology_updated(room_id)
