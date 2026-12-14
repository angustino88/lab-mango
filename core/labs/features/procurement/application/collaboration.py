"""Requisition draft ownership and collaborators.

A draft belongs to its creator. Only the creator and the editors the creator invited may change the draft
(header, lines) or move it out of draft; other finance users read it. Collaborators must be lab coordinators or
administrators (they hold ``finance.manage``), so an invitation never widens access to finance data: it only
decides who may edit this one draft.

Race guard: every writer here and every draft writer in ``commands`` locks the requisition row first
(``SELECT ... FOR UPDATE``) and checks access under that lock, so a revocation and a save cannot interleave.
Presence is a best-effort lease in the cache; it never takes the row lock.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from core.labs.features.procurement.application.audit import record_requisition_audit
from core.labs.features.procurement.exceptions import (
    RequisitionCollaboratorRejected,
    RequisitionDraftAccessDenied,
    RequisitionNotFound,
)
from core.labs.models import (
    Requisition,
    RequisitionAuditAction,
    RequisitionCollaborator,
    RequisitionCollaboratorRole,
)
from core.users.public import LabsPermission, users_with_permission

MAX_COLLABORATORS = 50
PRESENCE_TTL = timedelta(seconds=30)


class AccessRole:
    """How the acting person relates to one requisition (API-visible values)."""

    OWNER = "owner"
    EDITOR = RequisitionCollaboratorRole.EDITOR.value
    VIEWER = RequisitionCollaboratorRole.VIEWER.value
    FINANCE = "finance"  # holds finance.manage but is neither the owner nor invited
    NONE = "none"  # API key or anonymous


@dataclass(frozen=True)
class RequisitionAccess:
    role: str
    can_edit_draft: bool
    can_manage_collaborators: bool


@dataclass(frozen=True)
class SetCollaboratorInput:
    requisition_id: int
    user_id: int
    role: str
    request_id: str = ""


@dataclass(frozen=True)
class RemoveCollaboratorInput:
    requisition_id: int
    user_id: int
    request_id: str = ""


def draft_owner(requisition: Requisition):
    """The active creator, or ``None`` when the draft has no active owner (imported, or creator left).

    A draft without an active owner stays editable by every finance user, as before ownership existed, so it
    can never be stranded.
    """
    creator = requisition.creator
    if creator is None or not creator.is_active:
        return None
    return creator


def requisition_access(requisition: Requisition, actor, *, collaborator_role: str | None = None) -> RequisitionAccess:
    """What ``actor`` may do with the draft and its collaborators. Pass ``collaborator_role`` when already known."""
    if actor is None or not getattr(actor, "pk", None) or not actor.is_active:
        return RequisitionAccess(AccessRole.NONE, can_edit_draft=False, can_manage_collaborators=False)
    owner = draft_owner(requisition)
    if owner is not None and owner.pk == actor.pk:
        return RequisitionAccess(AccessRole.OWNER, can_edit_draft=True, can_manage_collaborators=True)
    if collaborator_role is None:
        collaborator_role = (
            RequisitionCollaborator.objects.filter(requisition_id=requisition.pk, user_id=actor.pk)
            .values_list("role", flat=True)
            .first()
        )
    # Superusers keep a break-glass override; it is audited like every other change.
    superuser = bool(getattr(actor, "is_superuser", False))
    if collaborator_role is not None:
        role = collaborator_role
    else:
        role = AccessRole.FINANCE
    can_edit = owner is None or superuser or role == AccessRole.EDITOR
    return RequisitionAccess(role, can_edit_draft=can_edit, can_manage_collaborators=superuser)


def require_draft_editor(requisition: Requisition, actor) -> None:
    """Raise unless ``actor`` may change this draft. The caller holds the requisition row lock."""
    if not requisition_access(requisition, actor).can_edit_draft:
        raise RequisitionDraftAccessDenied("Only the requisition's creator and invited editors can change this draft.")


def _lock(requisition_id: int) -> Requisition:
    requisition = (
        Requisition.objects.select_for_update(of=("self",)).select_related("creator").filter(pk=requisition_id).first()
    )
    if requisition is None:
        raise RequisitionNotFound("Requisition not found.")
    return requisition


def _require_manager(requisition: Requisition, actor) -> None:
    if not requisition_access(requisition, actor).can_manage_collaborators:
        raise RequisitionDraftAccessDenied("Only the requisition's creator can invite or remove collaborators.")


def _audit(requisition, actor, request_id, *, target, before, after) -> None:
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.ACCESS,
        entity_type="requisition_collaborator",
        entity_id=target.pk,
        actor=actor,
        request_id=request_id,
        before=None if before is None else {"user_id": target.pk, "username": target.get_username(), "role": before},
        after=None if after is None else {"user_id": target.pk, "username": target.get_username(), "role": after},
    )


@transaction.atomic
def set_requisition_collaborator(command: SetCollaboratorInput, *, actor) -> RequisitionCollaborator:
    """Invite a coordinator or administrator, or change their role. Safe to repeat (no-op when unchanged)."""
    if command.role not in RequisitionCollaboratorRole.values:
        raise RequisitionCollaboratorRejected("Select editor or viewer.", details={"role": "Invalid choice."})
    requisition = _lock(command.requisition_id)
    _require_manager(requisition, actor)
    target = users_with_permission(LabsPermission.FINANCE_MANAGE).filter(pk=command.user_id).first()
    if target is None:
        raise RequisitionCollaboratorRejected(
            "Collaborators must be active lab coordinators or administrators.",
            details={"user_id": "Not an active lab coordinator or administrator."},
        )
    if target.pk == requisition.creator_id:
        raise RequisitionCollaboratorRejected(
            "The creator already owns this requisition.", details={"user_id": "This person is the creator."}
        )
    existing = RequisitionCollaborator.objects.filter(requisition=requisition, user=target).first()
    if existing is not None:
        if existing.role == command.role:
            return existing
        before = existing.role
        existing.role = command.role
        existing.save(update_fields=["role", "updated_at"])
        _audit(requisition, actor, command.request_id, target=target, before=before, after=command.role)
        return existing
    if RequisitionCollaborator.objects.filter(requisition=requisition).count() >= MAX_COLLABORATORS:
        raise RequisitionCollaboratorRejected(
            f"A requisition can have at most {MAX_COLLABORATORS} collaborators.",
            details={"user_id": "Collaborator limit reached."},
        )
    collaborator = RequisitionCollaborator.objects.create(
        requisition=requisition, user=target, role=command.role, invited_by=actor
    )
    _audit(requisition, actor, command.request_id, target=target, before=None, after=command.role)
    return collaborator


@transaction.atomic
def remove_requisition_collaborator(command: RemoveCollaboratorInput, *, actor) -> None:
    """Revoke an invitation. The creator removes anyone; a collaborator may leave. Removing nobody is a no-op."""
    requisition = _lock(command.requisition_id)
    leaving = actor is not None and getattr(actor, "pk", None) == command.user_id
    if not leaving:
        _require_manager(requisition, actor)
    collaborator = (
        RequisitionCollaborator.objects.select_related("user")
        .filter(requisition=requisition, user_id=command.user_id)
        .first()
    )
    if collaborator is None:
        return
    target, before = collaborator.user, collaborator.role
    collaborator.delete()
    _forget_presence(requisition.pk, target.pk)
    _audit(requisition, actor, command.request_id, target=target, before=before, after=None)


# --- Presence -------------------------------------------------------------------------------------------------


def _presence_key(requisition_id: int) -> str:
    return f"labs:requisition-presence:{requisition_id}"


def _forget_presence(requisition_id: int, user_id: int) -> None:
    seen = cache.get(_presence_key(requisition_id)) or {}
    if seen.pop(user_id, None) is not None:
        cache.set(_presence_key(requisition_id), seen, int(PRESENCE_TTL.total_seconds()) * 2)


def touch_requisition_presence(*, requisition_id: int, actor) -> dict[str, object]:
    """Record that ``actor`` has the requisition open; return its version and who else is looking.

    Best effort: a lost update between two concurrent heartbeats only drops someone for one beat.
    """
    requisition = Requisition.objects.filter(pk=requisition_id).values("pk", "version").first()
    if requisition is None:
        raise RequisitionNotFound("Requisition not found.")
    now = timezone.now()
    key = _presence_key(requisition_id)
    seen = {
        user_id: at
        for user_id, at in (cache.get(key) or {}).items()
        if at >= now - PRESENCE_TTL and user_id != getattr(actor, "pk", None)
    }
    if actor is not None and getattr(actor, "pk", None):
        seen[actor.pk] = now
    cache.set(key, seen, int(PRESENCE_TTL.total_seconds()) * 2)
    viewers = list(users_with_permission(LabsPermission.FINANCE_MANAGE).filter(pk__in=list(seen)).order_by("username"))
    return {"version": requisition["version"], "online": viewers}


__all__ = [
    "MAX_COLLABORATORS",
    "AccessRole",
    "RemoveCollaboratorInput",
    "RequisitionAccess",
    "SetCollaboratorInput",
    "draft_owner",
    "remove_requisition_collaborator",
    "require_draft_editor",
    "requisition_access",
    "set_requisition_collaborator",
    "touch_requisition_presence",
]
