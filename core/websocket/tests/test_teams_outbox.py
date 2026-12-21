"""Shared Teams outbox: queueing, delivery to the Power Automate flow, settings."""

import json
import uuid
from datetime import timedelta
from pathlib import Path

import environ
import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction
from django.utils import timezone
from jsonschema import validate

from config.settings.notifications_teams import notifications_teams_settings
from core.infrastructure.teams.service import TeamsPostCode, TeamsPostResult
from core.users.models import EntraIdentity, User
from core.websocket.contracts import TeamsChannel
from core.websocket.features.teams_delivery import service
from core.websocket.features.teams_delivery.service import deliver_teams_messages, purge_finished
from core.websocket.models import TeamsMessage
from core.websocket.public import queue_teams_message

pytestmark = pytest.mark.django_db

URL = "https://flows.example.com/hook?sig=secret"
TENANT = uuid.UUID(int=7)
SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[1] / "features/teams_delivery/docs/power-automate-payload.schema.json"
    ).read_text(encoding="utf-8")
)


@pytest.fixture
def teams_on(settings):
    settings.NOTIFICATIONS_TEAMS_WORKFLOW_URL = URL
    settings.NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID = TENANT
    settings.NOTIFICATIONS_APP_URL = "https://mango.example.com"
    return settings


@pytest.fixture
def person():
    user = User.objects.create_user(username="teams-person", email="person@example.invalid")
    EntraIdentity.objects.create(user=user, tenant_id=TENANT, object_id=uuid.UUID(int=99))
    return user


@pytest.fixture
def posts(monkeypatch):
    class Recorder(list):
        result = TeamsPostResult(True, False, TeamsPostCode.ACCEPTED, 202)

    calls = Recorder()

    def fake(url, body, **kwargs):
        calls.append((url, body, kwargs))
        return calls.result

    monkeypatch.setattr(service, "post_teams_json", fake)
    return calls


def _queue(**overrides):
    arguments = {
        "event_type": "license.expiring",
        "title": "License expires in 7 days: CANoe",
        "summary": "Plan the renewal.",
        "tone": "warning",
        "facts": [("License", "CANoe"), ("Serial", "")],
        "action": ("Open licenses", "/lab-equipment/license"),
        "data": {"license": "CANoe", "days_left": 7},
    }
    return queue_teams_message(**(arguments | overrides))


class TestQueue:
    def test_nothing_is_queued_when_the_flow_is_off(self, settings, person):
        settings.NOTIFICATIONS_TEAMS_WORKFLOW_URL = ""
        assert _queue(recipient_ids=[person.pk]) == 0
        assert not TeamsMessage.objects.exists()

    def test_user_and_channel_rows_carry_a_ready_card(self, teams_on, person):
        assert _queue(recipient_ids=[person.pk, None, person.pk], channel=TeamsChannel.LAB_OPERATIONS) == 2

        user_row = TeamsMessage.objects.get(audience="user")
        channel_row = TeamsMessage.objects.get(audience="channel")
        assert (user_row.recipient_id, user_row.channel) == (person.pk, "")
        assert (channel_row.recipient_id, channel_row.channel) == (None, "lab_operations")
        card = user_row.body["card"]
        assert card["body"][0]["text"] == "License expires in 7 days: CANoe"
        assert card["body"][2]["items"][0]["facts"] == [{"title": "License", "value": "CANoe"}]
        assert card["actions"] == [
            {
                "type": "Action.OpenUrl",
                "title": "Open licenses",
                "url": "https://mango.example.com/lab-equipment/license",
            }
        ]
        assert user_row.body["link"] == "https://mango.example.com/lab-equipment/license"

    def test_same_event_key_is_queued_once(self, teams_on, person):
        assert _queue(recipient_ids=[person.pk], event_key="lic-1:7d") == 1
        assert _queue(recipient_ids=[person.pk], event_key="lic-1:7d") == 0
        assert TeamsMessage.objects.count() == 1

    def test_no_app_url_means_no_button(self, teams_on, person):
        teams_on.NOTIFICATIONS_APP_URL = ""
        _queue(recipient_ids=[person.pk])
        row = TeamsMessage.objects.get()
        assert row.body["link"] is None and "actions" not in row.body["card"]

    def test_a_row_has_exactly_one_destination(self, person):
        base = {"event_id": uuid.uuid4(), "event_type": "x", "body": {}, "expires_at": timezone.now()}
        with pytest.raises(IntegrityError), transaction.atomic():
            TeamsMessage.objects.create(
                dedupe_key="a", audience="user", recipient=person, channel="lab_operations", **base
            )
        with pytest.raises(IntegrityError), transaction.atomic():
            TeamsMessage.objects.create(dedupe_key="b", audience="channel", channel="somewhere", **base)


class TestDelivery:
    def test_private_chat_body_matches_the_schema(self, teams_on, person, posts):
        _queue(recipient_ids=[person.pk])

        counts = deliver_teams_messages()

        assert counts["sent"] == 1
        ((url, body, kwargs),) = posts
        assert url == URL and kwargs["timeout"] == (3.0, 5.0)
        validate(body, SCHEMA)
        assert body["audience"] == "user" and body["channel"] is None
        assert body["recipient"] == {"tenant_id": str(TENANT), "object_id": str(uuid.UUID(int=99))}
        assert body["event_type"] == "license.expiring" and body["data"] == {"license": "CANoe", "days_left": 7}
        assert TeamsMessage.objects.get().state == "sent"

    def test_each_recipient_gets_its_own_message_id(self, teams_on, person, posts):
        other = User.objects.create_user(username="teams-other", email="other@example.invalid")
        EntraIdentity.objects.create(user=other, tenant_id=TENANT, object_id=uuid.UUID(int=98))
        _queue(recipient_ids=[person.pk, other.pk], channel=TeamsChannel.LAB_OPERATIONS)

        assert deliver_teams_messages()["sent"] == 3

        bodies = [body for _, body, _ in posts]
        for body in bodies:
            validate(body, SCHEMA)
        assert len({body["event_id"] for body in bodies}) == 1
        assert {body["message_id"] for body in bodies} == {
            str(pk) for pk in TeamsMessage.objects.values_list("pk", flat=True)
        }

    def test_batch_stops_claiming_when_its_time_budget_is_spent(self, teams_on, person, posts):
        _queue(recipient_ids=[person.pk])
        assert deliver_teams_messages(budget_seconds=-1)["claimed"] == 0
        assert not posts and TeamsMessage.objects.get().state == "pending"

    def test_channel_post_has_no_recipient(self, teams_on, posts):
        _queue(channel=TeamsChannel.LAB_MANAGEMENT)
        deliver_teams_messages()
        body = posts[0][1]
        validate(body, SCHEMA)
        assert (body["audience"], body["recipient"], body["channel"]) == ("channel", None, "lab_management")

    def test_person_without_verified_identity_is_skipped(self, teams_on, posts):
        stranger = User.objects.create_user(username="no-entra")
        _queue(recipient_ids=[stranger.pk])
        assert deliver_teams_messages()["skipped"] == 1
        assert posts == []
        assert TeamsMessage.objects.get().outcome == "teams_identity_unavailable"

    def test_transient_failure_retries_later(self, teams_on, person, posts):
        posts.result = TeamsPostResult(False, True, TeamsPostCode.RETRYABLE_HTTP, 503)
        _queue(recipient_ids=[person.pk])
        deliver_teams_messages()
        row = TeamsMessage.objects.get()
        assert (row.state, row.attempts, row.outcome) == ("pending", 1, "http_transient")
        assert row.available_at > timezone.now()
        assert deliver_teams_messages()["claimed"] == 0  # backing off

    def test_permanent_failure_stops(self, teams_on, person, posts):
        posts.result = TeamsPostResult(False, False, TeamsPostCode.HTTP_FAILED, 400)
        _queue(recipient_ids=[person.pk])
        deliver_teams_messages()
        assert TeamsMessage.objects.get().state == "failed"

    def test_expired_rows_are_never_sent(self, teams_on, person, posts):
        _queue(recipient_ids=[person.pk], lifetime=timedelta(seconds=-1))
        assert deliver_teams_messages()["expired"] == 1
        assert posts == []

    def test_old_finished_rows_are_purged(self, teams_on, person, posts):
        _queue(recipient_ids=[person.pk])
        deliver_teams_messages()
        assert purge_finished(now=timezone.now()) == 0
        assert purge_finished(now=timezone.now() + timedelta(days=31)) == 1


class TestSettings:
    def _settings(self, monkeypatch, **values):
        for name in (
            "NOTIFICATIONS_TEAMS_WORKFLOW_URL",
            "NOTIFICATIONS_TEAMS_ALLOWED_HOSTS",
            "NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID",
            "NOTIFICATIONS_APP_URL",
        ):
            monkeypatch.setenv(name, values.get(name, ""))
        return notifications_teams_settings(environ.Env())

    def test_off_by_default(self, monkeypatch):
        assert self._settings(monkeypatch)["NOTIFICATIONS_TEAMS_WORKFLOW_URL"] == ""

    def test_valid_configuration(self, monkeypatch):
        result = self._settings(
            monkeypatch,
            NOTIFICATIONS_TEAMS_WORKFLOW_URL=URL,
            NOTIFICATIONS_TEAMS_ALLOWED_HOSTS="flows.example.com",
            NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID=str(TENANT),
            NOTIFICATIONS_APP_URL="https://mango.example.com/",
        )
        assert result["NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID"] == TENANT
        assert result["NOTIFICATIONS_APP_URL"] == "https://mango.example.com"

    @pytest.mark.parametrize(
        "values",
        [
            {"NOTIFICATIONS_TEAMS_WORKFLOW_URL": URL, "NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID": str(TENANT)},
            {
                "NOTIFICATIONS_TEAMS_WORKFLOW_URL": URL,
                "NOTIFICATIONS_TEAMS_ALLOWED_HOSTS": "flows.example.com",
            },
            {"NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID": "not-a-uuid"},
            {"NOTIFICATIONS_APP_URL": "ftp://mango"},
        ],
    )
    def test_unsafe_or_incomplete_configuration_fails_closed(self, monkeypatch, values):
        with pytest.raises(ImproperlyConfigured) as error:
            self._settings(monkeypatch, **values)
        assert URL not in str(error.value)
