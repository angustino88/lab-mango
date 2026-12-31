"""Read-side selectors for agent commands."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from uuid import UUID

from django.db.models import BooleanField, ExpressionWrapper, Q, QuerySet
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Lower
from django.utils import timezone

from core.agents.models import (
    OPEN_COMMAND_STATUSES,
    AgentCommand,
    AgentCommandAction,
    AgentCommandStatus,
    AgentIdentity,
)
from core.common.domain.errors import NotFound

from . import signing
from .contracts import SoftwareChanged
from .exceptions import AgentCommandNotFound


def require_agent(agent_id: int) -> AgentIdentity:
    """The agent an operator addresses; ``NotFound`` when it does not exist (object check, req CHK-1 step 3)."""
    agent = AgentIdentity.objects.filter(pk=agent_id).first()
    if agent is None:
        raise NotFound("No such agent.")
    return agent


def open_commands() -> QuerySet[AgentCommand]:
    """Commands that have not ended; a computer has at most one (``agent_command_one_open_per_agent``)."""
    return AgentCommand.objects.filter(status__in=OPEN_COMMAND_STATUSES)


def list_agent_commands(*, agent_id: int) -> QuerySet[AgentCommand]:
    """Commands of one agent, newest first (pk tie-breaker). Two queries per page with the count.

    ``result`` (up to 262 144 characters each) is not read; ``is_result_stored`` says whether the detail has one.
    """
    require_agent(agent_id)
    return _summaries(AgentCommand.objects.filter(agent_id=agent_id))


def list_commands(
    *, actions: Sequence[str] = (), statuses: Sequence[str] = (), agent_id: int | None = None
) -> QuerySet[AgentCommand]:
    """Commands of every agent, newest first, each with its computer. Two queries per page with the count."""
    commands = AgentCommand.objects.select_related("agent__equipment")
    if actions:
        commands = commands.filter(action__in=actions)
    if statuses:
        commands = commands.filter(status__in=statuses)
    if agent_id is not None:
        commands = commands.filter(agent_id=agent_id)
    return _summaries(commands)


def _summaries(commands: QuerySet[AgentCommand]) -> QuerySet[AgentCommand]:
    return (
        commands.defer("result")
        .annotate(is_result_stored=ExpressionWrapper(Q(result__isnull=False), output_field=BooleanField()))
        .select_related("created_by", "cancelled_by")
        .order_by("-created_at", "-pk")
    )


def get_agent_command(*, agent_id: int, command_id: UUID) -> AgentCommand:
    command = (
        AgentCommand.objects.select_related("created_by", "cancelled_by")
        .filter(pk=command_id, agent_id=agent_id)
        .first()
    )
    if command is None:
        raise AgentCommandNotFound()
    return command


def pending_command_count(identity: AgentIdentity) -> int:
    """Signed, unexpired commands the agent should fetch: the heartbeat's ``pending_commands`` hint."""
    if not signing.commands_enabled():
        return 0
    return AgentCommand.objects.filter(
        agent=identity,
        status__in=(AgentCommandStatus.QUEUED, AgentCommandStatus.DISPATCHED),
        envelope__isnull=False,
        expires_at__gt=timezone.now(),
    ).count()


def last_software_changes(
    *, agent_ids: Collection[int], names: Collection[str], without_jobs: bool = False
) -> dict[tuple[int, str], SoftwareChanged]:
    """The last command that installed or removed each of these packages (lowercase) on each of these computers and
    worked, by agent and package. ``without_jobs``: only commands that no software job asked for. One query."""
    commands = (
        AgentCommand.objects.annotate(package_key=Lower(KeyTextTransform("package_name", "params")))
        .filter(
            agent_id__in=agent_ids,
            action__in=(AgentCommandAction.INSTALL_SOFTWARE, AgentCommandAction.REMOVE_SOFTWARE),
            status=AgentCommandStatus.SUCCEEDED,
            package_key__in=names,
        )
        .order_by("agent_id", "package_key", "-completed_at")
        .distinct("agent_id", "package_key")
    )
    if without_jobs:
        commands = commands.filter(software_job__isnull=True)
    return {
        (agent_id, key): SoftwareChanged(is_removal=action == AgentCommandAction.REMOVE_SOFTWARE, ended_at=ended_at)
        for agent_id, key, action, ended_at in commands.values_list(
            "agent_id", "package_key", "action", "completed_at"
        )
        if ended_at is not None  # agent_command_completed_iff_terminal
    }


def command_verify_keys() -> list[dict[str, str]]:
    """Public keys an agent pins to verify commands; empty when commands are not configured."""
    if not signing.commands_enabled():
        return []
    return [{"key_id": key.key_id, "public_key": key.public_key} for key in signing.verify_keys()]


__all__ = [
    "command_verify_keys",
    "get_agent_command",
    "last_software_changes",
    "list_agent_commands",
    "list_commands",
    "pending_command_count",
    "require_agent",
]
