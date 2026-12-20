"""Ticket events are sent to the Power Automate flow as plain data that matches the published JSON Schema."""

import json
from pathlib import Path

import environ
import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction
from jsonschema import validate

from config.settings.service_desk import service_desk_settings
from core.infrastructure.teams.service import TeamsPostCode, TeamsPostResult
from core.service_desk.features.tickets.application import tasks as outbox_tasks
from core.service_desk.features.tickets.application.add_comment import AddCommentInput, add_comment
from core.service_desk.features.tickets.application.assign_ticket import AssignTicketInput, assign_ticket
from core.service_desk.features.tickets.application.create_ticket import CreateTicketInput, create_ticket
from core.service_desk.features.tickets.application.notifications import queue_ticket_notifications
from core.service_desk.features.tickets.application.tasks import process_notification_outbox
from core.service_desk.features.tickets.application.transition_ticket import (
    TransitionTicketInput,
    transition_ticket,
)
from core.service_desk.features.tickets.application.update_ticket import UpdateTicketInput, update_ticket
from core.service_desk.models.outbox import NotificationOutbox

WORKFLOW_URL = "https://prod.workflows.example.com/hooks/abc?sig=secret"
SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "docs" / "power-automate-payload.schema.json").read_text(encoding="utf-8")
)


def _new(setup, actor, **kw):
    return create_ticket(
        CreateTicketInput(
            subject=kw.pop("subject", "Fume hood alarm"),
            description="private detail",
            category_id=setup["category"].id,
            **kw,
        ),
        actor=actor,
    )


def _bodies(event_type=None):
    """Bodies queued for the flow (each checked against the published schema), optionally of one event type."""
    bodies = [row.payload["body"] for row in NotificationOutbox.objects.filter(channel="teams").order_by("id")]
    for body in bodies:
        validate(body, SCHEMA)
    return [b for b in bodies if event_type is None or b["event_type"] == event_type]


@pytest.fixture
def flow_on(settings):
    settings.SERVICE_DESK_TEAMS_WORKFLOW_URL = WORKFLOW_URL
    settings.SERVICE_DESK_BASE_URL = "https://mango.example.com"
    return settings


@pytest.fixture
def posts(monkeypatch):
    """Records each POST to the flow; ``posts.result`` is what the fake transport answers."""

    class Recorder(list):
        result = TeamsPostResult(True, False, TeamsPostCode.ACCEPTED, 202)

    calls = Recorder()

    def fake_post(url, payload, *args, **kwargs):
        calls.append((url, payload))
        return calls.result

    monkeypatch.setattr(outbox_tasks, "post_teams_json", fake_post)
    return calls


@pytest.mark.django_db
class TestEvents:
    def test_unassigned_new_ticket(self, service_desk_setup, requester_user, flow_on):
        ticket = _new(service_desk_setup, requester_user)

        (body,) = _bodies()
        assert body["event_type"] == "ticket.created_unassigned"
        assert body["schema_version"] == "1.0"
        assert body["ticket"]["key"] == ticket.key
        assert body["ticket"]["url"] == f"https://mango.example.com/service-desk/{ticket.key}"
        assert body["ticket"]["assignee"] is None
        assert body["ticket"]["requester"] == {"name": "requester1", "email": "requester1@example.com"}
        assert body["ticket"]["status"] == {"name": "Open", "state": "open"}
        assert body["actor"]["email"] == "requester1@example.com"
        assert "private detail" not in json.dumps(body)

    def test_body_carries_a_ready_to_post_card(self, service_desk_setup, requester_user, flow_on):
        ticket = _new(service_desk_setup, requester_user, subject="Hood [click](https://evil.example)")

        (body,) = _bodies()
        card = body["card"]
        assert (card["type"], card["version"]) == ("AdaptiveCard", "1.5")
        heading = card["body"][0]
        assert (heading["text"], heading["color"]) == ("New ticket needs an owner", "Warning")
        facts = {f["title"]: f["value"] for f in card["body"][2]["items"][0]["facts"]}
        assert facts["Ticket"] == f"{ticket.key} · Hood [click] (https://evil.example)"
        assert facts["Assignee"] == "Unassigned"
        assert facts["Priority"] == "Medium" and facts["Requester"] == "requester1"
        assert card["actions"] == [{"type": "Action.OpenUrl", "title": "Open ticket", "url": body["ticket"]["url"]}]
        assert "private detail" not in json.dumps(card)

    def test_assigned_new_ticket_is_not_sent_as_unassigned(self, service_desk_setup, agent_user, flow_on):
        _new(service_desk_setup, agent_user, assignee_id=agent_user.pk)
        assert _bodies() == []

    def test_assignment(self, service_desk_setup, requester_user, agent_user, flow_on):
        ticket = _new(service_desk_setup, requester_user)
        assign_ticket(AssignTicketInput(ticket_key=ticket.key, assignee_id=agent_user.pk), actor=agent_user)

        (body,) = _bodies("ticket.assigned")
        assert body["ticket"]["assignee"] == {"name": "agent1", "email": "agent1@example.com"}
        assert body["summary"] == f"Ticket {ticket.key} is now assigned to agent1."

    def test_public_comment_is_sent_without_its_text_and_internal_note_is_not(
        self, service_desk_setup, requester_user, agent_user, flow_on
    ):
        ticket = _new(service_desk_setup, requester_user)
        add_comment(AddCommentInput(ticket_key=ticket.key, body="visible reply text"), actor=agent_user)
        add_comment(
            AddCommentInput(ticket_key=ticket.key, body="internal text", visibility="internal"), actor=agent_user
        )

        (body,) = _bodies("ticket.comment_added")
        assert body["actor"]["name"] == "agent1"
        assert "visible reply text" not in json.dumps(body) and "internal text" not in json.dumps(_bodies())

    def test_status_change_and_resolution(self, service_desk_setup, requester_user, agent_user, flow_on):
        s = service_desk_setup
        ticket = _new(s, requester_user)
        ticket = transition_ticket(
            TransitionTicketInput(ticket_key=ticket.key, to_status_id=s["status_active"].id, version=ticket.version),
            actor=agent_user,
        )
        transition_ticket(
            TransitionTicketInput(
                ticket_key=ticket.key,
                to_status_id=s["status_resolved"].id,
                version=ticket.version,
                resolution_summary="private resolution text",
                resolution_code="fixed",
            ),
            actor=agent_user,
        )

        (moved,) = _bodies("ticket.status_changed")
        assert moved["ticket"]["status"] == {"name": "In Progress", "state": "active"}
        (resolved,) = _bodies("ticket.resolved")
        assert resolved["details"] == {"resolution_code": {"value": "fixed", "label": "Fixed"}}
        assert "private resolution text" not in json.dumps(resolved)

    def test_sla_breach_from_a_system_job(self, service_desk_setup, requester_user, flow_on):
        ticket = _new(service_desk_setup, requester_user)
        queue_ticket_notifications(ticket, "sla_breached", actor=None, extra={"sla_kind": "response"})

        (body,) = _bodies("ticket.sla_breached")
        assert body["actor"] is None
        assert body["details"] == {"sla_kind": "response"}

    def test_field_edits_are_not_sent(self, service_desk_setup, requester_user, flow_on):
        ticket = _new(service_desk_setup, requester_user)
        update_ticket(
            UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, subject="New subject"),
            actor=requester_user,
        )
        assert [b["event_type"] for b in _bodies()] == ["ticket.created_unassigned"]

    def test_nothing_queued_without_a_workflow_url(self, service_desk_setup, requester_user, settings):
        settings.SERVICE_DESK_TEAMS_WORKFLOW_URL = ""
        _new(service_desk_setup, requester_user)
        assert _bodies() == []

    def test_teams_row_cannot_name_a_user(self, requester_user):
        with pytest.raises(IntegrityError), transaction.atomic():
            NotificationOutbox.objects.create(event_id="e", recipient=requester_user, channel="teams")


@pytest.mark.django_db
class TestDispatch:
    def test_posts_the_body_unchanged(self, service_desk_setup, requester_user, flow_on, posts):
        _new(service_desk_setup, requester_user)
        (queued,) = _bodies()

        process_notification_outbox()

        assert posts == [(WORKFLOW_URL, queued)]
        assert NotificationOutbox.objects.get(channel="teams").status == "sent"

    def test_transient_failure_is_retried_later(self, service_desk_setup, requester_user, flow_on, posts):
        posts.result = TeamsPostResult(False, True, TeamsPostCode.RETRYABLE_HTTP, 503)
        _new(service_desk_setup, requester_user)

        process_notification_outbox()

        row = NotificationOutbox.objects.get(channel="teams")
        assert (row.status, row.attempts, row.error_message) == ("pending", 1, "teams_retryable_http")

    def test_permanent_failure_stops_and_never_records_the_url(
        self, service_desk_setup, requester_user, flow_on, posts
    ):
        posts.result = TeamsPostResult(False, False, TeamsPostCode.HTTP_FAILED, 400)
        _new(service_desk_setup, requester_user)

        process_notification_outbox()

        row = NotificationOutbox.objects.get(channel="teams")
        assert (row.status, row.error_message) == ("failed", "teams_http_failed")


class TestSettings:
    def _settings(self, monkeypatch, url, hosts=""):
        monkeypatch.setenv("SERVICE_DESK_TEAMS_WORKFLOW_URL", url)
        monkeypatch.setenv("SERVICE_DESK_TEAMS_ALLOWED_HOSTS", hosts)
        return service_desk_settings(environ.Env())

    def test_empty_url_turns_the_flow_off(self, monkeypatch):
        assert self._settings(monkeypatch, "")["SERVICE_DESK_TEAMS_WORKFLOW_URL"] == ""

    def test_allowed_https_host_is_accepted(self, monkeypatch):
        result = self._settings(monkeypatch, WORKFLOW_URL, "prod.workflows.example.com")
        assert result["SERVICE_DESK_TEAMS_WORKFLOW_URL"] == WORKFLOW_URL

    @pytest.mark.parametrize(
        ("url", "hosts"),
        [
            (WORKFLOW_URL, ""),
            ("http://prod.workflows.example.com/hooks/abc", "prod.workflows.example.com"),
            ("https://user:pw@prod.workflows.example.com/x", "prod.workflows.example.com"),
            ("https://10.0.0.5/x", "10.0.0.5"),
        ],
    )
    def test_unsafe_urls_fail_closed_without_echoing_them(self, monkeypatch, url, hosts):
        with pytest.raises(ImproperlyConfigured) as error:
            self._settings(monkeypatch, url, hosts)
        assert url not in str(error.value)
