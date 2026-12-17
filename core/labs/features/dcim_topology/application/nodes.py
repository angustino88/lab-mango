"""Application commands for DCIM facility infrastructure nodes."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction

from core.labs.models import DcimInfrastructureNode, VisualModelAsset

from ..contracts import UNSET, CreateDcimNodeInput, DeleteDcimNodeInput, UpdateDcimNodeInput
from ..exceptions import DcimTopologyNotFound, DcimTopologyValidationError
from ..queries import MAX_TOPOLOGY_NODES
from ._locks import lock_room, map_integrity_error, normalize_validation_error, notify_topology_updated

_MUTABLE_FIELDS = (
    "code",
    "name",
    "kind",
    "power_feed",
    "position_x_mm",
    "position_y_mm",
    "elevation_mm",
    "width_mm",
    "depth_mm",
    "height_mm",
    "orientation_degrees",
    "rated_power_w",
    "rated_cooling_w",
    "supply_air_temp_c",
    "airflow_cfm",
    "is_redundant",
    "metadata",
    "visual_model_id",
)


def _check_visual_model(model_id) -> None:
    if model_id not in (None, UNSET) and not VisualModelAsset.objects.filter(pk=model_id).exists():
        raise DcimTopologyValidationError(
            "One or more DCIM topology fields are invalid.",
            details={"visual_model_id": ["The 3D model was not found."]},
        )


@transaction.atomic
def create_dcim_node(command: CreateDcimNodeInput, *, actor) -> DcimInfrastructureNode:
    _check_visual_model(command.visual_model_id)
    """Create a facility infrastructure node inside a room.

    Race guard: ``Room`` row lock + PostgreSQL ``dcim_node_room_code_uniq``.
    """
    room = lock_room(command.room_id)
    if DcimInfrastructureNode.objects.filter(room_id=room.pk).count() >= MAX_TOPOLOGY_NODES:
        raise DcimTopologyValidationError(
            f"A room may hold at most {MAX_TOPOLOGY_NODES} facility infrastructure nodes.",
            code="max_nodes",
        )
    node = DcimInfrastructureNode(
        room=room,
        code=command.code,
        name=command.name,
        kind=command.kind,
        power_feed=command.power_feed,
        position_x_mm=command.position_x_mm,
        position_y_mm=command.position_y_mm,
        elevation_mm=command.elevation_mm,
        width_mm=command.width_mm,
        depth_mm=command.depth_mm,
        height_mm=command.height_mm,
        orientation_degrees=command.orientation_degrees,
        rated_power_w=command.rated_power_w,
        rated_cooling_w=command.rated_cooling_w,
        supply_air_temp_c=command.supply_air_temp_c,
        airflow_cfm=command.airflow_cfm,
        is_redundant=command.is_redundant,
        metadata=dict(command.metadata),
        visual_model_id=command.visual_model_id,
        creator=actor if getattr(actor, "is_authenticated", False) else None,
        last_modified_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    try:
        node.full_clean(exclude=["room"])
    except DjangoValidationError as exc:
        raise normalize_validation_error(exc) from exc
    try:
        with transaction.atomic():
            node.save()
    except IntegrityError as exc:
        map_integrity_error(exc)
    notify_topology_updated(room.pk)
    return node


@transaction.atomic
def update_dcim_node(command: UpdateDcimNodeInput, *, actor) -> DcimInfrastructureNode:
    _check_visual_model(command.visual_model_id)
    """Partially update an infrastructure node.

    Race guard: locks ``Room`` first, then locks ``DcimInfrastructureNode``, backed by ``dcim_node_room_code_uniq``.
    """
    room_id = (
        DcimInfrastructureNode.objects.filter(pk=command.node_id, room__deleted_at__isnull=True)
        .values_list("room_id", flat=True)
        .first()
    )
    if room_id is None:
        raise DcimTopologyNotFound("Facility infrastructure node was not found.")
    lock_room(room_id)
    node = DcimInfrastructureNode.objects.select_for_update(of=("self",)).filter(pk=command.node_id).first()
    if node is None:
        raise DcimTopologyNotFound("Facility infrastructure node was not found.")

    update_fields: list[str] = []
    for field in _MUTABLE_FIELDS:
        value = getattr(command, field)
        if value is UNSET:
            continue
        if field == "metadata" and value is not None:
            value = dict(value)
        if getattr(node, field) != value:
            setattr(node, field, value)
            update_fields.append(field)

    if not update_fields:
        return node

    try:
        node.full_clean(exclude=["room"])
    except DjangoValidationError as exc:
        raise normalize_validation_error(exc) from exc

    node.last_modified_by = actor if getattr(actor, "is_authenticated", False) else None
    update_fields.extend(("last_modified_by", "modified"))
    try:
        with transaction.atomic():
            node.save(update_fields=update_fields)
    except IntegrityError as exc:
        map_integrity_error(exc)
    notify_topology_updated(room_id)
    return node


@transaction.atomic
def delete_dcim_node(command: DeleteDcimNodeInput, *, actor) -> None:
    """Delete a facility infrastructure node and cascade its incident links."""
    del actor  # Audited by command boundary; row is removed cleanly.
    room_id = (
        DcimInfrastructureNode.objects.filter(pk=command.node_id, room__deleted_at__isnull=True)
        .values_list("room_id", flat=True)
        .first()
    )
    if room_id is None:
        raise DcimTopologyNotFound("Facility infrastructure node was not found.")
    lock_room(room_id)
    node = DcimInfrastructureNode.objects.select_for_update(of=("self",)).filter(pk=command.node_id).first()
    if node is None:
        raise DcimTopologyNotFound("Facility infrastructure node was not found.")
    node.delete()
    notify_topology_updated(room_id)
