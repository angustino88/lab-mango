"""What a viewer may see of a ticket's history and of the tickets it points to.

Agents see everything. Requesters see a ticket's history without internal notes, restricted attachments,
resources they cannot view, or other tickets they cannot open. A history row is hidden when its subject
cannot be confirmed as visible (deny by default), so rows written before the payload carried
``visibility`` / ``is_restricted`` are checked against the comment or attachment itself.
"""

from collections.abc import Iterable
from copy import copy
from typing import Any

from core.service_desk.contracts import ActivityEventType, CommentVisibility
from core.service_desk.features.tickets.application.adapters import get_adapter
from core.service_desk.features.tickets.application.policies import (
    can_view_internal_notes,
    can_view_restricted_attachments,
    is_service_desk_agent,
    visible_tickets,
)
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.comment import TicketComment
from core.service_desk.models.ticket import Ticket

_COMMENT_EVENTS = frozenset(
    {
        ActivityEventType.COMMENT_ADDED.value,
        ActivityEventType.COMMENT_EDITED.value,
        ActivityEventType.COMMENT_DELETED.value,
    }
)
_ATTACHMENT_EVENTS = frozenset({ActivityEventType.ATTACHMENT_ADDED.value, ActivityEventType.ATTACHMENT_REMOVED.value})
_OUTAGE_EVENTS = frozenset(
    {
        ActivityEventType.OUTAGE_STARTED.value,
        ActivityEventType.OUTAGE_REPAIRED.value,
        ActivityEventType.OUTAGE_VERIFIED.value,
        ActivityEventType.OUTAGE_CANCELLED.value,
    }
)
_TICKET_LINK_EVENTS = frozenset({ActivityEventType.TICKET_LINKED.value, ActivityEventType.TICKET_UNLINKED.value})


def visible_ticket_ids(user: Any, ticket_ids: Iterable[int]) -> set[int]:
    """The subset of ``ticket_ids`` that ``user`` may open (one query; none for agents or an empty set)."""
    ids = {pk for pk in ticket_ids if pk is not None}
    if not ids or is_service_desk_agent(user):
        return ids
    return set(visible_tickets(Ticket.objects.filter(pk__in=ids), user).values_list("pk", flat=True))


def visible_ticket_keys(user: Any, ticket_keys: Iterable[str]) -> set[str]:
    """The subset of ``ticket_keys`` that ``user`` may open (one query; none for agents or an empty set)."""
    keys = {key for key in ticket_keys if key}
    if not keys or is_service_desk_agent(user):
        return keys
    return set(visible_tickets(Ticket.objects.filter(key__in=keys), user).values_list("key", flat=True))


def redact_resource_snapshot(
    user: Any,
    resource_type: str,
    resource_id: Any,
    snapshot: Any,
    *,
    seen: dict[tuple[str, Any], bool] | None = None,
) -> dict[str, Any]:
    """The point-in-time resource snapshot, or a placeholder when ``user`` cannot view the resource.

    ``seen`` caches the answer per resource, so a history that names one resource many times looks it up once.
    """
    if user and not getattr(user, "is_superuser", False):
        cache = {} if seen is None else seen
        key = (resource_type, resource_id)
        if key not in cache:
            try:
                cache[key] = bool(get_adapter(resource_type).can_view(resource_id, user))
            except Exception:  # noqa: BLE001 - an unknown or failing adapter hides the snapshot (deny by default)
                cache[key] = False
        if not cache[key]:
            return {"name": f"{resource_type} #{resource_id}", "restricted": True}
    return snapshot or {}


def activities_for_viewer(user: Any, ticket: Ticket, activities: Iterable[TicketActivity]) -> list[TicketActivity]:
    """The rows of ``ticket``'s history that ``user`` may read, redacted where needed.

    Redacted rows are copies; the loaded model instances are never changed.
    """
    rows = list(activities)
    show_internal = can_view_internal_notes(user)
    show_restricted = can_view_restricted_attachments(user)
    if not show_internal:
        rows = _without_internal_comments(ticket, rows)
    if not show_restricted:
        rows = _without_restricted_attachments(ticket, rows)
    if not is_service_desk_agent(user):
        rows = _without_work_notes(rows)
        rows = _with_redacted_snapshots(user, rows)
        rows = _with_hidden_ticket_keys(user, rows)
    return rows


def _without_work_notes(rows: list[TicketActivity]) -> list[TicketActivity]:
    """Hide checklist steps, and the staff notes of a repair; that the resource was out of service stays visible."""
    kept = []
    for row in rows:
        if row.event_type == ActivityEventType.CHECKLIST_UPDATED.value:
            continue
        if row.event_type in _OUTAGE_EVENTS:
            row = copy(row)
            row.payload = {key: value for key, value in _payload(row).items() if key not in ("reason", "notes")}
        kept.append(row)
    return kept


def _payload(row: TicketActivity) -> dict[str, Any]:
    return row.payload if isinstance(row.payload, dict) else {}


def _without_internal_comments(ticket: Ticket, rows: list[TicketActivity]) -> list[TicketActivity]:
    missing = {
        _payload(row).get("comment_id")
        for row in rows
        if row.event_type in _COMMENT_EVENTS and "visibility" not in _payload(row)
    }
    known: dict[Any, str] = {}
    if missing:
        # Includes soft-deleted comments: their delete row must still be checked.
        known = dict(
            TicketComment.objects.filter(ticket=ticket, pk__in=missing - {None}).values_list("pk", "visibility")
        )
    kept = []
    for row in rows:
        if row.event_type in _COMMENT_EVENTS:
            payload = _payload(row)
            visibility = payload.get("visibility", known.get(payload.get("comment_id")))
            if visibility != CommentVisibility.PUBLIC.value:
                continue
        kept.append(row)
    return kept


def _without_restricted_attachments(ticket: Ticket, rows: list[TicketActivity]) -> list[TicketActivity]:
    missing = {
        _payload(row).get("attachment_id")
        for row in rows
        if row.event_type in _ATTACHMENT_EVENTS and "is_restricted" not in _payload(row)
    }
    known: dict[Any, bool] = {}
    if missing:
        # Includes soft-deleted attachments: their remove row must still be checked.
        known = dict(
            TicketAttachment.objects.filter(ticket=ticket, pk__in=missing - {None}).values_list("pk", "is_restricted")
        )
    kept = []
    for row in rows:
        if row.event_type in _ATTACHMENT_EVENTS:
            payload = _payload(row)
            restricted = payload.get("is_restricted", known.get(payload.get("attachment_id"), True))
            if restricted is not False:
                continue
        kept.append(row)
    return kept


def _with_redacted_snapshots(user: Any, rows: list[TicketActivity]) -> list[TicketActivity]:
    """One visibility lookup per distinct linked resource, not per history row."""
    seen: dict[tuple[str, Any], bool] = {}
    result = []
    for row in rows:
        payload = _payload(row)
        if row.event_type == ActivityEventType.RESOURCE_LINKED.value and "snapshot" in payload:
            snapshot = redact_resource_snapshot(
                user, payload.get("resource_type", ""), payload.get("resource_id"), payload["snapshot"], seen=seen
            )
            if snapshot is not payload["snapshot"]:
                row = _copy_with(row, {**payload, "snapshot": snapshot})
        result.append(row)
    return result


def _ticket_keys_in(row: TicketActivity) -> list[str | None]:
    payload = _payload(row)
    if row.event_type in _TICKET_LINK_EVENTS:
        return [payload.get("source"), payload.get("target")]
    if row.event_type == ActivityEventType.CREATED.value:
        return [payload.get("parent")]
    if row.event_type == ActivityEventType.UPDATED.value:
        parent = (payload.get("changes") or {}).get("parent")
        if isinstance(parent, dict):
            return [parent.get("old"), parent.get("new")]
    return []


def _with_hidden_ticket_keys(user: Any, rows: list[TicketActivity]) -> list[TicketActivity]:
    """Replace the keys of other tickets that ``user`` cannot open with ``None``."""
    keys = {key for row in rows for key in _ticket_keys_in(row) if isinstance(key, str) and key}
    if not keys:
        return rows
    visible = visible_ticket_keys(user, keys)

    def shown(key: Any) -> Any:
        return key if key is None or key in visible else None

    result = []
    for row in rows:
        payload = _payload(row)
        if row.event_type in _TICKET_LINK_EVENTS:
            new = {**payload, "source": shown(payload.get("source")), "target": shown(payload.get("target"))}
        elif row.event_type == ActivityEventType.CREATED.value and "parent" in payload:
            new = {**payload, "parent": shown(payload.get("parent"))}
        elif row.event_type == ActivityEventType.UPDATED.value and isinstance(
            (payload.get("changes") or {}).get("parent"), dict
        ):
            parent = payload["changes"]["parent"]
            changes = {
                **payload["changes"],
                "parent": {"old": shown(parent.get("old")), "new": shown(parent.get("new"))},
            }
            new = {**payload, "changes": changes}
        else:
            result.append(row)
            continue
        result.append(row if new == payload else _copy_with(row, new))
    return result


def _copy_with(row: TicketActivity, payload: dict[str, Any]) -> TicketActivity:
    clone = copy(row)
    clone.payload = payload
    return clone
