"""Audit trail writes; called inside the command transaction so the event commits with the change."""

from typing import Any

from core.labs.models.keys import KeyEvent, KeyLocker, KeySlot


def record_event(
    *,
    actor: Any,
    actor_label: str = "",
    action: str,
    locker: KeyLocker,
    slot: KeySlot | None = None,
    holder_name: str = "",
    details: dict[str, Any] | None = None,
) -> KeyEvent:
    """Append an audit row. ``actor`` is ``None`` for a locker device, named by ``actor_label``."""
    return KeyEvent.objects.create(
        actor=actor,
        actor_name=actor_label[:150] if actor is None else actor_name(actor),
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
