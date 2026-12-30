"""Results (process lists, logs, command output) are cleared after AGENT_COMMAND_RESULT_RETENTION_DAYS."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.agents.features.commands.application import purge_command_results
from core.agents.features.commands.tasks import purge_command_results_task
from core.agents.models import AgentCommand, AgentCommandStatus

S = AgentCommandStatus
OUTPUT = {
    "exit_code": 0,
    "stdout": "secret",
    "stderr": "",
    "duration_ms": 5,
    "is_truncated": False,
    "is_timed_out": False,
}


def _finished(operator, identity, *, days_ago: float, status=S.SUCCEEDED, result=OUTPUT) -> AgentCommand:
    now = timezone.now()
    command = AgentCommand.objects.create(
        agent=identity,
        action="run_command",
        reason="Check",
        params={"shell": "cmd", "command_line": "whoami", "timeout_seconds": 60},
        created_by=operator,
        status=status,
        envelope={"v": 1},
        expires_at=now + timedelta(minutes=5),
        dispatched_at=now,
        acked_at=now,
        completed_at=now,
        result_code="exit_code_0",
        result=result,
    )
    # created_at is set on insert; move the whole timeline back with one update.
    done = now - timedelta(days=days_ago)
    AgentCommand.objects.filter(pk=command.pk).update(
        created_at=done - timedelta(minutes=1),
        expires_at=done + timedelta(minutes=4),
        dispatched_at=done - timedelta(seconds=50),
        acked_at=done - timedelta(seconds=40),
        completed_at=done,
    )
    return command


def test_old_results_are_cleared_and_the_row_is_kept(db, settings, operator, agent):
    settings.AGENT_COMMAND_RESULT_RETENTION_DAYS = 30
    identity, _ = agent
    old = _finished(operator, identity, days_ago=31)
    failed = _finished(operator, identity, days_ago=40, status=S.FAILED)
    recent = _finished(operator, identity, days_ago=29)

    assert purge_command_results() == 2

    for command in (old, failed, recent):
        command.refresh_from_db()
    assert old.result is None and failed.result is None
    assert recent.result == OUTPUT
    assert (old.status, old.result_code, old.reason) == (S.SUCCEEDED, "exit_code_0", "Check")


def test_running_twice_changes_nothing_more(db, settings, operator, agent):
    settings.AGENT_COMMAND_RESULT_RETENTION_DAYS = 30
    identity, _ = agent
    for _ in range(3):
        _finished(operator, identity, days_ago=60)

    assert purge_command_results(batch_size=2) == 3
    assert purge_command_results(batch_size=2) == 0
    assert not AgentCommand.objects.filter(result__isnull=False).exists()


def test_zero_keeps_results_forever(db, settings, operator, agent):
    settings.AGENT_COMMAND_RESULT_RETENTION_DAYS = 0
    identity, _ = agent
    command = _finished(operator, identity, days_ago=3650)

    assert purge_command_results() == 0
    command.refresh_from_db()
    assert command.result == OUTPUT


def test_the_task_reports_its_count(db, settings, operator, agent):
    settings.AGENT_COMMAND_RESULT_RETENTION_DAYS = 1
    identity, _ = agent
    _finished(operator, identity, days_ago=2)

    assert purge_command_results_task() == {"cleared": 1}


def test_it_runs_daily_by_default():
    entry = settings.CELERY_BEAT_SCHEDULE["agent-command-result-retention"]
    assert entry["task"] == "agents.commands.purge_results"
    assert settings.AGENT_COMMAND_RESULT_RETENTION_DAYS == 30
