"""Automatic assignment of new tickets: category delegate first, then the owning team's strategy.

Order of precedence when a ticket is created without an explicit assignee:

1. ``TicketCategory.default_assignee`` (the category's delegate), if they are active, a service desk agent, and
   not the requester.
2. ``ServiceDeskTeam.assignment_strategy`` of the ticket's team:
   - ``manual``: nobody is picked (the team is notified as before);
   - ``round_robin``: the next eligible member after ``last_auto_assignee``, ordered by user id;
   - ``load_balanced``: the eligible member with the fewest open tickets, ties broken round robin.
   Eligible members are active team members who hold ``service_desk.handle`` (or are superusers), are not the
   requester, and are below ``max_open_tickets_per_member`` when the team sets one.
3. Nobody eligible: the ticket stays unassigned and the team (or every agent) is notified, as before.

Race guard: :func:`pick_auto_assignee` must run inside the creating transaction. It locks the team row
(``SELECT ... FOR NO KEY UPDATE``, the same lock ``update_team`` takes) before reading the cursor and the open-ticket counts, so two tickets created at once
for the same team are handed out one after the other.
Load counts open tickets across all teams (a person's whole queue). The category delegate is not subject to the
team's cap. Lock order in ticket creation: team row, then the new
ticket row. The category delegate path reads only and takes no lock.
"""

from dataclasses import dataclass
from typing import Any

from django.db.models import Count

from core.service_desk.contracts import AssignmentStrategy, AutoAssignmentRule, SystemState
from core.service_desk.features.tickets.application.policies import is_service_desk_agent
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.ticket import Ticket
from core.users.public import LabsPermission, users_with_permission


@dataclass(frozen=True, slots=True)
class AutoAssignment:
    assignee: Any
    rule: AutoAssignmentRule


def _category_delegate(category: TicketCategory, *, requester_id: int) -> Any | None:
    delegate = category.default_assignee if category.default_assignee_id else None
    if delegate is None or not delegate.is_active or delegate.pk == requester_id:
        return None
    return delegate if is_service_desk_agent(delegate) else None


def _open_ticket_counts(user_ids: list[int]) -> dict[int, int]:
    """Open (not done) tickets per assignee, in one grouped query."""
    rows = (
        Ticket.objects.filter(assignee_id__in=user_ids)
        .exclude(status__system_state=SystemState.DONE.value)
        .values("assignee_id")
        .annotate(open_count=Count("id"))
        .order_by()
    )
    return {row["assignee_id"]: row["open_count"] for row in rows}


def _rotate(ids: list[int], after: int | None) -> list[int]:
    """``ids`` (ascending) starting just after ``after``, wrapping around."""
    if after is None:
        return ids
    later = [pk for pk in ids if pk > after]
    return later + [pk for pk in ids if pk <= after]


_AUTOMATIC = (AssignmentStrategy.ROUND_ROBIN, AssignmentStrategy.LOAD_BALANCED)


def _pick_from_team(team: ServiceDeskTeam, *, requester_id: int) -> AutoAssignment | None:
    if team.assignment_strategy not in _AUTOMATIC:
        return None  # cheap exit without a lock for manual teams; re-checked on the locked row below

    # Lock the team row: serializes concurrent creations (and update_team) around the cursor and the load counts.
    # NO KEY UPDATE, so inserts that only reference the team (FK checks take KEY SHARE) are not blocked.
    locked = (
        ServiceDeskTeam.objects.select_for_update(no_key=True, of=("self",)).filter(pk=team.pk, is_active=True).first()
    )
    if locked is None:
        return None
    strategy = locked.assignment_strategy
    if strategy not in _AUTOMATIC:
        return None

    agents = users_with_permission(LabsPermission.SERVICE_DESK_HANDLE).values("pk")
    members = {
        user.pk: user
        for user in locked.members.filter(is_active=True, pk__in=agents).exclude(pk=requester_id).order_by("pk")
    }
    if not members:
        return None

    counts = _open_ticket_counts(list(members))
    cap = locked.max_open_tickets_per_member
    order = _rotate(sorted(members), locked.last_auto_assignee_id)
    candidates = [pk for pk in order if cap is None or counts.get(pk, 0) < cap]
    if not candidates:
        return None

    if strategy == AssignmentStrategy.LOAD_BALANCED:
        # min() keeps the first of equals, so ties follow the round-robin order.
        chosen = min(candidates, key=lambda pk: counts.get(pk, 0))
        rule = AutoAssignmentRule.LOAD_BALANCED
    else:
        chosen = candidates[0]
        rule = AutoAssignmentRule.ROUND_ROBIN

    ServiceDeskTeam.objects.filter(pk=locked.pk).update(last_auto_assignee_id=chosen)
    return AutoAssignment(assignee=members[chosen], rule=rule)


def pick_auto_assignee(
    *,
    category: TicketCategory,
    team: ServiceDeskTeam | None,
    requester_id: int,
) -> AutoAssignment | None:
    """Choose an assignee for a new ticket, or ``None`` to leave it unassigned. Call inside the create transaction."""
    delegate = _category_delegate(category, requester_id=requester_id)
    if delegate is not None:
        return AutoAssignment(assignee=delegate, rule=AutoAssignmentRule.CATEGORY_DELEGATE)
    if team is None:
        return None
    return _pick_from_team(team, requester_id=requester_id)
