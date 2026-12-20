"""New tickets are posted to the configured Microsoft Teams channel through the transactional outbox."""

import environ
import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction

from config.settings.service_desk import service_desk_settings
from core.infrastructure.teams.service import TeamsPostCode, TeamsPostResult
from core.service_desk.features.tickets.application import tasks as outbox_tasks
from core.service_desk.features.tickets.application.create_ticket import CreateTicketInput, create_ticket
from core.service_desk.features.tickets.application.tasks import process_notification_outbox
from core.service_desk.models.outbox import NotificationOutbox

WORKFLOW_URL = "https://prod.workflows.example.com/hooks/abc?sig=secret"


def _new(setup, actor):
    return create_ticket(
        CreateTicketInput(subject="Fume hood alarm", description="private detail", category_id=setup["category"].id),
        actor=actor,
    )


def _teams_rows():
    return NotificationOutbox.objects.filter(channel="teams")


@pytest.fixture
def teams_on(settings):
    settings.SERVICE_DESK_TEAMS_WORKFLOW_URL = WORKFLOW_URL
    settings.SERVICE_DESK_BASE_URL = "https://mango.example.com"
    return settings


@pytest.fixture
def posts(monkeypatch):
    """Records each Teams POST; ``posts.result`` is what the fake transport answers."""

    class Recorder(list):
        result = TeamsPostResult(True, False, TeamsPostCode.ACCEPTED, 202)

    calls = Recorder()

    def fake_post(url, payload, *args, **kwargs):
        calls.append((url, payload))
        return calls.result

    monkeypatch.setattr(outbox_tasks, "post_teams_json", fake_post)
    return calls


@pytest.mark.django_db
class TestQueueing:
    def test_new_ticket_queues_one_teams_post_when_configured(self, service_desk_setup, requester_user, teams_on):
        ticket = _new(service_desk_setup, requester_user)

        row = _teams_rows().get()
        assert row.recipient_id is None and row.recipient_email == ""
        assert row.payload["ticket_key"] == ticket.key
        assert {"title": "Category", "value": "General Hardware"} in row.payload["facts"]
        assert "private detail" not in str(row.payload)

    def test_assigned_ticket_is_not_posted(self, service_desk_setup, agent_user, teams_on):
        create_ticket(
            CreateTicketInput(
                subject="Mine",
                description="d",
                category_id=service_desk_setup["category"].id,
                assignee_id=agent_user.pk,
            ),
            actor=agent_user,
        )
        assert not _teams_rows().exists()

    def test_nothing_queued_without_a_workflow_url(self, service_desk_setup, requester_user, settings):
        settings.SERVICE_DESK_TEAMS_WORKFLOW_URL = ""
        _new(service_desk_setup, requester_user)
        assert not _teams_rows().exists()

    def test_teams_row_cannot_name_a_user(self, requester_user):
        with pytest.raises(IntegrityError), transaction.atomic():
            NotificationOutbox.objects.create(event_id="e", recipient=requester_user, channel="teams")


@pytest.mark.django_db
class TestDispatch:
    def test_posts_adaptive_card_with_facts_and_link(self, service_desk_setup, requester_user, teams_on, posts):
        ticket = _new(service_desk_setup, requester_user)

        process_notification_outbox()

        assert len(posts) == 1
        url, message = posts[0]
        assert url == WORKFLOW_URL
        card = message["attachments"][0]["content"]
        assert message["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
        assert card["body"][0]["text"] == f"[{ticket.key}] New unassigned ticket: Fume hood alarm"
        fact_set = next(block for block in card["body"] if block["type"] == "FactSet")
        assert {"title": "Priority", "value": "Medium"} in fact_set["facts"]
        assert card["actions"][0]["url"] == f"https://mango.example.com/service-desk/{ticket.key}"
        assert _teams_rows().get().status == "sent"

    def test_transient_failure_is_retried_later(self, service_desk_setup, requester_user, teams_on, posts):
        posts.result = TeamsPostResult(False, True, TeamsPostCode.RETRYABLE_HTTP, 503)
        _new(service_desk_setup, requester_user)

        process_notification_outbox()

        row = _teams_rows().get()
        assert (row.status, row.attempts) == ("pending", 1)
        assert row.error_message == "teams_retryable_http"

    def test_permanent_failure_stops_and_never_records_the_url(
        self, service_desk_setup, requester_user, teams_on, posts
    ):
        posts.result = TeamsPostResult(False, False, TeamsPostCode.HTTP_FAILED, 400)
        _new(service_desk_setup, requester_user)

        process_notification_outbox()

        row = _teams_rows().get()
        assert row.status == "failed"
        assert row.error_message == "teams_http_failed"
        assert "secret" not in row.error_message


class TestSettings:
    def _settings(self, monkeypatch, url, hosts=""):
        monkeypatch.setenv("SERVICE_DESK_TEAMS_WORKFLOW_URL", url)
        monkeypatch.setenv("SERVICE_DESK_TEAMS_ALLOWED_HOSTS", hosts)
        return service_desk_settings(environ.Env())

    def test_empty_url_turns_the_post_off(self, monkeypatch):
        assert self._settings(monkeypatch, "")["SERVICE_DESK_TEAMS_WORKFLOW_URL"] == ""

    def test_allowed_https_host_is_accepted(self, monkeypatch):
        result = self._settings(monkeypatch, WORKFLOW_URL, "prod.workflows.example.com")
        assert result["SERVICE_DESK_TEAMS_WORKFLOW_URL"] == WORKFLOW_URL

    @pytest.mark.parametrize(
        ("url", "hosts"),
        [
            (WORKFLOW_URL, ""),  # host not allow-listed
            ("http://prod.workflows.example.com/hooks/abc", "prod.workflows.example.com"),  # not HTTPS
            ("https://user:pw@prod.workflows.example.com/x", "prod.workflows.example.com"),  # credentials
            ("https://10.0.0.5/x", "10.0.0.5"),  # private address
        ],
    )
    def test_unsafe_urls_fail_closed_without_echoing_them(self, monkeypatch, url, hosts):
        with pytest.raises(ImproperlyConfigured) as error:
            self._settings(monkeypatch, url, hosts)
        assert url not in str(error.value)
