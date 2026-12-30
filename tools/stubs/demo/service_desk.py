"""Service desk tickets of the demo lab: teams, categories, and what was said and done on each ticket."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from tools.stubs.demo.inventory import Inventory
from tools.stubs.demo.people import People
from tools.stubs.demo.timeline import Calendar, Event, load

STATUS = {"start": "In Progress", "wait": "Waiting for Customer", "resolve": "Resolved", "close": "Closed"}


class ServiceDesk:
    def __init__(self, calendar: Calendar, people: People, inventory: Inventory) -> None:
        self.calendar = calendar
        self.people = people
        self.inventory = inventory
        self.spec = load("service_desk")

    def events(self) -> list[Event]:
        events = [Event(self.calendar.at(-60, 9), "service desk setup", self._setup)]
        for item in self.spec["tickets"]:
            opened_at = self.calendar.at(item["days"], item["hour"])
            events.append(Event(opened_at, "tickets", self._open(item)))
            for number, step in enumerate(item["steps"]):
                events.append(
                    Event(
                        opened_at + timedelta(hours=step["after"]), "ticket updates", self._update(item, number, step)
                    )
                )
        return events

    def _setup(self) -> bool:
        from core.service_desk.features.tickets.public import (
            CreateCategoryInput,
            CreateLabelInput,
            CreateTeamInput,
            create_category,
            create_label,
            create_team,
        )
        from core.service_desk.models import ServiceDeskTeam, TicketCategory, TicketLabel

        admin = self.people["adam"]
        changed = False
        teams = {}
        for item in self.spec["teams"]:
            team = ServiceDeskTeam.objects.filter(code=item["code"]).first()
            if team is None:
                changed = True
                team = create_team(
                    CreateTeamInput(
                        name=item["name"],
                        code=item["code"],
                        description=item["description"],
                        lead_id=self.people[item["lead"]].pk,
                        member_ids=tuple(self.people[key].pk for key in item["members"]),
                    ),
                    actor=admin,
                )
            teams[item["key"]] = team
        for order, item in enumerate(self.spec["categories"], start=1):
            if not TicketCategory.objects.filter(name=item["name"]).exists():
                changed = True
                create_category(
                    CreateCategoryInput(name=item["name"], sort_order=order, default_team_id=teams[item["team"]].pk),
                    actor=admin,
                )
        for item in self.spec["labels"]:
            if not TicketLabel.objects.filter(name__iexact=item["name"]).exists():
                changed = True
                create_label(CreateLabelInput(name=item["name"], color_hex=item["color"]), actor=admin)
        return changed

    # One ticket -------------------------------------------------------------------------------------------

    def _find(self, item: dict[str, Any]) -> Any | None:
        from core.service_desk.models import Ticket

        return Ticket.objects.filter(requester=self.people[item["by"]], subject=item["subject"]).first()

    def _resources(self, item: dict[str, Any]) -> tuple[tuple[str, str], ...]:
        from core.labs.models import License

        if "bench" in item:
            return (("bench", str(self.inventory.benches[item["bench"]].pk)),)
        if "room" in item:
            return (("room", str(self.inventory.room(item["room"]).pk)),)
        if "license" in item:
            return (("license", str(License.objects.get(sku=item["license"], deleted_at__isnull=True).pk)),)
        return ()

    def _open(self, item: dict[str, Any]) -> Callable[[], bool]:
        from core.service_desk.features.tickets.public import CreateTicketInput, create_ticket
        from core.service_desk.models import TicketCategory

        def run() -> bool:
            if self._find(item) is not None:
                return False
            category = next(entry["name"] for entry in self.spec["categories"] if entry["key"] == item["category"])
            create_ticket(
                CreateTicketInput(
                    subject=item["subject"],
                    description=item["text"],
                    category_id=TicketCategory.objects.get(name=category).pk,
                    linked_resources=self._resources(item),
                    ticket_type=item["type"],
                    impact=item.get("impact", ""),
                    urgency=item.get("urgency", ""),
                ),
                actor=self.people[item["by"]],
            )
            return True

        return run

    def _update(self, item: dict[str, Any], number: int, step: dict[str, Any]) -> Callable[[], bool]:
        """A step runs once: it is skipped when anything has happened on the ticket at or after the step's time."""

        def run() -> bool:
            from django.utils import timezone

            from core.service_desk.models import TicketActivity

            ticket = self._find(item)
            if (
                ticket is None
                or TicketActivity.objects.filter(ticket=ticket, occurred_at__gte=timezone.now()).exists()
            ):
                return False
            getattr(self, f"_{step['do']}")(ticket, self.people[step["who"]], step, f"{item['subject']}:{number}")
            return True

        return run

    def _comment(self, ticket: Any, actor: Any, step: dict[str, Any], key: str, visibility: str = "public") -> None:
        from core.service_desk.features.tickets.public import AddCommentInput, add_comment

        add_comment(AddCommentInput(ticket_key=ticket.key, body=step["text"], visibility=visibility), actor=actor)

    def _note(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        self._comment(ticket, actor, step, key, visibility="internal")

    def _assign(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        from core.service_desk.features.tickets.public import AssignTicketInput, assign_ticket

        assignee = self.people[step["to"]] if "to" in step else actor
        assign_ticket(AssignTicketInput(ticket_key=ticket.key, assignee_id=assignee.pk), actor=actor)

    def _work(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        from core.service_desk.features.tickets.application.work_logs import AddWorkLogInput, add_work_log

        add_work_log(
            AddWorkLogInput(ticket_key=ticket.key, time_spent_minutes=step["minutes"], description=step["text"]),
            actor=actor,
            idempotency_key=uuid5(NAMESPACE_URL, f"labmango-demo:work:{key}"),
            project_response=lambda work_log: {"id": work_log.pk},
        )

    def _rate(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        from core.service_desk.features.tickets.public import SubmitCsatInput, submit_csat

        submit_csat(SubmitCsatInput(ticket_key=ticket.key, score=step["score"], comment=step["text"]), actor=actor)

    def _start(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        self._assign(ticket, actor, step, key)
        self._transition(ticket, actor, step)

    def _wait(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        self._transition(ticket, actor, step, reason=step["text"])

    def _close(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        self._transition(ticket, actor, step)

    def _resolve(self, ticket: Any, actor: Any, step: dict[str, Any], key: str) -> None:
        self._transition(
            ticket,
            actor,
            step,
            resolution_summary=step["text"],
            resolution_code=step["code"],
            root_cause=step.get("cause", ""),
        )

    def _transition(self, ticket: Any, actor: Any, step: dict[str, Any], **fields: str) -> None:
        from core.service_desk.features.tickets.public import TransitionTicketInput, transition_ticket
        from core.service_desk.models import TicketStatus

        ticket.refresh_from_db()
        transition_ticket(
            TransitionTicketInput(
                ticket_key=ticket.key,
                to_status_id=TicketStatus.objects.get(name=STATUS[step["do"]]).pk,
                version=ticket.version,
                **fields,
            ),
            actor=actor,
        )
