"""Transactional outbox notification dispatch logic for Service Desk."""

import uuid
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.service_desk.contracts import TICKET_TYPE_CHOICES, OutboxChannel, OutboxStatus
from core.service_desk.features.tickets.application.policies import can_view_ticket, is_service_desk_admin
from core.service_desk.features.tickets.application.power_automate import flow_body
from core.service_desk.features.tickets.application.shared import actor_display_name
from core.service_desk.models.outbox import NotificationOutbox
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.watcher import TicketWatcher
from core.users.public import LabsPermission, lab_management_email_addresses, users_with_permission

User = get_user_model()

BOTH_CHANNELS = (OutboxChannel.EMAIL, OutboxChannel.IN_APP)
IN_APP_ONLY = (OutboxChannel.IN_APP,)

# Ticket edits that people on the ticket are told about, in display order. Every other edit (impact, urgency,
# external reference, team, labels, parent) stays in the ticket history only: it is triage, not news.
NOTIFIED_UPDATE_FIELDS = {
    "subject": "Subject",
    "priority": "Priority",
    "category": "Category",
    "ticket_type": "Type",
    "due_date": "Due date",
    "description": "Description",
}
# Free text that can be long or sensitive: say that it changed, never copy it into the message.
CHANGED_ONLY_FIELDS = frozenset({"description"})
_TICKET_TYPE_LABELS = dict(TICKET_TYPE_CHOICES)


def _display(field: str, value: Any) -> str:
    if value in (None, ""):
        return "None"
    if field == "ticket_type":
        return str(_TICKET_TYPE_LABELS.get(value, value))
    if field == "due_date":
        from datetime import date

        return f"{date.fromisoformat(value):%a %d %b %Y}"
    return str(value)


def notified_changes(changes: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """The subset of an update's ``changes`` worth notifying about, as display rows ``{field, label, old, new}``."""
    rows = []
    for field, label in NOTIFIED_UPDATE_FIELDS.items():
        change = changes.get(field)
        if change is None:
            continue
        if field in CHANGED_ONLY_FIELDS:
            rows.append({"field": field, "label": label, "old": "", "new": "Updated"})
        else:
            rows.append(
                {
                    "field": field,
                    "label": label,
                    "old": _display(field, change.get("old")),
                    "new": _display(field, change.get("new")),
                }
            )
    return rows


def _get_service_desk_agents_and_admins() -> list[Any]:
    """Active service desk agents and administrators: holders of ``service_desk.handle`` and superusers."""
    return list(users_with_permission(LabsPermission.SERVICE_DESK_HANDLE))


def _team_or_all_agents(ticket: Ticket) -> list[Any]:
    """Agents who should hear about a new/unowned ticket: its team if it has one, otherwise everyone."""
    team = getattr(ticket, "team", None)
    if team is not None:
        members = list(team.members.filter(is_active=True))
        if team.lead and team.lead.is_active and team.lead not in members:
            members.append(team.lead)
        if members:
            return members
    return _get_service_desk_agents_and_admins()


def _watchers(ticket: Ticket) -> list[Any]:
    return [w.user for w in TicketWatcher.objects.filter(ticket=ticket, user__is_active=True).select_related("user")]


# Anti-spam for ticket edits: edits to one ticket are merged into a single pending message per recipient and
# channel, sent once the ticket has been quiet for UPDATE_QUIET_PERIOD, and at the latest UPDATE_MAX_DELAY after
# the first edit (so a long editing session still produces a timely message).
UPDATE_QUIET_PERIOD = timedelta(minutes=5)
UPDATE_MAX_DELAY = timedelta(minutes=15)


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _update_text(ticket: Ticket, actor_names: list[str], rows: list[dict[str, str]]) -> tuple[str, str]:
    """(subject, message) for a merged ticket update."""
    fields = _join([row["label"].lower() for row in rows])
    return (
        f"[{ticket.key}] Ticket Updated: {ticket.subject}",
        f"{_join(actor_names)} updated the {fields} of ticket [{ticket.key}].",
    )


def _merge_changes(existing: list[dict[str, str]], new: list[dict[str, str]]) -> list[dict[str, str]]:
    """Per field: keep the first 'before' and the latest 'now'. A field edited back to its original value is dropped."""
    merged = {row["field"]: dict(row) for row in existing}
    for row in new:
        if row["field"] in merged:
            merged[row["field"]]["new"] = row["new"]
        else:
            merged[row["field"]] = dict(row)
    order = list(NOTIFIED_UPDATE_FIELDS)
    rows = [row for row in merged.values() if row["field"] in CHANGED_ONLY_FIELDS or row["old"] != row["new"]]
    return sorted(rows, key=lambda row: order.index(row["field"]) if row["field"] in order else len(order))


def _queue_coalesced_update(
    ticket: Ticket,
    recipient: Any,
    channel: OutboxChannel,
    rows: list[dict[str, str]],
    *,
    base_payload: dict[str, Any],
    actor_name: str,
) -> None:
    """Merge this edit into the recipient's pending update message for the ticket, or start a new one.

    A pending message is only merged while its ``next_attempt_at`` still equals the hold time stored in its payload:
    once a worker claims it (the claim moves ``next_attempt_at`` to a lease) or a send fails (backoff), the next edit
    starts a fresh message, so nothing is merged into a message that is already being sent.
    """
    now = timezone.now()
    pending = (
        NotificationOutbox.objects.select_for_update()
        .filter(
            recipient=recipient,
            channel=channel.value,
            status=OutboxStatus.PENDING.value,
            payload__event_name="ticket_updated",
            payload__ticket_key=ticket.key,
            next_attempt_at__gt=now,
        )
        .order_by("-created_at")
        .first()
    )
    if pending is not None and pending.payload.get("hold_until") == pending.next_attempt_at.isoformat():
        data = pending.payload
        merged = _merge_changes(data.get("changes") or [], rows)
        if not merged:  # every edit was undone before the message went out
            pending.delete()
            return
        actor_names = data.get("actor_names") or [data.get("actor_name", "System")]
        if actor_name not in actor_names:
            actor_names.append(actor_name)
        hold_until = min(now + UPDATE_QUIET_PERIOD, datetime.fromisoformat(data["first_edit_at"]) + UPDATE_MAX_DELAY)
        subject, message = _update_text(ticket, actor_names, merged)
        pending.payload = {
            **data,
            "ticket_subject": ticket.subject,
            "subject": subject,
            "message": message,
            "changes": merged,
            "actor_names": actor_names,
            "hold_until": hold_until.isoformat(),
        }
        pending.next_attempt_at = hold_until
        pending.save(update_fields=["payload", "next_attempt_at"])
        return

    hold_until = now + UPDATE_QUIET_PERIOD
    subject, message = _update_text(ticket, [actor_name], rows)
    NotificationOutbox.objects.create(
        event_id=base_payload["event_id"],
        recipient=recipient,
        channel=channel.value,
        next_attempt_at=hold_until,
        payload={
            **base_payload,
            "subject": subject,
            "message": message,
            "changes": rows,
            "actor_names": [actor_name],
            "first_edit_at": now.isoformat(),
            "hold_until": hold_until.isoformat(),
        },
    )


def queue_notification(
    *,
    event_id: str,
    recipient: Any,
    channel: OutboxChannel,
    payload: dict[str, Any],
) -> None:
    """Create an outbox record if not already queued for this event/recipient/channel."""
    NotificationOutbox.objects.get_or_create(
        event_id=event_id,
        recipient=recipient,
        channel=channel.value,
        defaults={
            "payload": payload,
            "status": OutboxStatus.PENDING.value,
        },
    )


def queue_address_email(*, event_id: str, address: str, payload: dict[str, Any]) -> None:
    """Queue one e-mail to a mailing-list address (no user account) for this event, at most once."""
    NotificationOutbox.objects.get_or_create(
        event_id=event_id,
        recipient=None,
        recipient_email=address,
        channel=OutboxChannel.EMAIL.value,
        defaults={"payload": payload, "status": OutboxStatus.PENDING.value},
    )


def queue_teams_post(*, event_id: str, payload: dict[str, Any]) -> None:
    """Queue one Power Automate (Teams) delivery for this event, at most once. ``payload["body"]`` is sent as-is."""
    NotificationOutbox.objects.get_or_create(
        event_id=event_id,
        recipient=None,
        recipient_email="",
        channel=OutboxChannel.TEAMS.value,
        defaults={"payload": payload, "status": OutboxStatus.PENDING.value},
    )


def _new_ticket_broadcast(ticket: Ticket) -> dict[str, Any]:
    """Who filed what for an unassigned ticket, for lab management lists and the Teams channel. Never the description."""
    requester = actor_display_name(ticket.requester)
    opened_at = f"{timezone.localtime(ticket.created_at):%a %d %b %Y, %H:%M}" if ticket.created_at else ""
    intro = f"Opened by {requester}{f' on {opened_at}' if opened_at else ''}. No one has been assigned yet."
    facts = [
        {"title": "Priority", "value": ticket.priority.name},
        {"title": "Type", "value": _display("ticket_type", ticket.ticket_type)},
        {"title": "Category", "value": ticket.category.name},
        {"title": "Team", "value": ticket.team.name if ticket.team is not None else "No team"},
        {"title": "Requester", "value": requester},
        {"title": "Opened", "value": opened_at},
        {"title": "Assignee", "value": "Unassigned"},
    ]
    message = "\n".join([intro, "", *(f"{fact['title']}: {fact['value']}" for fact in facts if fact["value"])])
    return {
        "intro": intro,
        "facts": facts,
        "message": message,
        "requester_name": requester,
        "opened_at": opened_at,
        "priority_color": ticket.priority.color_hex or "",
    }


def _queue_unassigned_broadcast(ticket: Ticket, event_id: str, payload: Callable[..., dict[str, Any]]) -> None:
    """E-mail each lab management list about an unassigned ticket (Power Automate gets its own event)."""
    broadcast = _new_ticket_broadcast(ticket)
    group_payload = payload(
        f"New unassigned ticket: {ticket.subject}",
        broadcast["message"],
        intro=broadcast["intro"],
        facts=broadcast["facts"],
        requester_name=broadcast["requester_name"],
        opened_at=broadcast["opened_at"],
        priority_color=broadcast["priority_color"],
        email_template="unassigned_ticket",
        footer_reason="You're receiving this because this address is on the lab management mailing list.",
    )
    for address in lab_management_email_addresses():
        queue_address_email(event_id=event_id, address=address, payload=group_payload)


def _fan_out(
    event_id: str,
    recipients: Iterable[Any],
    channels: Iterable[OutboxChannel],
    payload: dict[str, Any],
    *,
    exclude_pk: int | None,
) -> None:
    """Queue ``payload`` for each distinct recipient (never the actor) on each channel."""
    seen: set[int] = set()
    for recipient in recipients:
        pk = getattr(recipient, "pk", None)
        if pk is None or pk == exclude_pk or pk in seen:
            continue
        seen.add(pk)
        for channel in channels:
            queue_notification(event_id=event_id, recipient=recipient, channel=channel, payload=payload)


def queue_ticket_notifications(
    ticket: Ticket,
    event_name: str,
    actor: Any,
    extra: dict[str, Any] | None = None,
) -> None:
    """Queue appropriate notifications for a ticket lifecycle event inside the active transaction.

    Watchers follow every public event on the ticket; internal notes only go to agents.
    """
    event_id = str(uuid.uuid4())
    actor_pk = getattr(actor, "pk", None)
    base_payload = {
        "event_id": event_id,
        "event_name": event_name,
        "ticket_key": ticket.key,
        "ticket_subject": ticket.subject,
        "actor_id": actor_pk,
        "actor_name": actor_display_name(actor, default="System"),
        # The web app's ticket page (frontend route /service-desk/:key).
        "deep_link": f"/service-desk/{ticket.key}",
        **(extra or {}),
    }

    def payload(subject: str, message: str, **more: Any) -> dict[str, Any]:
        return {**base_payload, "subject": f"[{ticket.key}] {subject}", "message": message, **more}

    def send(
        recipients: Iterable[Any],
        channels: Iterable[OutboxChannel],
        body: dict[str, Any],
        *,
        notify_actor: bool = False,
    ) -> None:
        _fan_out(event_id, recipients, channels, body, exclude_pk=None if notify_actor else actor_pk)

    assignee = ticket.assignee
    if assignee and (not assignee.is_active or not can_view_ticket(assignee, ticket)):
        assignee = None

    with transaction.atomic():
        if event_name == "ticket_created":
            send(
                [ticket.requester],
                BOTH_CHANNELS,
                payload(
                    f"Ticket created: {ticket.subject}", f"Your ticket [{ticket.key}] has been submitted successfully."
                ),
                notify_actor=True,  # confirmation goes to the requester even when they filed it themselves
            )
            if assignee:
                send(
                    [assignee],
                    BOTH_CHANNELS,
                    payload(f"Ticket assigned: {ticket.subject}", f"You have been assigned to ticket [{ticket.key}]."),
                    notify_actor=True,
                )
            send(
                _team_or_all_agents(ticket),
                IN_APP_ONLY,
                payload(
                    f"New service desk ticket: {ticket.subject}",
                    f"A new service desk ticket [{ticket.key}] has been opened.",
                ),
            )
            send(
                _watchers(ticket),
                IN_APP_ONLY,
                payload(f"Watching: {ticket.subject}", f"You are watching [{ticket.key}]."),
            )
            # A ticket that nobody owns (no explicit or automatic assignee, or one who cannot see it) is also sent
            # by e-mail to the lab management mailing lists (admin-managed in core.users), so someone picks it up.
            if assignee is None:
                _queue_unassigned_broadcast(ticket, event_id, payload)

        elif event_name == "ticket_assigned":
            if assignee:
                send(
                    [assignee],
                    BOTH_CHANNELS,
                    payload(f"Ticket assigned: {ticket.subject}", f"You have been assigned to ticket [{ticket.key}]."),
                    notify_actor=True,  # self-assignment still gets a confirmation
                )
            send(
                [ticket.requester, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(
                    f"Assignee updated: {ticket.subject}",
                    f"Ticket [{ticket.key}] is now assigned to {actor_display_name(ticket.assignee, default='nobody')}.",
                ),
            )

        elif event_name == "ticket_updated":
            rows = (extra or {}).get("changes") or []
            if rows:
                seen: set[int] = set()
                for recipient in [ticket.requester, assignee, *_watchers(ticket)]:
                    pk = getattr(recipient, "pk", None)
                    if pk is None or pk == actor_pk or pk in seen:
                        continue
                    seen.add(pk)
                    for channel in BOTH_CHANNELS:
                        _queue_coalesced_update(
                            ticket,
                            recipient,
                            channel,
                            rows,
                            base_payload=base_payload,
                            actor_name=base_payload["actor_name"],
                        )

        elif event_name == "ticket_routed":
            send(
                _team_or_all_agents(ticket),
                IN_APP_ONLY,
                payload(f"Routed to your team: {ticket.subject}", f"Ticket [{ticket.key}] was routed to your queue."),
            )

        elif event_name == "comment_added":
            if extra and extra.get("visibility") == "internal":
                # Internal note: assignee, prior commenting agents and the team lead (in-app only)
                recipients: list[Any] = []
                if assignee:
                    recipients.append(assignee)
                prior_author_ids = (
                    ticket.comments.exclude(author_id=actor_pk).values_list("author_id", flat=True).distinct()
                )
                recipients.extend(User.objects.filter(pk__in=list(prior_author_ids), is_active=True))
                from core.service_desk.features.tickets.application.policies import is_service_desk_agent

                send(
                    [r for r in recipients if is_service_desk_agent(r)],
                    IN_APP_ONLY,
                    payload(
                        f"New internal note: {ticket.subject}", f"A new internal note was added to [{ticket.key}]."
                    ),
                )
            else:
                send(
                    [ticket.requester, assignee, *_watchers(ticket)],
                    BOTH_CHANNELS,
                    payload(f"New comment: {ticket.subject}", f"A new comment was added to ticket [{ticket.key}]."),
                )

        elif event_name == "status_changed":
            send(
                [ticket.requester, assignee, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(
                    f"Status changed to {ticket.status.name}: {ticket.subject}",
                    f"Ticket [{ticket.key}] status changed to {ticket.status.name}.",
                ),
            )

        elif event_name == "ticket_resolved":
            send(
                [ticket.requester, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(
                    f"Resolved: {ticket.subject}",
                    f"Your ticket [{ticket.key}] has been marked as resolved.\n\nResolution:\n{ticket.resolution_summary}",
                    reopen_link=f"/support/tickets/{ticket.key}/reopen",
                    csat_link=f"/support/tickets/{ticket.key}/csat",
                ),
                notify_actor=True,
            )

        elif event_name == "ticket_reopened":
            recipients = [assignee] if assignee else _team_or_all_agents(ticket)
            send(
                [*recipients, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(f"Ticket reopened: {ticket.subject}", f"Ticket [{ticket.key}] has been reopened."),
            )

        elif event_name == "sla_breached":
            sla_kind = (extra or {}).get("sla_kind", "resolution")
            lead = ticket.team.lead if getattr(ticket, "team", None) else None
            send(
                [assignee, lead] if assignee or lead else _team_or_all_agents(ticket),
                BOTH_CHANNELS,
                payload(
                    f"SLA breached ({sla_kind}): {ticket.subject}",
                    f"Ticket [{ticket.key}] has breached its {sla_kind} SLA.",
                ),
            )

        elif event_name == "sla_warning":
            sla_kind = (extra or {}).get("sla_kind", "resolution")
            lead = ticket.team.lead if getattr(ticket, "team", None) else None
            is_escalation = bool((extra or {}).get("is_escalation"))
            if is_escalation:
                recipients = [lead] if lead and lead.is_active else []
            else:
                recipients = [assignee] if assignee else _team_or_all_agents(ticket)
            due = (extra or {}).get("due_at", "")
            due_text = f"{timezone.localtime(datetime.fromisoformat(due)):%a %d %b, %H:%M}" if due else ""
            owner = actor_display_name(ticket.assignee) if ticket.assignee_id else "nobody"
            send(
                recipients,
                BOTH_CHANNELS,
                payload(
                    f"SLA at risk ({sla_kind}): {ticket.subject}",
                    f"Ticket [{ticket.key}] will breach its {sla_kind} SLA on {due_text}. Assigned to {owner}.",
                ),
            )

        elif event_name == "approval_requested":
            approvers = [user for user in ticket.approval.approvers.all() if user.is_active]
            if not approvers:  # every approver is the requester or left: administrators decide
                approvers = [user for user in _get_service_desk_agents_and_admins() if is_service_desk_admin(user)]
            send(
                approvers,
                BOTH_CHANNELS,
                payload(
                    f"Approval needed: {ticket.subject}",
                    f"{actor_display_name(ticket.requester)} asks for your approval of request [{ticket.key}]. "
                    "Work starts after you approve it.",
                ),
            )

        elif event_name == "approval_decided":
            is_approved = bool((extra or {}).get("is_approved"))
            comment = (extra or {}).get("comment", "")
            word = "approved" if is_approved else "rejected"
            send(
                [ticket.requester, *([assignee] if assignee else _team_or_all_agents(ticket))],
                BOTH_CHANNELS,
                payload(
                    f"Request {word}: {ticket.subject}",
                    f"Request [{ticket.key}] was {word} by {base_payload['actor_name']}."
                    + (f"\n\nComment:\n{comment}" if comment else ""),
                ),
            )

        elif event_name == "repair_ready":
            lead = ticket.team.lead if getattr(ticket, "team", None) else None
            send(
                [assignee, lead] if assignee or lead else _team_or_all_agents(ticket),
                IN_APP_ONLY,
                payload(
                    f"Repair needs verification: {ticket.subject}",
                    f"A repair on ticket [{ticket.key}] is finished. Verify it to put the resource back in use.",
                ),
            )

        elif event_name == "repair_verified":
            is_passed = bool((extra or {}).get("is_passed"))
            send(
                [ticket.requester, assignee, *_watchers(ticket)] if is_passed else [assignee],
                IN_APP_ONLY,
                payload(
                    f"{'Back in use' if is_passed else 'Repair check failed'}: {ticket.subject}",
                    f"The resource on ticket [{ticket.key}] passed its check and is back in use."
                    if is_passed
                    else f"The repair on ticket [{ticket.key}] did not pass its check.",
                ),
            )

        # Power Automate (Teams): plain data for the flow to design its own message; see power_automate.py.
        if getattr(settings, "SERVICE_DESK_TEAMS_WORKFLOW_URL", ""):
            body = flow_body(
                ticket,
                event_name,
                event_id=event_id,
                actor=actor,
                assignee=assignee,
                extra=extra,
                occurred_at=timezone.now(),
            )
            if body is not None:
                queue_teams_post(event_id=event_id, payload={"body": body})
