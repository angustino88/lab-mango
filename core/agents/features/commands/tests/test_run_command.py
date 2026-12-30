"""run_command (owner decision D13): one free-form command line, run once as the agent service, output returned."""

from __future__ import annotations

from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.agents.models import AgentCommand, AgentCommandStatus

from .conftest import client_for, make_user
from .test_restart_commands import CLAIM, _command, agent_post, create, queue_signed, report

S = AgentCommandStatus
RUN: dict[str, Any] = {
    "action": "run_command",
    "params": {"command_line": "ipconfig /all"},
    "reason": "Check the network",
}
OUTPUT = {
    "exit_code": 0,
    "stdout": "Windows IP Configuration\r\n",
    "stderr": "",
    "duration_ms": 412,
    "is_truncated": False,
    "is_timed_out": False,
}


def _claimed(client, identity, device_key, capture, body=RUN):
    command = queue_signed(client, identity, capture, body)
    agent_post(identity, device_key, CLAIM)
    return command


def _body(**params):
    return {**RUN, "params": {**RUN["params"], **params}}


# --- Create ------------------------------------------------------------------------------------------------------


def test_defaults_are_filled_in_and_signed(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, _ = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks, RUN)
    expected = {"shell": "cmd", "command_line": "ipconfig /all", "timeout_seconds": 60}
    assert command.params == expected
    assert command.envelope is not None and command.envelope["params"] == expected
    assert command.reason == "Check the network"


def test_the_command_line_is_kept_exactly(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, _ = agent
    line = '  Get-Service | Where-Object Status -eq "Stopped"\n  Get-Date  '
    command = queue_signed(
        operator_client,
        identity,
        django_capture_on_commit_callbacks,
        _body(shell="powershell", command_line=line, timeout_seconds=300),
    )
    assert command.params == {"shell": "powershell", "command_line": line, "timeout_seconds": 300}


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"action": "run_command", "reason": "x"}, "command_line"),
        (_body(command_line="   "), "command_line"),
        (_body(command_line="x" * 8001), "command_line"),
        (_body(command_line="dir\x00"), "command_line"),
        (_body(shell="bash"), "shell"),
        (_body(timeout_seconds=4), "timeout_seconds"),
        (_body(timeout_seconds=601), "timeout_seconds"),
        ({**RUN, "reason": "  "}, "reason"),
        ({**RUN, "params": {**RUN["params"], "lines": 10}}, "lines"),
        ({"action": "restart", "params": {"command_line": "dir"}}, "command_line"),
    ],
)
def test_bad_requests_are_refused(signing_key, operator_client, agent, body, field):
    identity, _ = agent
    response = create(operator_client, identity, body)
    assert response.status_code == 422, response.json()
    assert field in str(response.json()["error"]["details"])
    assert not AgentCommand.objects.exists()


def test_database_refuses_a_command_line_without_a_reason(signing_key, operator, agent):
    identity, _ = agent
    with pytest.raises(IntegrityError), transaction.atomic():
        _command(operator, identity, S.QUEUED, action="run_command", reason="")


def test_runs_during_a_booking_without_an_override(signing_key, operator_client, agent, booking_in_progress):
    identity, _ = agent
    assert create(operator_client, identity, RUN).status_code == 201


def test_override_is_refused(signing_key, operator_client, agent):
    identity, _ = agent
    response = create(operator_client, identity, {**RUN, "is_booking_override": True})
    assert response.status_code == 422
    assert "is_booking_override" in str(response.json()["error"]["details"])


def test_needs_agent_manage(signing_key, agent):
    identity, _ = agent
    member = client_for(make_user("run-member", "member"))
    assert create(member, identity, RUN).status_code == 403
    assert not AgentCommand.objects.exists()


# --- Reports -----------------------------------------------------------------------------------------------------


def test_output_is_returned(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = _claimed(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    assert report(identity, device_key, command, "acked").status_code == 200
    result = {**OUTPUT, "exit_code": 1, "stderr": "Access is denied.\r\n"}

    done = report(identity, device_key, command, "succeeded", result=result)

    assert done.status_code == 200, done.json()
    detail = operator_client.get(f"/api/agents/{identity.pk}/commands/{command.pk}").json()["data"]
    assert detail["status"]["value"] == "succeeded"
    assert detail["result"] == result


def test_a_timeout_fails_with_the_output_so_far(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _claimed(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    result = {**OUTPUT, "exit_code": None, "stdout": "Pinging...\r\n", "is_timed_out": True}

    response = report(identity, device_key, command, "failed", result=result, result_code="command_timed_out")

    assert response.status_code == 200, response.json()
    command.refresh_from_db()
    assert command.status == S.FAILED
    assert command.result == result
    assert command.result_code == "command_timed_out"


def test_a_failure_without_output_is_accepted(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = _claimed(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    assert report(identity, device_key, command, "failed", result_code="shell_not_found").status_code == 200
    command.refresh_from_db()
    assert command.result is None


@pytest.mark.parametrize(
    "result",
    [
        None,
        {"stdout": "", "stderr": ""},
        {**OUTPUT, "exit_code": "0"},
        {**OUTPUT, "exit_code": True},
        {**OUTPUT, "stdout": ["a"]},
        {**OUTPUT, "stdout": "x" * 300_000},
    ],
)
def test_succeeded_needs_output_of_its_shape(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, result
):
    identity, device_key = agent
    command = _claimed(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    assert report(identity, device_key, command, "succeeded", result=result).status_code == 422
    command.refresh_from_db()
    assert command.status == S.DISPATCHED


def test_other_actions_still_refuse_a_result_on_failed(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _claimed(
        operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": "collect_logs"}
    )
    assert report(identity, device_key, command, "failed", result={"lines": []}).status_code == 422


def test_database_allows_a_result_only_once_finished(signing_key, operator, agent):
    identity, _ = agent
    now = timezone.now()
    _command(
        operator, identity, S.FAILED, action="run_command", reason="x", acked_at=now, completed_at=now, result=OUTPUT
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        _command(operator, identity, S.CANCELLED, action="run_command", reason="x", completed_at=now, result=OUTPUT)
