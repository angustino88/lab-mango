"""Automatic assignment of new tickets: category delegate, team round robin / load balanced, caps and races."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import close_old_connections

from core.service_desk.contracts import ActivityEventType, AssignmentStrategy
from core.service_desk.exceptions import PermissionDeniedError
from core.service_desk.features.tickets.application.create_ticket import CreateTicketInput, create_ticket
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.outbox import NotificationOutbox
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.ticket import Ticket
from core.service_desk.tests.conftest import _grant_labs_role
from tests.factories import UserFactory


def _agent(username: str):
    user = UserFactory(username=username, email=f"{username}@example.com")
    _grant_labs_role(user, "coord", 410001)
    return user


def _team(members, *, strategy=AssignmentStrategy.ROUND_ROBIN, cap=None) -> ServiceDeskTeam:
    team = ServiceDeskTeam.objects.create(
        name="Lab Ops", code="lab-ops", assignment_strategy=strategy.value, max_open_tickets_per_member=cap
    )
    team.members.set(members)
    return team


def _route(setup, team, delegate=None):
    category = setup["category"]
    category.default_team = team
    category.default_assignee = delegate
    category.save()
    return category


def _new(setup, actor, **kw) -> Ticket:
    return create_ticket(
        CreateTicketInput(
            subject=kw.pop("subject", "Scope broken"), description="d", category_id=setup["category"].id, **kw
        ),
        actor=actor,
    )


def _created_rule(ticket: Ticket) -> str | None:
    activity = TicketActivity.objects.get(ticket=ticket, event_type=ActivityEventType.CREATED.value)
    return activity.payload.get("auto_assignment_rule")


@pytest.mark.django_db
class TestPrecedence:
    def test_manual_team_leaves_ticket_unassigned_and_notifies_team(self, service_desk_setup, requester_user):
        a = _agent("op_a")
        _route(service_desk_setup, _team([a], strategy=AssignmentStrategy.MANUAL))

        ticket = _new(service_desk_setup, requester_user)

        assert ticket.assignee_id is None
        assert _created_rule(ticket) is None
        assert NotificationOutbox.objects.filter(
            recipient=a, payload__event_name="ticket_created", payload__subject__icontains="New service desk ticket"
        ).exists()

    def test_category_delegate_wins_over_team_strategy_and_is_notified(self, service_desk_setup, requester_user):
        a, delegate = _agent("op_a"), _agent("op_delegate")
        _route(service_desk_setup, _team([a]), delegate=delegate)

        ticket = _new(service_desk_setup, requester_user)

        assert ticket.assignee_id == delegate.pk
        assert _created_rule(ticket) == "category_delegate"
        channels = set(
            NotificationOutbox.objects.filter(
                recipient=delegate, payload__subject__icontains="Ticket assigned"
            ).values_list("channel", flat=True)
        )
        assert channels == {"email", "in_app"}
        # The delegate path does not move the team's round-robin cursor.
        assert ServiceDeskTeam.objects.get().last_auto_assignee_id is None

    def test_delegate_without_agent_permission_falls_back_to_team(self, service_desk_setup, requester_user):
        a = _agent("op_a")
        former_agent = UserFactory(username="former")  # holds no service_desk.handle any more
        _route(service_desk_setup, _team([a]), delegate=former_agent)

        ticket = _new(service_desk_setup, requester_user)

        assert ticket.assignee_id == a.pk
        assert _created_rule(ticket) == "round_robin"

    def test_inactive_delegate_falls_back_to_team(self, service_desk_setup, requester_user):
        a, delegate = _agent("op_a"), _agent("op_delegate")
        delegate.is_active = False
        delegate.save()
        _route(service_desk_setup, _team([a]), delegate=delegate)

        assert _new(service_desk_setup, requester_user).assignee_id == a.pk

    def test_requester_is_never_auto_assigned_their_own_ticket(self, service_desk_setup):
        a, b = _agent("op_a"), _agent("op_b")
        _route(service_desk_setup, _team([a, b]), delegate=a)

        ticket = _new(service_desk_setup, a)  # a files a ticket: skip a as delegate and as member

        assert ticket.assignee_id == b.pk

    def test_explicit_assignee_is_kept(self, service_desk_setup, requester_user, agent_user):
        a, b = _agent("op_a"), _agent("op_b")
        _route(service_desk_setup, _team([a]), delegate=b)

        ticket = _new(service_desk_setup, agent_user, assignee_id=agent_user.pk)

        assert ticket.assignee_id == agent_user.pk
        assert _created_rule(ticket) is None

    def test_requester_still_cannot_pre_assign(self, service_desk_setup, requester_user):
        a = _agent("op_a")
        _route(service_desk_setup, _team([a]))
        with pytest.raises(PermissionDeniedError):
            _new(service_desk_setup, requester_user, assignee_id=a.pk)

    def test_no_team_and_no_delegate_stays_unassigned(self, service_desk_setup, requester_user):
        assert _new(service_desk_setup, requester_user).assignee_id is None


@pytest.mark.django_db
class TestRoundRobin:
    def test_cycles_members_in_id_order_and_wraps(self, service_desk_setup, requester_user):
        a, b, c = _agent("op_a"), _agent("op_b"), _agent("op_c")
        _route(service_desk_setup, _team([c, a, b]))

        picked = [_new(service_desk_setup, requester_user).assignee_id for _ in range(4)]

        assert picked == [a.pk, b.pk, c.pk, a.pk]

    def test_skips_inactive_and_non_agent_members(self, service_desk_setup, requester_user):
        a, b = _agent("op_a"), _agent("op_b")
        gone = _agent("op_gone")
        gone.is_active = False
        gone.save()
        plain = UserFactory(username="plain_member")
        _route(service_desk_setup, _team([a, b, gone, plain]))

        picked = {_new(service_desk_setup, requester_user).assignee_id for _ in range(4)}

        assert picked == {a.pk, b.pk}

    def test_removed_cursor_member_does_not_break_rotation(self, service_desk_setup, requester_user):
        a, b, c = _agent("op_a"), _agent("op_b"), _agent("op_c")
        team = _route(service_desk_setup, _team([a, b, c])).default_team
        assert _new(service_desk_setup, requester_user).assignee_id == a.pk
        assert _new(service_desk_setup, requester_user).assignee_id == b.pk
        team.members.remove(b)  # cursor points at someone who left the team

        assert _new(service_desk_setup, requester_user).assignee_id == c.pk

    def test_strategy_is_read_from_the_locked_row(self, service_desk_setup, requester_user):
        a = _agent("op_a")
        team = _route(service_desk_setup, _team([a])).default_team
        # Another transaction switched the team to manual after this category (and its team) was loaded.
        ServiceDeskTeam.objects.filter(pk=team.pk).update(assignment_strategy=AssignmentStrategy.MANUAL.value)

        from core.service_desk.features.tickets.application.auto_assign import pick_auto_assignee

        assert (
            pick_auto_assignee(category=service_desk_setup["category"], team=team, requester_id=requester_user.pk)
            is None
        )

    def test_inactive_team_is_not_used(self, service_desk_setup, requester_user):
        a = _agent("op_a")
        team = _team([a])
        _route(service_desk_setup, team)
        ServiceDeskTeam.objects.filter(pk=team.pk).update(is_active=False)

        assert _new(service_desk_setup, requester_user).assignee_id is None


@pytest.mark.django_db
class TestLoadBalancedAndCap:
    def test_picks_member_with_fewest_open_tickets(self, service_desk_setup, requester_user):
        a, b = _agent("op_a"), _agent("op_b")
        _route(service_desk_setup, _team([a, b], strategy=AssignmentStrategy.LOAD_BALANCED))
        for _ in range(2):
            _new(service_desk_setup, requester_user, subject="pre")
        Ticket.objects.update(assignee=a)  # a holds 2 open tickets, b none

        ticket = _new(service_desk_setup, requester_user)

        assert ticket.assignee_id == b.pk
        assert _created_rule(ticket) == "load_balanced"

    def test_done_tickets_do_not_count_as_load(self, service_desk_setup, requester_user):
        a, b = _agent("op_a"), _agent("op_b")
        _route(service_desk_setup, _team([a, b], strategy=AssignmentStrategy.LOAD_BALANCED))
        first = _new(service_desk_setup, requester_user)  # -> a (tie, first in order)
        assert first.assignee_id == a.pk
        Ticket.objects.filter(pk=first.pk).update(status=service_desk_setup["status_resolved"])

        # Both now have 0 open tickets; the tie goes round robin, to b.
        assert _new(service_desk_setup, requester_user).assignee_id == b.pk
        assert _new(service_desk_setup, requester_user).assignee_id == a.pk

    def test_cap_skips_full_members(self, service_desk_setup, requester_user, agent_user):
        a, b = _agent("op_a"), _agent("op_b")
        held = _new(service_desk_setup, agent_user, assignee_id=a.pk)  # a already holds 1 open ticket
        assert held.assignee_id == a.pk
        _route(service_desk_setup, _team([a, b], cap=1))

        # Plain round robin (empty cursor) would pick a; the cap moves it to b.
        assert _new(service_desk_setup, requester_user).assignee_id == b.pk

    def test_everyone_at_cap_leaves_ticket_unassigned_for_the_team(self, service_desk_setup, requester_user):
        a = _agent("op_a")
        _route(service_desk_setup, _team([a], cap=1))
        assert _new(service_desk_setup, requester_user).assignee_id == a.pk

        overflow = _new(service_desk_setup, requester_user)

        assert overflow.assignee_id is None
        assert NotificationOutbox.objects.filter(
            recipient=a,
            payload__ticket_key=overflow.key,
            payload__subject__icontains="New service desk ticket",
        ).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_creations_for_one_team_get_different_assignees(service_desk_setup, requester_user):
    """Without the team row lock both creations read the same cursor and pick the same member."""
    a, b = _agent("op_a"), _agent("op_b")
    _route(service_desk_setup, _team([a, b]))
    category_id = service_desk_setup["category"].id
    barrier = threading.Barrier(2)

    def create(n: int) -> int:
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            ticket = create_ticket(
                CreateTicketInput(subject=f"race {n}", description="d", category_id=category_id),
                actor=requester_user,
            )
            return ticket.assignee_id
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assignees = sorted(pool.map(create, range(2)))

    assert assignees == sorted([a.pk, b.pk])
