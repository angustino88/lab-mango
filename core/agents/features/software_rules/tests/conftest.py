"""Fixtures of software rules: the ones of software jobs, and shorthands for rules."""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.utils import timezone

from core.agents.features.commands.tests.conftest import make_agent
from core.agents.features.software.tests.conftest import set_software
from core.agents.features.software_jobs.tests.conftest import (  # noqa: F401 - shared fixtures
    _clear_cache,
    agent,
    api_key_client,
    bench,
    booking_in_progress,
    catalog,
    operator,
    operator_client,
    ready_agent,
    repository,
    signing_key,
)
from core.agents.features.software_rules.queries import evaluate, list_software_rules
from core.agents.models import AgentCommand, AgentCommandStatus, SoftwareJob, SoftwareRelease

RULES = "/api/software-rules"
NEWEST = "23.1.0"


def computer(version="", *, bench=None, name="7zip"):  # noqa: F811
    """A computer that is online and ready, with this version of the package."""
    identity, _ = make_agent(bench)
    report(identity, version, name=name)
    return identity


def error_code(response):
    return response.json()["error"]["code"]


def report(identity, version, *, name="7zip"):
    set_software(identity, [("chocolatey", "2.5.1"), *([(name, version)] if version else [])])


def post_rule(client, *, key=None, **body):
    body = {"package_name": "7zip", "scope": "installed", **body}
    return client.post(RULES, body, format="json", HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def states(rule_id=None):
    """How each computer stands: agent id to state, or to what it waits for."""
    rule = list_software_rules().get(pk=rule_id) if rule_id else list_software_rules().get()
    found = evaluate([rule])[rule.pk]
    return {item.agent_id: str(item.waits_for or item.state) for item in found.computers}


def end_command(agent_id, status=AgentCommandStatus.SUCCEEDED, *, detail=""):
    """The last command of this computer ends."""
    command = AgentCommand.objects.filter(agent_id=agent_id).latest("created_at")
    AgentCommand.objects.filter(pk=command.pk).update(
        status=status,
        dispatched_at=timezone.now(),
        acked_at=timezone.now(),
        completed_at=timezone.now(),
        result_detail=detail,
        result_code=str(status),
    )


def offered_for(hours, version=NEWEST):
    SoftwareRelease.objects.filter(version=version).update(created=timezone.now() - timedelta(hours=hours))


def a_day_passes():
    """Since every command ended."""
    ago = timezone.now() - timedelta(hours=24, minutes=1)
    AgentCommand.objects.filter(completed_at__isnull=False).update(completed_at=ago, acked_at=ago)


def jobs():
    return sorted(SoftwareJob.objects.values_list("agent_id", "version"))
