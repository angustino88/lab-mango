"""What an agent reports is always stored or refused with 4xx, never a server error (review findings B2, B3)."""

from __future__ import annotations

import json

import pytest

from core.agents.exceptions import AgentRequestUnauthenticated
from core.agents.features.commands.application import dispatch_pending_commands, report_command
from core.agents.features.commands.contracts import CommandReportInput
from core.agents.models import AgentCommand, AgentIdentity
from core.agents.models.agent_command import MAX_RESULT_CHARS

from .test_restart_commands import commands_url, queue_signed, report


def _acked(client, agent, capture, body):
    identity, device_key = agent
    command = queue_signed(client, identity, capture, body)
    dispatch_pending_commands(identity)
    assert report(identity, device_key, command, "acked").status_code == 200
    return identity, device_key, command


RUN = {"action": "run_command", "params": {"command_line": "wsl --list"}, "reason": "Check"}
OUTPUT = {"exit_code": 0, "stderr": "", "duration_ms": 1, "is_truncated": False, "is_timed_out": False}


def test_nul_characters_are_dropped(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key, command = _acked(operator_client, agent, django_capture_on_commit_callbacks, RUN)
    result = {**OUTPUT, "stdout": "U\x00b\x00u\x00 done", "\x00extra": ["\x00"]}
    assert report(identity, device_key, command, "succeeded", result=result).status_code == 200
    command.refresh_from_db()
    assert command.result["stdout"] == "Ubu done"
    assert "extra" not in command.result and "\x00extra" not in command.result  # not a documented key


def test_a_number_postgresql_cannot_store_is_a_client_error(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, monkeypatch
):
    identity, device_key, command = _acked(operator_client, agent, django_capture_on_commit_callbacks, RUN)
    dumps = json.dumps  # 1e999 is valid JSON text, and Python reads it as infinity
    monkeypatch.setattr(json, "dumps", lambda value, **kwargs: dumps(value, **kwargs).replace("12345", "1e999"))
    result = {**OUTPUT, "stdout": "", "duration_ms": 12345}
    assert report(identity, device_key, command, "succeeded", result=result).status_code == 422


@pytest.mark.parametrize(("extra", "status"), [(0, 200), (1, 422)])
def test_the_size_limit_is_the_databases(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, extra, status
):
    """Many short lines: compact JSON is much shorter than jsonb::text, which the constraint measures."""
    identity, device_key, command = _acked(
        operator_client, agent, django_capture_on_commit_callbacks, {"action": "collect_logs"}
    )
    lines = ["x" * 40] * 5000
    room = MAX_RESULT_CHARS - len(json.dumps({"lines": [*lines, ""], "is_truncated": False}))
    lines.append("y" * (room + extra))
    response = report(identity, device_key, command, "succeeded", result={"lines": lines, "is_truncated": False})
    assert response.status_code == status, response.content[:300]


def test_what_the_parser_refuses_is_a_client_error(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key, command = _acked(
        operator_client, agent, django_capture_on_commit_callbacks, {"action": "collect_logs"}
    )
    nested: list = []
    for _ in range(500):
        nested = [nested]
    for lines in (nested, ["\ud800"]):
        assert report(identity, device_key, command, "succeeded", result={"lines": lines}).status_code == 400


def test_the_list_leaves_results_to_the_detail(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, django_assert_max_num_queries
):
    identity, device_key, command = _acked(operator_client, agent, django_capture_on_commit_callbacks, RUN)
    [row] = operator_client.get(commands_url(identity)).json()["data"]
    assert row["has_result"] is False and "result" not in row
    report(identity, device_key, command, "succeeded", result={**OUTPUT, "stdout": "secret"})
    with django_assert_max_num_queries(8) as queries:
        [row] = operator_client.get(commands_url(identity)).json()["data"]
    assert row["has_result"] is True and "result" not in row
    assert not any('"result",' in query["sql"] for query in queries.captured_queries)
    detail = operator_client.get(f"{commands_url(identity)}/{command.pk}").json()["data"]
    assert detail["has_result"] is True and detail["result"]["stdout"] == "secret"


def test_turning_the_feature_off_stops_signed_commands(
    signing_key, settings, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, _ = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    settings.AGENT_COMMAND_KEY_ID = ""
    assert dispatch_pending_commands(identity) == []
    settings.AGENT_COMMAND_KEY_ID = "cmd-test-1"
    assert len(dispatch_pending_commands(identity)) == 1
    assert AgentCommand.objects.get(pk=command.pk).status == "dispatched"


def test_a_request_of_the_old_key_gets_and_reports_nothing(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, _ = agent  # as the authentication loaded it, before the computer was enrolled again
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks, RUN)
    AgentIdentity.objects.filter(pk=identity.pk).update(public_key_sha256="0" * 64)
    with pytest.raises(AgentRequestUnauthenticated):
        dispatch_pending_commands(identity)
    with pytest.raises(AgentRequestUnauthenticated):
        report_command(identity, CommandReportInput(command_id=command.pk, status="rejected_by_agent"))
    command.refresh_from_db()
    assert command.status == "queued"
