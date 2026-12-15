"""Requisition ownership, sharing and who may see or act on a requisition.

Requisitions are private. A requisition is visible to:

* its creator (the owner) and the people it is shared with (editors and viewers, who hold
  ``procurement.request``);
* storekeepers (``procurement.receive``) once it has left draft, so they can receive any delivery;
* the people asked to approve it;
* auditors (``procurement.view_all``, Lab Administrators), read only.

Acting on it (sending, references, prices, amendments, closing, allocations, payments) needs the owner or an
editor. Receiving (goods receipts, delivery evidence, loan returns) also allows storekeepers. Only the owner and
editors change a draft. Superusers keep a break-glass override, audited like every other change. A requisition
whose creator left has no owner: auditors may then share it with someone who takes it over.

Race guard: every writer here and every draft writer in ``commands`` locks the requisition row first
(``SELECT ... FOR UPDATE``) and checks access under that lock, so a revocation and a save cannot interleave.
Presence is an advisory lease in Redis (one field per person); it never takes the row lock.
"""

from dataclasses import dataclass
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import transaction

from core.labs.features.procurement.application.audit import record_requisition_audit
from core.labs.features.procurement.application.live import SHEET_FIELDS, announce_requisition_presence
from core.labs.features.procurement.application.notifications import actor_name, notify_users, requisition_path
from core.labs.features.procurement.exceptions import (
    RequisitionCollaboratorRejected,
    RequisitionDraftAccessDenied,
    RequisitionDraftConflict,
    RequisitionNotFound,
)
from core.labs.models import (
    Requisition,
    RequisitionApproval,
    RequisitionAuditAction,
    RequisitionCollaborator,
    RequisitionCollaboratorRole,
    RequisitionComment,
    RequisitionStatus,
)
from core.users.public import LabsPermission, has_permission, users_with_permission
from core.websocket import presence

MAX_COLLABORATORS = 50
PRESENCE_LEASE_SECONDS = 30


class AccessRole:
    """How the acting person relates to one requisition (API-visible values), strongest first."""

    OWNER = "owner"
    EDITOR = RequisitionCollaboratorRole.EDITOR.value
    VIEWER = RequisitionCollaboratorRole.VIEWER.value
    RECEIVER = "receiver"  # storekeeper: receives every requisition that left draft
    APPROVER = "approver"  # asked to approve it
    AUDITOR = "auditor"  # reads every requisition
    NONE = "none"  # no access (or an API key)


@dataclass(frozen=True)
class RequisitionAccess:
    role: str
    can_edit_draft: bool
    can_manage_collaborators: bool
    can_read: bool = False
    can_act: bool = False  # lifecycle, references, prices, amendments, closing, allocations, payments
    can_receive: bool = False  # goods receipts, delivery evidence, loan returns


class Capability:
    """What a request needs on one requisition (``require_requisition_capability``)."""

    READ = "read"
    ACT = "act"
    RECEIVE = "receive"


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


_NO_ACCESS = RequisitionAccess(AccessRole.NONE, can_edit_draft=False, can_manage_collaborators=False)


def _is_approver(requisition_id: int, user_id: int) -> bool:
    return RequisitionApproval.objects.filter(requisition_id=requisition_id, approvers=user_id).exists()


def requisition_access(requisition: Requisition, actor, *, collaborator_role: str | None = None) -> RequisitionAccess:
    """What ``actor`` may do with this requisition. Pass ``collaborator_role`` when already known."""
    if actor is None or not getattr(actor, "pk", None) or not actor.is_active:
        return _NO_ACCESS
    owner = draft_owner(requisition)
    # Superusers keep a break-glass override; it is audited like every other change.
    superuser = bool(getattr(actor, "is_superuser", False))
    if owner is not None and owner.pk == actor.pk:
        role = AccessRole.OWNER
    else:
        if collaborator_role is None:
            collaborator_role = (
                RequisitionCollaborator.objects.filter(requisition_id=requisition.pk, user_id=actor.pk)
                .values_list("role", flat=True)
                .first()
            )
        role = collaborator_role or _indirect_role(requisition, actor)
    if role == AccessRole.NONE and not superuser:
        return _NO_ACCESS
    acts = superuser or role in (AccessRole.OWNER, AccessRole.EDITOR)
    receiver = requisition.status != RequisitionStatus.DRAFT and has_permission(
        actor, LabsPermission.PROCUREMENT_RECEIVE
    )
    orphan_auditor = owner is None and has_permission(actor, LabsPermission.PROCUREMENT_VIEW_ALL)
    return RequisitionAccess(
        role,
        can_edit_draft=acts,
        can_manage_collaborators=superuser or role == AccessRole.OWNER or orphan_auditor,
        can_read=True,
        can_act=acts,
        can_receive=acts or receiver,
    )


def _indirect_role(requisition: Requisition, actor) -> str:
    if requisition.status != RequisitionStatus.DRAFT and has_permission(actor, LabsPermission.PROCUREMENT_RECEIVE):
        return AccessRole.RECEIVER
    if _is_approver(requisition.pk, actor.pk):
        return AccessRole.APPROVER
    if has_permission(actor, LabsPermission.PROCUREMENT_VIEW_ALL):
        return AccessRole.AUDITOR
    return AccessRole.NONE


def require_requisition_capability(requisition: Requisition, actor, capability: str) -> RequisitionAccess:
    """Raise unless ``actor`` may do ``capability`` on ``requisition``. Unreadable requisitions look missing (404).

    ``actor=None`` is an API key the endpoint's policy already admitted: reads pass, writes are left to the
    command (machine writes are rejected or allowed there, as before).
    """
    if actor is None:
        return _NO_ACCESS
    access = requisition_access(requisition, actor)
    if not access.can_read:
        raise RequisitionNotFound("Requisition not found.")
    if capability == Capability.ACT and not access.can_act:
        raise RequisitionDraftAccessDenied("Only the requisition's owner and its editors can do this.")
    if capability == Capability.RECEIVE and not access.can_receive:
        raise RequisitionDraftAccessDenied("Only the requisition's owner, its editors and storekeepers can receive.")
    return access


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
        raise RequisitionDraftAccessDenied("Only the requisition's creator can share it or remove people from it.")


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
    """Share with someone who may raise requisitions, or change their role. Safe to repeat (no-op when unchanged)."""
    if command.role not in RequisitionCollaboratorRole.values:
        raise RequisitionCollaboratorRejected("Select editor or viewer.", details={"role": "Invalid choice."})
    requisition = _lock(command.requisition_id)
    _require_manager(requisition, actor)
    target = users_with_permission(LabsPermission.PROCUREMENT_REQUEST).filter(pk=command.user_id).first()
    if target is None:
        raise RequisitionCollaboratorRejected(
            "Requisitions are shared with active people who may raise requisitions (lab coordinators, admins).",
            details={"user_id": "Not an active person who may raise requisitions."},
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
        _notify_invited(requisition, actor, target, command.role, changed=True)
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
    _notify_invited(requisition, actor, target, command.role, changed=False)
    return collaborator


def _notify_invited(requisition: Requisition, actor, target, role: str, *, changed: bool) -> None:
    label = RequisitionCollaboratorRole(role).label.lower()
    notify_users(
        [target.pk],
        actor=actor,
        message=f"{requisition.requisition_number}: {'role changed to' if changed else 'invited as'} {label}",
        details=f"{actor_name(actor)} shared this requisition with you as {label}.",
        action_path=requisition_path(requisition.pk),
    )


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


def _room(requisition_id: int) -> str:
    return f"requisition:{requisition_id}"


def _forget_presence(requisition_id: int, user_id: int) -> None:
    result = presence.leave(_room(requisition_id), user_id, lease_seconds=PRESENCE_LEASE_SECONDS)
    if result is not None and result[0] != result[1]:
        announce_requisition_presence(requisition_id, _presence_view(result[1]))


def _presence_view(roster: dict[int, dict]) -> dict[str, object]:
    # Only people who passed the read check join the roster; show the ones still active.
    users = {
        user.pk: user
        for user in get_user_model().objects.filter(pk__in=list(roster), is_active=True).order_by("username")
    }
    editing = [
        {"user": users[user_id], "item_id": entry["item_id"], "field": entry["field"], "typing": entry["typing"]}
        for user_id, entry in sorted(roster.items())
        if entry.get("item_id") and entry.get("field") and user_id in users
    ]
    return {"online": list(users.values()), "editing": editing}


def _shape(roster: dict[int, dict]) -> dict[int, tuple]:
    return {
        user_id: (entry.get("item_id"), entry.get("field"), entry.get("typing")) for user_id, entry in roster.items()
    }


@dataclass(frozen=True)
class PresenceInput:
    requisition_id: int
    editing_item_id: int | None = None
    editing_field: str | None = None
    typing: bool = False
    leaving: bool = False


def touch_requisition_presence(command: PresenceInput, *, actor) -> dict[str, object]:
    """Record that ``actor`` has the requisition open, and the line cell they have selected or are typing in.

    Returns the version, who is online and which cells they are on. When that picture changes it is also pushed to
    ``ws:requisitions:{id}``. ``leaving`` removes the actor at once instead of waiting for the lease to expire.
    The roster lives in Redis (one field per person, ``core.websocket.presence``); when Redis is unavailable only
    the caller is reported and nothing is pushed. Never takes the requisition row lock.
    """
    requisition_id = command.requisition_id
    requisition = Requisition.objects.filter(pk=requisition_id).values("pk", "version").first()
    if requisition is None:
        raise RequisitionNotFound("Requisition not found.")
    actor_id = getattr(actor, "pk", None)
    if not actor_id:
        return {"version": requisition["version"], "online": [], "editing": []}
    cell = bool(command.editing_item_id and command.editing_field)
    state = {
        "item_id": command.editing_item_id if cell else None,
        "field": command.editing_field if cell else None,
        "typing": bool(cell and command.typing),
    }
    room = _room(requisition_id)
    if command.leaving:
        result = presence.leave(room, actor_id, lease_seconds=PRESENCE_LEASE_SECONDS)
    else:
        result = presence.touch(room, actor_id, state, lease_seconds=PRESENCE_LEASE_SECONDS)
    if result is None:
        fallback = {} if command.leaving else {actor_id: state}
        return {"version": requisition["version"], **_presence_view(fallback)}
    before, after = result
    view = _presence_view(after)
    if _shape(before) != _shape(after):
        announce_requisition_presence(requisition_id, view)
    return {"version": requisition["version"], **view}


__all__ = [
    "MAX_COLLABORATORS",
    "SHEET_FIELDS",
    "AccessRole",
    "Capability",
    "PresenceInput",
    "RemoveCollaboratorInput",
    "RequisitionAccess",
    "SetCollaboratorInput",
    "draft_owner",
    "post_comment",
    "recent_comments",
    "remove_requisition_collaborator",
    "require_draft_editor",
    "require_requisition_capability",
    "requisition_access",
    "set_requisition_collaborator",
    "touch_requisition_presence",
]


def recent_comments(requisition_id: int, *, actor):
    requisition = Requisition.objects.filter(pk=requisition_id).first()
    if requisition is None or not requisition_access(requisition, actor).can_read:
        raise RequisitionNotFound("Requisition not found.")
    return list(requisition.comments.select_related("author").order_by("-id")[:100])


@transaction.atomic
def post_comment(
    requisition_id: int, *, actor, client_id: UUID, body: str, item_id: int | None = None, mentions=()
) -> RequisitionComment:
    """Serialize against revocation and deletion. Discussion never changes the approval version."""
    requisition = _lock(requisition_id)
    require_draft_editor(requisition, actor)
    recipients = sorted(set(mentions))
    existing = requisition.comments.filter(author=actor, client_id=client_id).first()
    if existing:
        if (existing.body, existing.item_id, existing.mentions) != (body, item_id, recipients):
            raise RequisitionDraftConflict("This comment identifier has already been used.")
        return existing
    if requisition.status != RequisitionStatus.DRAFT:
        raise RequisitionDraftConflict("Only drafts accept comments.")
    if item_id is not None and not requisition.items.filter(pk=item_id).exists():
        raise RequisitionNotFound("Line not found.")
    if recipients:
        allowed = set(
            requisition.collaborators.filter(user_id__in=recipients, user__is_active=True)
            .values_list("user_id", flat=True)
        )
        owner = draft_owner(requisition)
        if owner:
            allowed.add(owner.pk)
        if not allowed.issuperset(recipients):
            raise RequisitionCollaboratorRejected("Mention only current members of this requisition.")
    comment = requisition.comments.create(
        author=actor, client_id=client_id, item_id=item_id, body=body, mentions=recipients
    )
    notify_users(
        recipients,
        actor=actor,
        message=f"{requisition.requisition_number}: mentioned in a comment",
        details=f"{actor_name(actor)} mentioned you in the requisition discussion.",
        action_path=requisition_path(requisition_id),
    )
    return comment
