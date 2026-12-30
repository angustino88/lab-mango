"""Typed actions beyond restart: per-action parameters, reason and booking rules, results, shutdown confirmation."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.agents.features.commands import application
from core.agents.models import AgentCommand, AgentCommandStatus, AgentIdentity

from .conftest import make_agent
from .test_restart_commands import CLAIM, _command, agent_post, create, error_code, queue_signed, report

S = AgentCommandStatus
BOOT = "2026-12-21T08:00:00Z"


def _claimed(client, identity, device_key, capture, body):
    command = queue_signed(client, identity, capture, body)
    agent_post(identity, device_key, CLAIM)
    return command


# --- Create: parameters and rules per action ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "params"),
    [
        ({"action": "shutdown", "reason": "Lab closes for the holidays"}, {"delay_seconds": 30}),
        (
            {"action": "logoff", "params": {"delay_seconds": 60, "notify_message": "Bye"}},
            {"delay_seconds": 60, "notify_message": "Bye"},
        ),
        ({"action": "lock"}, {}),
        ({"action": "restart_agent"}, {}),
        ({"action": "collect_logs"}, {"lines": 500}),
        ({"action": "collect_logs", "params": {"lines": 50}}, {"lines": 50}),
        ({"action": "list_processes"}, {}),
    ],
)
def test_each_action_is_queued_with_its_own_parameters(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, body, params
):
    identity, _ = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks, body)
    assert command.action == body["action"]
    assert command.params == params
    assert command.envelope is not None and command.envelope["params"] == params


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"action": "lock", "params": {"delay_seconds": 30}}, "delay_seconds"),
        ({"action": "restart", "params": {"lines": 10}}, "lines"),
        ({"action": "list_processes", "params": {"notify_message": "x"}}, "notify_message"),
        ({"action": "collect_logs", "params": {"lines": 5001}}, "lines"),
        ({"action": "reformat_disk"}, "action"),
    ],
)
def test_parameters_an_action_does_not_take_are_refused(signing_key, operator_client, agent, body, field):
    identity, _ = agent
    response = create(operator_client, identity, body)
    assert response.status_code == 422, response.json()
    assert field in str(response.json()["error"]["details"])
    assert not AgentCommand.objects.exists()


def test_shutdown_always_needs_a_reason(signing_key, operator_client, agent):
    identity, _ = agent
    response = create(operator_client, identity, {"action": "shutdown", "reason": "   "})
    assert response.status_code == 422
    assert "reason" in str(response.json()["error"]["details"])


def test_database_refuses_a_shutdown_without_a_reason(signing_key, operator, agent):
    identity, _ = agent
    with pytest.raises(IntegrityError), transaction.atomic():
        _command(operator, identity, S.QUEUED, action="shutdown", reason="")


@pytest.mark.parametrize("action", ["shutdown", "logoff", "lock"])
def test_user_facing_actions_are_refused_during_a_booking(
    signing_key, operator_client, agent, booking_in_progress, action
):
    identity, _ = agent
    response = create(operator_client, identity, {"action": action, "reason": "Needed"})
    assert response.status_code == 409
    assert error_code(response) == "booking_in_progress"


@pytest.mark.parametrize("action", ["restart_agent", "collect_logs", "list_processes"])
def test_actions_that_leave_the_user_alone_ignore_the_booking(
    signing_key, operator_client, agent, booking_in_progress, action
):
    identity, _ = agent
    assert create(operator_client, identity, {"action": action}).status_code == 201


def test_override_is_refused_for_an_action_that_does_not_affect_the_user(signing_key, operator_client, agent):
    identity, _ = agent
    response = create(
        operator_client, identity, {"action": "list_processes", "is_booking_override": True, "reason": "x"}
    )
    assert response.status_code == 422
    assert "is_booking_override" in str(response.json()["error"]["details"])


def test_lock_with_an_override_runs_during_a_booking(signing_key, operator_client, agent, booking_in_progress):
    identity, _ = agent
    response = create(
        operator_client, identity, {"action": "lock", "is_booking_override": True, "reason": "Unattended screen"}
    )
    assert response.status_code == 201
    assert response.json()["data"]["is_booking_override"] is True


# --- Reports: results and boot time ------------------------------------------------------------------------------


def test_collect_logs_returns_its_lines(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = _claimed(
        operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": "collect_logs"}
    )
    assert report(identity, device_key, command, "acked").status_code == 200
    result = {"lines": ["2026-12-21 INFO started", "2026-12-21 INFO heartbeat ok"], "is_truncated": False}

    done = report(identity, device_key, command, "succeeded", result=result)

    assert done.status_code == 200, done.json()
    detail = operator_client.get(f"/api/agents/{identity.pk}/commands/{command.pk}").json()["data"]
    assert detail["status"]["value"] == "succeeded"
    assert detail["result"] == result


def test_list_processes_returns_the_process_list(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _claimed(
        operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": "list_processes"}
    )
    result = {
        "processes": [
            {"pid": 4, "name": "System", "user": "", "cpu_percent": 0.1, "memory_mb": 0.2, "started_at": BOOT}
        ],
        "is_truncated": False,
    }
    assert report(identity, device_key, command, "succeeded", result=result).status_code == 200
    command.refresh_from_db()
    assert command.result == result


@pytest.mark.parametrize(
    ("action", "result"),
    [
        ("collect_logs", None),
        ("collect_logs", {"processes": []}),
        ("list_processes", {"lines": []}),
        ("list_processes", {"processes": "all of them"}),
    ],
)
def test_a_read_action_needs_a_result_of_its_shape(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, action, result
):
    identity, device_key = agent
    command = _claimed(operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": action})
    response = report(identity, device_key, command, "succeeded", result=result)
    assert response.status_code == 422
    command.refresh_from_db()
    assert command.status == S.DISPATCHED


def test_a_result_is_refused_on_any_other_report(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _claimed(operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": "lock"})
    assert report(identity, device_key, command, "succeeded", result={"lines": []}).status_code == 422
    assert report(identity, device_key, command, "failed", result={"lines": []}).status_code == 422


def test_an_oversized_result_is_refused(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = _claimed(
        operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": "collect_logs"}
    )
    result = {"lines": ["x" * 1000] * 300, "is_truncated": False}
    response = report(identity, device_key, command, "succeeded", result=result)
    assert response.status_code == 422


def test_database_bounds_and_scopes_the_result(signing_key, operator, agent):
    identity, _ = agent
    with pytest.raises(IntegrityError), transaction.atomic():
        _command(operator, identity, S.QUEUED, action="collect_logs", result={"lines": []})
    with pytest.raises(IntegrityError), transaction.atomic():
        _command(
            operator,
            identity,
            S.SUCCEEDED,
            action="collect_logs",
            acked_at=timezone.now(),
            completed_at=timezone.now(),
            result={"lines": ["x" * 300_000]},
        )


@pytest.mark.parametrize("action", ["lock", "restart_agent", "logoff"])
def test_succeeded_without_a_boot_time_for_actions_that_do_not_reboot(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, action
):
    identity, device_key = agent
    command = _claimed(operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": action})
    assert report(identity, device_key, command, "acked").status_code == 200
    assert report(identity, device_key, command, "succeeded", result_code="ok").status_code == 200
    command.refresh_from_db()
    assert command.status == S.SUCCEEDED and command.post_boot_at is None and command.result is None


def test_restart_still_needs_the_new_boot_time(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _claimed(
        operator_client, identity, device_key, django_capture_on_commit_callbacks, {"action": "restart"}
    )
    assert report(identity, device_key, command, "succeeded").status_code == 422


# --- Shutdown: confirmed by silence ------------------------------------------------------------------------------


def _shutting_down(operator, identity, *, minutes_ago: float, last_seen_minutes_ago: float | None):
    now = timezone.now()
    pending = now - timedelta(minutes=minutes_ago)
    AgentIdentity.objects.filter(pk=identity.pk).update(
        last_seen_at=None if last_seen_minutes_ago is None else now - timedelta(minutes=last_seen_minutes_ago)
    )
    return _command(
        operator,
        identity,
        S.REBOOT_PENDING,
        action="shutdown",
        reason="End of term",
        acked_at=pending,
        reboot_pending_at=pending,
        pre_boot_at=pending - timedelta(days=1),
    )


def test_shutdown_succeeds_once_the_agent_goes_quiet(signing_key, operator):
    # Warning of 30 s ran out 3.5 min ago; the last heartbeat came before the computer went off.
    command = _shutting_down(operator, make_agent()[0], minutes_ago=4, last_seen_minutes_ago=3.9)

    first = application.reconcile_commands()
    second = application.reconcile_commands()

    assert first["shut_down"] == 1 and second["shut_down"] == 0
    command.refresh_from_db()
    assert command.status == S.SUCCEEDED and command.result_code == "went_offline" and command.completed_at


def test_shutdown_is_not_confirmed_while_heartbeats_continue(signing_key, operator):
    command = _shutting_down(operator, make_agent()[0], minutes_ago=4, last_seen_minutes_ago=0.5)
    assert application.reconcile_commands()["shut_down"] == 0
    command.refresh_from_db()
    assert command.status == S.REBOOT_PENDING


def test_shutdown_is_not_confirmed_before_the_wait(signing_key, operator):
    command = _shutting_down(operator, make_agent()[0], minutes_ago=2, last_seen_minutes_ago=2)
    assert application.reconcile_commands()["shut_down"] == 0
    command.refresh_from_db()
    assert command.status == S.REBOOT_PENDING


def test_a_shutdown_that_keeps_heartbeating_times_out(signing_key, operator):
    command = _shutting_down(operator, make_agent()[0], minutes_ago=16, last_seen_minutes_ago=0.5)
    counts = application.reconcile_commands()
    assert counts["shut_down"] == 0 and counts["timed_out"] == 1
    command.refresh_from_db()
    assert command.status == S.TIMED_OUT


def test_an_acknowledged_action_without_a_delay_times_out(signing_key, operator):
    command = _command(
        operator, make_agent()[0], S.ACKED, action="lock", params={}, acked_at=timezone.now() - timedelta(minutes=16)
    )
    assert application.reconcile_commands()["timed_out"] == 1
    command.refresh_from_db()
    assert command.status == S.TIMED_OUT


def test_shutdown_lifecycle_through_the_api(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = _claimed(
        operator_client,
        identity,
        device_key,
        django_capture_on_commit_callbacks,
        {"action": "shutdown", "reason": "Lab closed", "params": {"delay_seconds": 10}},
    )
    assert report(identity, device_key, command, "acked").status_code == 200
    assert report(identity, device_key, command, "reboot_pending", boot_time=BOOT).status_code == 200
    command.refresh_from_db()
    assert command.status == S.REBOOT_PENDING and command.reason == "Lab closed"
