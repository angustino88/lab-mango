"""Application commands for DCIM thermal containment zones."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction

from core.labs.models import DcimContainmentZone

from ..contracts import (
    UNSET,
    CreateDcimContainmentZoneInput,
    DeleteDcimContainmentZoneInput,
    UpdateDcimContainmentZoneInput,
)
from ..exceptions import DcimTopologyNotFound, DcimTopologyValidationError
from ..queries import MAX_TOPOLOGY_ZONES
from ._locks import lock_room, map_integrity_error, normalize_validation_error, notify_topology_updated

_MUTABLE_FIELDS = (
    "code",
    "name",
    "zone_type",
    "ashrae_class",
    "x_mm",
    "y_mm",
    "width_mm",
    "depth_mm",
    "height_mm",
    "target_temp_min_c",
    "target_temp_max_c",
    "is_enclosed",
)


@transaction.atomic
def create_dcim_containment_zone(command: CreateDcimContainmentZoneInput, *, actor) -> DcimContainmentZone:
    """Create a hot/cold aisle thermal containment zone inside a room.

    Race guard: ``Room`` row lock + PostgreSQL ``dcim_zone_room_code_uniq`` and temp-range constraint.
    """
    room = lock_room(command.room_id)
    if DcimContainmentZone.objects.filter(room_id=room.pk).count() >= MAX_TOPOLOGY_ZONES:
        raise DcimTopologyValidationError(
            f"A room may hold at most {MAX_TOPOLOGY_ZONES} thermal containment zones.",
            code="max_zones",
        )
    zone = DcimContainmentZone(
        room=room,
        code=command.code,
        name=command.name,
        zone_type=command.zone_type,
        ashrae_class=command.ashrae_class,
        x_mm=command.x_mm,
        y_mm=command.y_mm,
        width_mm=command.width_mm,
        depth_mm=command.depth_mm,
        height_mm=command.height_mm,
        target_temp_min_c=command.target_temp_min_c,
        target_temp_max_c=command.target_temp_max_c,
        is_enclosed=command.is_enclosed,
        creator=actor if getattr(actor, "is_authenticated", False) else None,
        last_modified_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    try:
        zone.full_clean(exclude=["room"])
    except DjangoValidationError as exc:
        raise normalize_validation_error(exc) from exc
    try:
        with transaction.atomic():
            zone.save()
    except IntegrityError as exc:
        map_integrity_error(exc)
    notify_topology_updated(room.pk)
    return zone


@transaction.atomic
def update_dcim_containment_zone(command: UpdateDcimContainmentZoneInput, *, actor) -> DcimContainmentZone:
    """Update a thermal containment zone under the owning room's row lock."""
    room_id = (
        DcimContainmentZone.objects.filter(pk=command.zone_id, room__deleted_at__isnull=True)
        .values_list("room_id", flat=True)
        .first()
    )
    if room_id is None:
        raise DcimTopologyNotFound("Thermal containment zone was not found.")
    lock_room(room_id)
    zone = DcimContainmentZone.objects.select_for_update(of=("self",)).filter(pk=command.zone_id).first()
    if zone is None:
        raise DcimTopologyNotFound("Thermal containment zone was not found.")

    update_fields: list[str] = []
    for field in _MUTABLE_FIELDS:
        value = getattr(command, field)
        if value is UNSET:
            continue
        if getattr(zone, field) != value:
            setattr(zone, field, value)
            update_fields.append(field)

    if not update_fields:
        return zone

    try:
        zone.full_clean(exclude=["room"])
    except DjangoValidationError as exc:
        raise normalize_validation_error(exc) from exc

    zone.last_modified_by = actor if getattr(actor, "is_authenticated", False) else None
    update_fields.extend(("last_modified_by", "modified"))
    try:
        with transaction.atomic():
            zone.save(update_fields=update_fields)
    except IntegrityError as exc:
        map_integrity_error(exc)
    notify_topology_updated(room_id)
    return zone


@transaction.atomic
def delete_dcim_containment_zone(command: DeleteDcimContainmentZoneInput, *, actor) -> None:
    """Delete a thermal containment zone."""
    del actor
    room_id = (
        DcimContainmentZone.objects.filter(pk=command.zone_id, room__deleted_at__isnull=True)
        .values_list("room_id", flat=True)
        .first()
    )
    if room_id is None:
        raise DcimTopologyNotFound("Thermal containment zone was not found.")
    lock_room(room_id)
    zone = DcimContainmentZone.objects.select_for_update(of=("self",)).filter(pk=command.zone_id).first()
    if zone is None:
        raise DcimTopologyNotFound("Thermal containment zone was not found.")
    zone.delete()
    notify_topology_updated(room_id)
