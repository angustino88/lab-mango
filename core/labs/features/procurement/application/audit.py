"""Tamper-evident purchase audit trail (hash chain per purchase).

Every purchase mutation appends one ``PurchaseAuditEvent`` in the same transaction as the change. The event
stores ``event_hash = sha256(prev_hash || canonical_json(payload))`` where ``prev_hash`` is the previous hashed
event of the same purchase. Callers hold the purchase row lock (``SELECT ... FOR UPDATE``), which serializes
appends per purchase so the chain cannot fork. A PostgreSQL trigger rejects updates and deletes.
"""

import json
from typing import Any

from django.utils import timezone

from core.labs.features.procurement.queries.audit import canonical_json, compute_event_hash, event_payload
from core.labs.models import Purchase, PurchaseAuditEvent


def actor_ref(actor: Any) -> str:
    """Immutable label for the acting principal; survives removal of the user account."""
    if actor is None or not getattr(actor, "pk", None):
        return "api-key"
    username = actor.get_username() if hasattr(actor, "get_username") else ""
    return f"user:{actor.pk}:{username}"[:255]


def _json_safe(value: Any) -> Any:
    # Round-trip through JSON so the hashed payload equals what PostgreSQL returns on read.
    return None if value is None else json.loads(canonical_json(value))


def record_purchase_audit(
    *,
    purchase: Purchase,
    action: str,
    actor: Any,
    request_id: str,
    before: Any = None,
    after: Any = None,
    item_id: int | None = None,
    entity_type: str = "",
    entity_id: int | None = None,
    reason: str = "",
) -> PurchaseAuditEvent:
    """Append one hashed audit event. The caller MUST hold the purchase row lock."""
    previous = (
        PurchaseAuditEvent.objects.filter(purchase_id=purchase.pk)
        .exclude(event_hash="")
        .order_by("-id")
        .values_list("event_hash", flat=True)
        .first()
    )
    event = PurchaseAuditEvent(
        purchase=purchase,
        item_id=item_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor if getattr(actor, "pk", None) else None,
        actor_ref=actor_ref(actor),
        request_id=(request_id or "")[:128],
        reason=reason,
        before=_json_safe(before),
        after=_json_safe(after),
        occurred_at=timezone.now(),
        prev_hash=previous or "",
    )
    event.event_hash = compute_event_hash(event.prev_hash, event_payload(event))
    event.save()
    return event


__all__ = ["actor_ref", "record_purchase_audit"]
