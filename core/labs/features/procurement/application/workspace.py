"""All workspace writers, including revocations, lock the same purchase first."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.common.domain.errors import Forbidden
from core.labs.features.procurement.exceptions import (
    PurchaseDraftConflict,
    PurchaseDraftValidationFailed,
    PurchaseNotFound,
    PurchasePreconditionFailed,
)
from core.labs.features.procurement.queries import list_purchase_priorities
from core.labs.models import PurchaseAuditEvent, PurchaseGrant, PurchasePresence
from core.users.public import LabsPermission, has_permission, users_with_permission

from . import commands


def _require_active_actor(actor):
    if not actor or not actor.is_active:
        raise Forbidden("An active Labs account is required.")


def shared_orders(*, actor, page):
    _require_active_actor(actor)
    rows = PurchaseGrant.objects.filter(user=actor).select_related("purchase").order_by("-updated_at", "-pk")
    start = (page - 1) * 25
    return {"count": rows.count(), "orders": list(rows[start : start + 25])}


def _share(order, actor, data, request_id):
    username = data["username"]
    grant = order.grants.select_related("user").filter(user__username__iexact=username).first()
    before = grant.role if grant else None
    role = data["role"]
    if role == "remove":
        if not grant:
            return
        target = grant.user
        grant.delete()
        order.presence.filter(user=target).delete()
    else:
        target = users_with_permission(LabsPermission.DASHBOARD_READ).filter(username__iexact=username).first()
        if target is None:
            raise PurchaseDraftValidationFailed("Enter an active Labs username.")
        if has_permission(target, LabsPermission.FINANCE_MANAGE):
            raise PurchaseDraftConflict("This person already has finance access.")
        if before == role:
            return
        if not grant and order.grants.count() >= 100:
            raise PurchaseDraftConflict("This order has reached 100 collaborators.")
        PurchaseGrant.objects.update_or_create(
            purchase=order, user=target, defaults={"role": role, "granted_by": actor}
        )
    PurchaseAuditEvent.objects.create(
        purchase=order,
        actor=actor,
        action="update",
        request_id=request_id,
        before={"role": before},
        after={"workspace": role, "target_id": target.pk},
    )


def _edit(order, actor, data, request_id):
    action = data["action"]
    args = {"purchase_id": order.pk, "request_id": request_id}
    if action == "add":
        # An add advances the parent version, so replay cannot insert a second copy.
        if order.version != data["version"]:
            raise PurchasePreconditionFailed("Order changed. Review before adding.")
        commands.create_draft_line(
            commands.CreateDraftLineInput(**args, if_match=None, line=commands.DraftLineInput(**data["line"])),
            actor=actor,
        )
        return
    item_id = data["item_id"]
    args.update(item_id=item_id, if_match=f'"item-{item_id}-v{data["version"]}"')
    if action == "delete":
        commands.delete_draft_line(commands.DeleteDraftLineInput(**args), actor=actor)
    else:
        commands.update_draft_line(commands.UpdateDraftLineInput(**args, changes=data["line"]), actor=actor)


def _snapshot(order, actor, role, *, unchanged):
    now = timezone.now()
    order.presence.filter(seen__lt=now - timedelta(seconds=30)).delete()
    if not order.presence.filter(user=actor, seen__gte=now - timedelta(seconds=10)).exists():
        PurchasePresence.objects.update_or_create(user=actor, purchase=order)
    events = order.audit_events.select_related("actor").order_by("-occurred_at", "-id")
    activity = []
    for event in events[:25]:
        kind = (event.after or {}).get("workspace")
        activity.append(
            {
                "actor": event.actor.username if event.actor else "System",
                "action": kind or event.action,
                "item_id": event.item_id,
                "occurred_at": event.occurred_at,
            }
        )
    return {
        "order": order,
        "role": role,
        "item_count": order.items.count(),
        "lines": None if unchanged else list(order.items.select_related("priority", "purchase").order_by("pk")[:500]),
        "members": list(order.grants.select_related("user").order_by("user__username")[:100])
        if role == "manager"
        else [],
        "priorities": list(list_purchase_priorities()[:200]),
        "activity": activity,
        "online": list(
            order.presence.filter(user__is_active=True)
            .order_by("user__username")
            .values_list("user__username", flat=True)[:100]
        ),
    }


@transaction.atomic
def workspace(*, actor, purchase_id, data, request_id):
    _require_active_actor(actor)
    manager = has_permission(actor, LabsPermission.FINANCE_MANAGE)
    if not manager and not PurchaseGrant.objects.filter(user=actor, purchase_id=purchase_id).exists():
        raise PurchaseNotFound("Order unavailable.")
    order = commands._locked_purchase(purchase_id)
    role = "manager" if manager else order.grants.filter(user=actor).values_list("role", flat=True).first()
    if not role:
        raise PurchaseNotFound("Order unavailable.")
    action = data["action"]
    if action == "share":
        if not manager:
            raise Forbidden("Only finance managers can change access.")
        _share(order, actor, data, request_id)
    elif action != "sync":
        if role == "viewer":
            raise Forbidden("Read-only access.")
        if action == "export":
            if order.version != data["version"]:
                raise PurchasePreconditionFailed("Order changed. Review before exporting.")
            PurchaseAuditEvent.objects.create(
                purchase=order,
                actor=actor,
                action="update",
                request_id=request_id,
                after={"workspace": "export", "version": order.version},
            )
        else:
            _edit(order, actor, data, request_id)
            order.refresh_from_db()
    return _snapshot(order, actor, role, unchanged=action == "sync" and data.get("version") == order.version)
