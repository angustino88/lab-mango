"""Gather the acting user's 5S facts for the pure policies (commands call this; policies never query)."""

from __future__ import annotations

from typing import Any

from core.labs.features.five_s_audit.application.policies import FiveSActor
from core.labs.features.five_s_audit.exceptions import FiveSPermissionDeniedError
from core.users.public import LabsPermission, has_permission


def five_s_actor(actor: Any) -> FiveSActor:
    if actor is None or not getattr(actor, "is_authenticated", False):
        raise FiveSPermissionDeniedError("Sign in to work on 5S audits.")
    return FiveSActor(
        user_id=actor.pk,
        can_conduct=has_permission(actor, LabsPermission.FIVE_S_AUDIT_CONDUCT),
        can_manage=has_permission(actor, LabsPermission.FIVE_S_AUDIT_MANAGE),
    )


def target_owner_id(audit: Any) -> int | None:
    """The owner of the audited room, station or bench (target FKs are loaded by the caller)."""
    target = audit.target
    return getattr(target, "owner_id", None) if target is not None else None


__all__ = ["five_s_actor", "target_owner_id"]
