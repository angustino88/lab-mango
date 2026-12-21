"""The signer re-checks every row before signing it: a row written past the API is never signed."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from core.agents.features.commands.application import sign_command
from core.agents.models import AgentCommand, AgentCommandStatus, AgentIdentity

from .conftest import make_user

S = AgentCommandStatus


def _row(operator, identity, **values) -> AgentCommand:
    """A queued, unsigned row written straight to the database (as a bug or an injection could)."""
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
    return AgentCommand.objects.create(**{**defaults, **values})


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
        ({"expires_at": timezone.now() + timedelta(days=2)}, "rules"),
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
