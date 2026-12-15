"""Audit trail writes; called inside the command transaction so the event commits with the change."""

from typing import Any

from core.labs.models.keys import KeyEvent, KeyLocker, KeySlot


def record_event(
    *,
    actor: Any,
    action: str,
    locker: KeyLocker,
    slot: KeySlot | None = None,
    holder_name: str = "",
    details: dict[str, Any] | None = None,
) -> KeyEvent:
    return KeyEvent.objects.create(
        actor=actor,
        actor_name=actor_name(actor),
        action=action,
        locker=locker,
        slot=slot,
        holder_name=holder_name,
        details=details or {},
    )


def actor_name(user: Any) -> str:
    """Name snapshot kept on history rows: display name, then full name, then username."""
    name = (getattr(user, "display_name", "") or "").strip() or user.get_full_name().strip() or user.get_username()
    return name[:150]
