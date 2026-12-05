"""Shared lock ordering, constraint-error mapping and commit-safe notifications for DCIM topology commands.

Lock order: always lock ``Room`` first (``select_for_update(of=("self",))``), then child topology rows in
ascending ``pk`` order. Never lock ``Station`` before ``Room``.
"""

from __future__ import annotations

from functools import partial
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction

from core.labs.models import Room
from core.websocket.publish_service import publish_dashboard_status_update

from ..exceptions import DcimTopologyConflict, DcimTopologyNotFound, DcimTopologyValidationError


def lock_room(room_id: int) -> Room:
    room = Room.objects.select_for_update(of=("self",)).filter(pk=room_id, deleted_at__isnull=True).first()
    if room is None:
        raise DcimTopologyNotFound("Room was not found.")
    return room


def normalize_validation_error(exc: DjangoValidationError) -> DcimTopologyValidationError:
    if hasattr(exc, "message_dict"):
        details: dict[str, Any] = {
            field: messages[0] if isinstance(messages, list) and messages else str(messages)
            for field, messages in exc.message_dict.items()
        }
        return DcimTopologyValidationError("One or more DCIM topology fields are invalid.", details=details)
    return DcimTopologyValidationError("; ".join(exc.messages))


def map_integrity_error(exc: IntegrityError) -> None:
    """Translate known PostgreSQL constraint names to stable domain errors; re-raise unknown failures."""
    cause = getattr(exc, "__cause__", None)
    diag = getattr(cause, "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    if constraint == "dcim_node_room_code_uniq":
        raise DcimTopologyConflict(
            "A facility infrastructure node with this code already exists in this room.",
            code="duplicate_node_code",
            details={"code": "This code is already used in this room."},
        ) from exc
    if constraint == "dcim_zone_room_code_uniq":
        raise DcimTopologyConflict(
            "A thermal containment zone with this code already exists in this room.",
            code="duplicate_zone_code",
            details={"code": "This code is already used in this room."},
        ) from exc
    if constraint == "dcim_link_no_self_loop":
        raise DcimTopologyValidationError(
            "A topology link cannot connect an endpoint to itself.",
            code="self_loop_link",
            details={"target_node_id": "Target must differ from source."},
        ) from exc
    if constraint in ("dcim_link_one_source", "dcim_link_one_target"):
        raise DcimTopologyValidationError(
            "Each link must specify exactly one source endpoint and one target endpoint.",
            code="invalid_link_endpoints",
        ) from exc
    if constraint == "dcim_zone_temp_range_valid":
        raise DcimTopologyValidationError(
            "Maximum target temperature must exceed minimum target temperature.",
            details={"target_temp_max_c": "Must be greater than target_temp_min_c."},
        ) from exc
    raise exc


def notify_topology_updated(room_id: int) -> None:
    transaction.on_commit(
        partial(
            publish_dashboard_status_update,
            "dcim_topology_updated",
            {"room_id": room_id},
        ),
        robust=True,
    )
