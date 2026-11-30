"""Read side of the tamper-evident purchase audit trail: hashing rules and chain verification."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from django.db.models import QuerySet

from core.labs.models import Purchase, PurchaseAuditEvent


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def event_payload(event: PurchaseAuditEvent) -> dict[str, Any]:
    return {
        "purchase_id": event.purchase_id,
        "item_id": event.item_id,
        "action": event.action,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "actor_ref": event.actor_ref,
        "credential_ref": event.credential_ref,
        "request_id": event.request_id,
        "reason": event.reason,
        "before": event.before,
        "after": event.after,
        "occurred_at": _iso(event.occurred_at),
    }


def compute_event_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + canonical_json(payload)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AuditChainVerification:
    valid: bool
    event_count: int
    hashed_event_count: int
    legacy_event_count: int
    first_broken_event_id: int | None
    head_hash: str


def list_purchase_audit_events(*, purchase_id: int) -> QuerySet[PurchaseAuditEvent]:
    Purchase.objects.get(pk=purchase_id)
    return PurchaseAuditEvent.objects.filter(purchase_id=purchase_id).select_related("actor").order_by("id")


def verify_purchase_audit_chain(*, purchase_id: int) -> AuditChainVerification:
    """Recompute every hash in order. Events written before hashing existed (no hash) may only precede the chain."""
    Purchase.objects.get(pk=purchase_id)
    previous = ""
    hashed = legacy = total = 0
    broken: int | None = None
    for event in PurchaseAuditEvent.objects.filter(purchase_id=purchase_id).order_by("id").iterator():
        total += 1
        if not event.event_hash:
            legacy += 1
            if hashed and broken is None:
                broken = event.pk  # an unhashed row after the chain started was inserted around the commands
            continue
        hashed += 1
        if broken is None and (
            event.prev_hash != previous
            or compute_event_hash(event.prev_hash, event_payload(event)) != event.event_hash
        ):
            broken = event.pk
        previous = event.event_hash
    return AuditChainVerification(
        valid=broken is None,
        event_count=total,
        hashed_event_count=hashed,
        legacy_event_count=legacy,
        first_broken_event_id=broken,
        head_hash=previous,
    )


__all__ = [
    "AuditChainVerification",
    "canonical_json",
    "compute_event_hash",
    "event_payload",
    "list_purchase_audit_events",
    "verify_purchase_audit_chain",
]
