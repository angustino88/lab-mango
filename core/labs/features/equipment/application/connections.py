"""Connect units of equipment, edit a connection's labels, and disconnect (core/labs/features/equipment/docs/connections.md).

A connection only exists between two placed units: at least one on a bench, the other on a bench, at a station or in a
room. ``end_active_connections`` ends them when a unit leaves its place; ``_placement.close_placement`` calls it, so
every command that moves a unit does.

Lock order, everywhere: ``Equipment`` (pk order), target place, placements (pk order), connections (pk order).
Race guards:
- ``connect_equipment`` locks both units and both placements. A command that moves a unit holds its ``Equipment`` row;
  deleting a bench, station or room holds only the placements. Either way no connection appears on a place a unit is
  leaving.
- ``one_active_equipment_connection`` is the last guard against a duplicate (a label edit can also hit it).
Retries: connecting twice returns the first connection, disconnecting twice changes nothing.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.db.models import F, Q
from django.db.models.functions import Greatest
from django.utils import timezone

from core.common.db.transactions import apply_fields, atomic_command
from core.common.domain.errors import DetailMessage, ValidationFailed
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.connection import (
    EquipmentConnection,
    EquipmentConnectionEndReason,
    EquipmentConnectionType,
)
from core.labs.models.resource.equipment.equipment import Equipment

from ..exceptions import (
    EquipmentAlreadyConnected,
    EquipmentConnectionEnded,
    EquipmentConnectionReversed,
    EquipmentNotConnectable,
)

LABEL_FIELDS = ("source_port", "target_port", "cable_label", "note")

_connection_command = atomic_command(
    EquipmentAlreadyConnected,
    constraints=("one_active_equipment_connection",),
    message=EquipmentAlreadyConnected.default_message,
)


@dataclass(frozen=True, slots=True)
class ConnectEquipmentInput:
    source_id: int
    target_id: int
    connection_type: str
    source_port: str = ""
    target_port: str = ""
    cable_label: str = ""
    note: str = ""


def lock_units(unit_ids: Collection[int]) -> set[int]:
    """Inside the caller's transaction, lock these units in pk order; returns those that still exist.

    For a caller that writes places and units together: units come before places in the lock order.
    """
    return set(
        Equipment.objects.select_for_update()
        .filter(pk__in=unit_ids, deleted_at__isnull=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def lock_units_for_connections(unit_ids: Collection[int]) -> tuple[set[int], list[EquipmentAssignment]]:
    """``lock_units``, then their active placements in pk order; returns both.

    A caller that connects many units locks them all here first.
    """
    found = lock_units(unit_ids)
    placements = list(
        EquipmentAssignment.all_placements.select_for_update()
        .filter(equipment_id__in=unit_ids, unassigned_at__isnull=True)
        .order_by("pk")
    )
    return found, placements


@_connection_command
def connect_equipment(command: ConnectEquipmentInput, *, actor) -> EquipmentConnection:
    """Record a connection. The same request again returns the active one; other labels for it are a conflict."""
    if command.source_id == command.target_id:
        raise ValidationFailed(details={"target_id": DetailMessage("Choose two different units.", "same_unit")})
    if command.connection_type not in EquipmentConnectionType.values:
        raise ValidationFailed(
            details={"connection_type": DetailMessage("Select a valid connection type.", "invalid_choice")}
        )
    labels = {field: getattr(command, field).strip() for field in LABEL_FIELDS}
    found, placements = lock_units_for_connections((command.source_id, command.target_id))
    missing = {
        field: DetailMessage("Select a valid unit.", "does_not_exist")
        for field, pk in (("source_id", command.source_id), ("target_id", command.target_id))
        if pk not in found
    }
    if missing:
        raise ValidationFailed(details=missing)

    active = EquipmentConnection.objects.filter(connection_type=command.connection_type, disconnected_at__isnull=True)
    existing = active.filter(
        source_id=command.source_id,
        target_id=command.target_id,
        source_port=labels["source_port"],
        target_port=labels["target_port"],
    ).first()
    if existing is not None:
        if any(getattr(existing, field) != value for field, value in labels.items()):
            raise EquipmentAlreadyConnected()
        return existing
    if active.filter(source_id=command.target_id, target_id=command.source_id).exists():
        raise EquipmentConnectionReversed()

    placed = {placement.equipment_id for placement in placements if placement.target_type != "note"}
    if len(placed) < 2:
        raise EquipmentNotConnectable("Place both units on a bench, at a station or in a room first.")
    if all(placement.bench_id is None for placement in placements):
        raise EquipmentNotConnectable("At least one of the two units must be on a bench.")
    return EquipmentConnection.objects.create(
        source_id=command.source_id,
        target_id=command.target_id,
        connection_type=command.connection_type,
        connected_at=timezone.now(),
        creator=actor,
        last_modified_by=actor,
        **labels,
    )


@_connection_command
def update_connection(connection_id: int, data: dict[str, Any], *, actor) -> EquipmentConnection:
    """Change ports, cable label or note. Another end or type is a new connection. Last write wins."""
    connection = EquipmentConnection.objects.select_for_update().get(pk=connection_id)
    if connection.disconnected_at is not None:
        raise EquipmentConnectionEnded()
    changed = {field: value.strip() for field, value in data.items()}
    apply_fields(connection, changed, LABEL_FIELDS)
    if changed:
        connection.last_modified_by = actor
        connection.save(update_fields=(*changed, "last_modified_by", "modified"))
    return connection


@transaction.atomic
def disconnect_equipment(connection_id: int, *, actor) -> EquipmentConnection:
    """End a connection. Ending an ended one changes nothing: it keeps its first end and reason."""
    connection = EquipmentConnection.objects.select_for_update().get(pk=connection_id)
    if connection.disconnected_at is None:
        connection.disconnected_at = max(timezone.now(), connection.connected_at)
        connection.end_reason = EquipmentConnectionEndReason.REMOVED
        connection.last_modified_by = actor
        connection.save(update_fields=("disconnected_at", "end_reason", "last_modified_by", "modified"))
    return connection


def end_active_connections(equipment_ids: Collection[int], *, reason: EquipmentConnectionEndReason, actor) -> int:
    """End every active connection of these units, inside the caller's transaction; returns how many.

    The caller holds the units' placements (or their ``Equipment`` rows), so none can be added meanwhile.
    """
    ids = list(
        EquipmentConnection.objects.select_for_update()
        .filter(Q(source_id__in=equipment_ids) | Q(target_id__in=equipment_ids), disconnected_at__isnull=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if not ids:
        return 0
    now = timezone.now()
    return EquipmentConnection.objects.filter(pk__in=ids).update(
        # Never before the start, even when two servers' clocks differ.
        disconnected_at=Greatest(now, F("connected_at")),
        end_reason=reason,
        last_modified_by=actor,
        modified=now,
    )


__all__ = (
    "ConnectEquipmentInput",
    "connect_equipment",
    "disconnect_equipment",
    "end_active_connections",
    "lock_units",
    "lock_units_for_connections",
    "update_connection",
)
