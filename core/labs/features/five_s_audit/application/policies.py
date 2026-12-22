"""Pure access rules of the 5S audit (spec "Authorization and threat notes"). Commands gather the facts."""

from __future__ import annotations

from dataclasses import dataclass

from core.labs.features.five_s_audit.exceptions import FiveSPermissionDeniedError, ReviewerIsAuditorError


@dataclass(frozen=True, slots=True)
class FiveSActor:
    """What the acting user may do in 5S: ``five_s_audit.conduct`` and ``five_s_audit.manage``."""

    user_id: int
    can_conduct: bool
    can_manage: bool


def can_read_audit(actor: FiveSActor, *, auditor_id: int, target_owner_id: int | None) -> bool:
    """Operators read every audit; the auditor and the target's owner read theirs (D2, D5)."""
    return actor.can_conduct or actor.user_id in (auditor_id, target_owner_id)


def ensure_can_start(actor: FiveSActor, *, target_owner_id: int | None) -> None:
    """Operators start audits of any target; owners self-audit their own target (D2)."""
    if not (actor.can_conduct or actor.user_id == target_owner_id):
        raise FiveSPermissionDeniedError("Only lab operators and the target's owner can start a 5S audit of it.")


def ensure_can_enter(actor: FiveSActor, *, auditor_id: int) -> None:
    """The auditor enters results; an operator may enter them on the auditor's behalf (paper sheets)."""
    if not (actor.can_conduct or actor.user_id == auditor_id):
        raise FiveSPermissionDeniedError("Only the auditor or a lab operator can enter results for this audit.")


def ensure_can_submit(actor: FiveSActor, *, auditor_id: int) -> None:
    ensure_can_enter(actor, auditor_id=auditor_id)


def ensure_can_review(actor: FiveSActor, *, auditor_id: int, target_owner_id: int | None) -> None:
    """I5: the target owner or an operator reviews, never the auditor.

    Exception: a lab administrator reviews their own audit when the target has no other owner.
    """
    if not (actor.can_conduct or actor.user_id == target_owner_id):
        raise FiveSPermissionDeniedError("Only the target's owner or a lab operator can review this audit.")
    if actor.user_id == auditor_id and not (actor.can_manage and target_owner_id in (None, actor.user_id)):
        raise ReviewerIsAuditorError()


def reviews_own_audit(actor: FiveSActor, *, auditor_id: int) -> bool:
    return actor.user_id == auditor_id


def ensure_can_cancel(actor: FiveSActor, *, auditor_id: int) -> None:
    if not (actor.can_manage or actor.user_id == auditor_id):
        raise FiveSPermissionDeniedError("Only the auditor or a 5S manager can cancel this audit.")


def ensure_can_change_photo(actor: FiveSActor, *, uploader_id: int) -> None:
    if not (actor.can_conduct or actor.user_id == uploader_id):
        raise FiveSPermissionDeniedError("Only the person who uploaded the photo or a lab operator can change it.")


def ensure_can_delete_photo(actor: FiveSActor, *, uploader_id: int) -> None:
    if actor.user_id != uploader_id:
        raise FiveSPermissionDeniedError("Only the person who uploaded the photo can delete it.")


def can_read_fix(actor: FiveSActor, *, auditor_id: int, target_owner_id: int | None, fix_owner_id: int) -> bool:
    """Whoever reads the audit, plus the fix owner (who may not otherwise see the audit)."""
    return (
        can_read_audit(actor, auditor_id=auditor_id, target_owner_id=target_owner_id) or actor.user_id == fix_owner_id
    )


def ensure_can_raise_fix(actor: FiveSActor, *, auditor_id: int) -> None:
    """The auditor, a lab operator or a 5S manager raises fixes from an answer."""
    if not (actor.can_conduct or actor.can_manage or actor.user_id == auditor_id):
        raise FiveSPermissionDeniedError("Only the auditor or a lab operator can raise a fix on this audit.")


def ensure_can_edit_fix(actor: FiveSActor, *, auditor_id: int, raised_by_id: int | None) -> None:
    if not (actor.can_manage or actor.user_id in (auditor_id, raised_by_id)):
        raise FiveSPermissionDeniedError("Only the auditor, whoever raised the fix or a 5S manager can change it.")


def ensure_can_complete_fix(actor: FiveSActor, *, fix_owner_id: int) -> None:
    """I9: the fix owner or a lab operator marks it done."""
    if not (actor.can_conduct or actor.can_manage or actor.user_id == fix_owner_id):
        raise FiveSPermissionDeniedError("Only the fix owner or a lab operator can mark this fix done.")


def ensure_can_verify_fix(
    actor: FiveSActor, *, auditor_id: int, target_owner_id: int | None, completed_by_id: int | None
) -> None:
    """I9: the auditor, the target owner or an operator verifies, but not the person who did the fix.

    Exception: a 5S manager verifies their own fix.
    """
    if not (actor.can_conduct or actor.can_manage or actor.user_id in (auditor_id, target_owner_id)):
        raise FiveSPermissionDeniedError("Only the auditor, the target's owner or a lab operator can verify this fix.")
    if actor.user_id == completed_by_id and not actor.can_manage:
        raise FiveSPermissionDeniedError("Someone other than the person who did the fix verifies it.")


def ensure_can_reopen_fix(actor: FiveSActor, *, auditor_id: int, target_owner_id: int | None) -> None:
    if not (actor.can_conduct or actor.can_manage or actor.user_id in (auditor_id, target_owner_id)):
        raise FiveSPermissionDeniedError("Only the auditor, the target's owner or a lab operator can reopen this fix.")


def ensure_can_cancel_fix(actor: FiveSActor, *, auditor_id: int, raised_by_id: int | None) -> None:
    if not (actor.can_manage or actor.user_id in (auditor_id, raised_by_id)):
        raise FiveSPermissionDeniedError("Only the auditor, whoever raised the fix or a 5S manager can cancel it.")


def ensure_can_add_after_photo(actor: FiveSActor, *, fix_owner_id: int) -> None:
    ensure_can_complete_fix(actor, fix_owner_id=fix_owner_id)


def ensure_can_manage(actor: FiveSActor) -> None:
    """Templates and schedules belong to 5S managers."""
    if not actor.can_manage:
        raise FiveSPermissionDeniedError("Only a 5S manager can change schedules and checklists.")


__all__ = [
    "FiveSActor",
    "ensure_can_manage",
    "can_read_fix",
    "ensure_can_add_after_photo",
    "ensure_can_cancel_fix",
    "ensure_can_complete_fix",
    "ensure_can_edit_fix",
    "ensure_can_raise_fix",
    "ensure_can_reopen_fix",
    "ensure_can_verify_fix",
    "can_read_audit",
    "ensure_can_cancel",
    "ensure_can_change_photo",
    "ensure_can_delete_photo",
    "ensure_can_enter",
    "ensure_can_review",
    "ensure_can_start",
    "ensure_can_submit",
    "reviews_own_audit",
]
