"""Supported entry points of agent commands for the rest of ``core.agents``."""

from .application import (
    REPORTABLE_STATUSES,
    cancel_command,
    dispatch_pending_commands,
    queue_command,
    report_command,
)
from .contracts import MAX_REASON, MAX_TTL_SECONDS, CommandReportInput, QueueCommandInput, SoftwareChanged
from .exceptions import (
    AgentCommandNotFound,
    BookingInProgress,
    CommandAlreadyOpen,
    CommandNotCancellable,
    CommandsUnavailable,
    IllegalCommandReport,
)
from .queries import command_verify_keys, last_software_changes, open_commands, pending_command_count
from .signals import command_finished
from .signing import commands_enabled

__all__ = [
    "MAX_REASON",
    "MAX_TTL_SECONDS",
    "REPORTABLE_STATUSES",
    "AgentCommandNotFound",
    "BookingInProgress",
    "CommandAlreadyOpen",
    "CommandNotCancellable",
    "CommandReportInput",
    "CommandsUnavailable",
    "IllegalCommandReport",
    "QueueCommandInput",
    "SoftwareChanged",
    "cancel_command",
    "command_finished",
    "command_verify_keys",
    "commands_enabled",
    "dispatch_pending_commands",
    "last_software_changes",
    "open_commands",
    "pending_command_count",
    "queue_command",
    "report_command",
]
