"""The signer re-checks every row before signing it: a row written past the API is never signed."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from celery import Celery
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from core.agents.features.commands import signing
from core.agents.features.commands.application import queue_command, sign_command
from core.agents.features.commands.contracts import QueueCommandInput
from core.agents.models import AgentCommand, AgentCommandStatus, AgentIdentity

from .conftest import make_agent, make_user

S = AgentCommandStatus


def _row(operator, identity, *, sealed=True, **values) -> AgentCommand:
    """A queued, unsigned row written past ``queue_command``; ``sealed`` gives it a valid request MAC, so the test
    reaches the checks behind it."""
    now = timezone.now().replace(microsecond=0)
    defaults = {
        "agent": identity,
        "action": "restart",
        "params": {"delay_seconds": 30},
        "created_by": operator,
        "status": S.QUEUED,
        "created_at": now,
        "expires_at": now + timedelta(minutes=5),
    }
    command = AgentCommand(**{**defaults, **values})
    if sealed:
        command.request_mac = signing.request_mac(command)
    command.save(force_insert=True)
    return command


def test_a_row_the_api_would_write_is_signed(signing_key, operator, agent):
    identity, _ = agent
    command = _row(
        operator,
        identity,
        action="run_command",
        reason="Check",
        params={
            "shell": "cmd",
            "command_line": "whoami",
            "timeout_seconds": 60,
        },
    )
    assert sign_command(command.pk) is True
    command.refresh_from_db()
    assert command.status == S.QUEUED and command.envelope is not None


def test_the_booking_of_an_override_is_part_of_the_proof(signing_key, operator, agent):
    command = _row(operator, agent[0], override_active_session=True, override_booking_id=1, reason="Agreed")
    assert signing.request_mac_is_valid(command)
    for booking_id in (2, None):
        command.override_booking_id = booking_id
        assert not signing.request_mac_is_valid(command)


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"action": "run_command", "reason": "x", "params": {"shell": "cmd", "command_line": "dir"}}, "differ"),
        (
            {
                "action": "run_command",
                "reason": "x",
                "params": {"shell": "bash", "command_line": "ls", "timeout_seconds": 60},
            },
            "rules",
        ),
        ({"action": "lock", "params": {"command_line": "whoami"}}, "does not take"),
        ({"params": {"delay_seconds": 5}}, "rules"),
        ({"params": {"delay_seconds": 30, "notify_message": ""}}, "differ"),
        ({"expires_at": timezone.now() + timedelta(days=2)}, "expires too late"),
    ],
)
def test_a_row_the_api_would_refuse_is_never_signed(signing_key, operator, agent, values, reason):
    identity, _ = agent
    command = _row(operator, identity, **values)

    assert sign_command(command.pk) is False

    command.refresh_from_db()
    assert command.envelope is None
    assert command.status == S.CANCELLED
    assert command.result_code == "refused_at_signing"
    assert reason in command.result_detail


def test_an_author_without_agent_manage_is_refused(signing_key, agent):
    identity, _ = agent
    member = make_user("sign-member", "member")
    command = _row(member, identity)
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert command.result_detail == "author does not hold agent.manage"


def test_a_deactivated_author_is_refused(signing_key, operator, agent):
    identity, _ = agent
    command = _row(operator, identity)
    operator.is_active = False
    operator.save(update_fields=["is_active"])
    assert sign_command(command.pk) is False


def test_a_revoked_agent_is_refused(signing_key, operator, agent):
    identity, _ = agent
    command = _row(operator, identity)
    AgentIdentity.objects.filter(pk=identity.pk).update(state=AgentIdentity.State.REVOKED)
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert command.result_detail == "agent is not active"


def test_a_row_inserted_in_the_database_in_an_operators_name_is_refused(signing_key, operator, agent):
    """Everything about it is valid, but it was not accepted by the API (review finding B1)."""
    identity, _ = agent
    command = _row(operator, identity, sealed=False)
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert command.result_detail == "row was not written by the API"
    assert command.envelope is None


@pytest.mark.parametrize("change", ["params", "created_by", "agent", "reason", "expires_at", "action"])
def test_a_queued_row_changed_in_the_database_is_refused(signing_key, operator, agent, change):
    identity, _ = agent
    command = _row(operator, identity, reason="Check")
    value = {
        "params": {"delay_seconds": 60},
        "created_by": make_user("sign-other", "coord"),
        "agent": make_agent()[0],
        "reason": "Other",
        "expires_at": command.expires_at + timedelta(seconds=60),
        "action": "logoff",
    }[change]
    AgentCommand.objects.filter(pk=command.pk).update(**{change: value})
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert command.result_detail == "row was not written by the API"


@pytest.mark.parametrize("ttl", [60, 61, 300, 1800])
@pytest.mark.parametrize("offset", [0.0, 0.2, 0.7, 0.999])
@pytest.mark.parametrize("insert_delay", [0.0, 0.4, 1.0])
def test_every_ttl_the_api_accepts_is_signed(
    signing_key, operator, agent, monkeypatch, django_capture_on_commit_callbacks, ttl, offset, insert_delay
):
    """The row is inserted a moment after the expiry is computed, at any fraction of a second (review finding B1)."""
    identity, _ = agent
    requested = timezone.now().replace(microsecond=0) + timedelta(seconds=offset)
    monkeypatch.setattr("core.agents.features.commands.application.timezone.now", lambda: requested)
    command = queue_command(QueueCommandInput(agent_id=identity.pk, action="lock", ttl_seconds=ttl), actor=operator)
    AgentCommand.objects.filter(pk=command.pk).update(created_at=requested + timedelta(seconds=insert_delay))
    assert sign_command(command.pk) is True


def test_a_row_dated_in_the_future_is_refused(signing_key, operator, agent):
    identity, _ = agent
    command = _row(operator, identity)
    later = timezone.now() + timedelta(minutes=4)
    AgentCommand.objects.filter(pk=command.pk).update(created_at=later)
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert command.result_detail == "created in the future"


def test_an_expired_row_is_left_for_reconciliation(signing_key, operator, agent):
    identity, _ = agent
    command = _row(operator, identity)
    past = timezone.now() - timedelta(seconds=1)
    AgentCommand.objects.filter(pk=command.pk).update(created_at=past - timedelta(minutes=5), expires_at=past)
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert (command.status, command.envelope) == (S.QUEUED, None)


def test_only_the_signer_process_may_hold_the_key(signing_key, settings):
    signing.refuse_key_outside_signer()
    settings.AGENT_COMMAND_IS_SIGNER = False
    with pytest.raises(ImproperlyConfigured, match="not the command signer"):
        signing.refuse_key_outside_signer()
    with pytest.raises(ImproperlyConfigured, match="not the command signer"):
        signing.sign(b"message")
    settings.AGENT_COMMAND_SIGNING_KEY_PATH = ""
    signing.refuse_key_outside_signer()  # every other process: no key, nothing to refuse


def test_an_agent_uid_changed_in_the_database_is_refused(signing_key, operator, agent):
    """The envelope is addressed to the UID, so a moved UID would send the command to another computer."""
    identity, _ = agent
    command = _row(operator, identity)
    AgentIdentity.objects.filter(pk=identity.pk).update(agent_uid=uuid.uuid4())
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert command.result_detail == "row was not written by the API"


def test_the_signer_does_not_start_with_an_unusable_key(signing_key, settings, tmp_path):
    signing.check_signer_key()
    good = settings.AGENT_COMMAND_SIGNING_KEY_PATH
    settings.AGENT_COMMAND_SIGNING_KEY_PATH = str(tmp_path / "missing.pem")
    with pytest.raises(ImproperlyConfigured, match="cannot be read"):
        signing.check_signer_key()
    settings.AGENT_COMMAND_SIGNING_KEY_PATH = good
    settings.AGENT_COMMAND_VERIFY_KEYS = "cmd-test-1=other"
    with pytest.raises(ImproperlyConfigured, match="public half"):
        signing.check_signer_key()


def _nothing() -> None:
    pass


def test_the_signer_worker_knows_only_the_signing_task(settings, monkeypatch):
    from config import celery_app

    app = Celery("signer-test", set_as_current=False)
    for name in ("agents.commands.sign", "agents.commands.reconcile", "anything.else"):
        app.task(name=name)(_nothing)
    app.finalize()
    monkeypatch.setattr(celery_app, "app", app)
    settings.AGENT_COMMAND_IS_SIGNER = False
    celery_app.keep_only_signing_on_the_signer()
    assert "anything.else" in app.tasks
    settings.AGENT_COMMAND_IS_SIGNER = True
    celery_app.keep_only_signing_on_the_signer()
    assert set(app.tasks) == {"agents.commands.sign"}
