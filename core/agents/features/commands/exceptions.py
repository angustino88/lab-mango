"""Stable business errors of agent commands; no HTTP concepts beyond an explicit status where no class fits."""

from core.common.domain.errors import Conflict, DomainError, NotFound


class CommandsUnavailable(DomainError):
    """No published command key: the backend cannot issue commands agents would accept."""

    code = "feature_unavailable"
    status_code = 503
    default_message = "Remote commands are not configured on this server."


class AgentCommandNotFound(NotFound):
    code = "not_found"
    default_message = "No such command for this agent."


class AgentNotActive(Conflict):
    code = "agent_not_active"
    default_message = "Commands can only be sent to an active (enrolled) agent."


class CommandAlreadyOpen(Conflict):
    code = "command_already_open"
    default_message = "This agent already has a command that has not finished."


class BookingInProgress(Conflict):
    code = "booking_in_progress"
    default_message = "Someone is using this computer through a booking."


class CommandNotCancellable(Conflict):
    code = "not_cancellable"
    default_message = "Only a command the agent has not acknowledged can be cancelled."


class IllegalCommandReport(Conflict):
    code = "invalid_transition"
    default_message = "This report does not follow the command's current state."


class RestartRateLimited(DomainError):
    code = "rate_limited"
    status_code = 429
    default_message = "Too many restarts in the last 10 minutes. Try again later."


__all__ = [
    "AgentCommandNotFound",
    "AgentNotActive",
    "BookingInProgress",
    "CommandAlreadyOpen",
    "CommandNotCancellable",
    "CommandsUnavailable",
    "IllegalCommandReport",
    "RestartRateLimited",
]
