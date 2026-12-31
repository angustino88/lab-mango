"""A typed command an operator queues for one agent (design: docs/proposals/agent-remote-restart.md).

The agent runs only actions built into it; the server sends an action name and checked parameters, never a
command line.

Command status is its own state machine. It is never booking, activity or lifecycle status (AGENTS.md rule 2).
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q, TextField
from django.db.models.functions import Cast, Length
from django.db.models.lookups import LessThanOrEqual

from .agent_identity import AgentIdentity


class AgentCommandAction(models.TextChoices):
    RESTART = "restart", "Restart"
    SHUTDOWN = "shutdown", "Shut down"
    LOGOFF = "logoff", "Log off user"
    LOCK = "lock", "Lock screen"
    RESTART_AGENT = "restart_agent", "Restart agent"
    COLLECT_LOGS = "collect_logs", "Get agent log"
    LIST_PROCESSES = "list_processes", "List processes"
    RUN_COMMAND = "run_command", "Run command"
    INSTALL_SOFTWARE = "install_software", "Install software"
    REMOVE_SOFTWARE = "remove_software", "Remove software"


class AgentCommandStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    DISPATCHED = "dispatched", "Dispatched"
    ACKED = "acked", "Acknowledged"
    REBOOT_PENDING = "reboot_pending", "Reboot pending"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    TIMED_OUT = "timed_out", "Timed out"
    EXPIRED = "expired", "Expired"
    CANCELLED = "cancelled", "Cancelled"
    REJECTED_BY_AGENT = "rejected_by_agent", "Rejected by agent"


OPEN_COMMAND_STATUSES = (
    AgentCommandStatus.QUEUED,
    AgentCommandStatus.DISPATCHED,
    AgentCommandStatus.ACKED,
    AgentCommandStatus.REBOOT_PENDING,
)
# Upper bound of a stored result (characters of its JSON text): a log tail or a process list.
MAX_RESULT_CHARS = 262_144
TERMINAL_COMMAND_STATUSES = tuple(status for status in AgentCommandStatus if status not in OPEN_COMMAND_STATUSES)
_ACKED_OR_LATER = (
    AgentCommandStatus.ACKED,
    AgentCommandStatus.REBOOT_PENDING,
    AgentCommandStatus.SUCCEEDED,
    AgentCommandStatus.FAILED,
    AgentCommandStatus.TIMED_OUT,
)


class AgentCommand(models.Model):
    """One command for one agent. ``envelope`` is the signed payload the agent verifies; it never changes once set."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    agent = models.ForeignKey(AgentIdentity, related_name="commands", on_delete=models.PROTECT)
    action = models.CharField(max_length=16, choices=AgentCommandAction.choices)
    params = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=AgentCommandStatus.choices, default=AgentCommandStatus.QUEUED)
    override_active_session = models.BooleanField(default=False)
    override_booking_id = models.PositiveBigIntegerField(
        null=True, blank=True, help_text="The booking that was in progress when the override was accepted."
    )
    reason = models.CharField(max_length=500, blank=True, default="")
    # Keyed hash (signing.request_mac) written when the API accepts the command; the signer refuses a row without it.
    request_mac = models.CharField(max_length=64, blank=True, default="", editable=False)
    envelope = models.JSONField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="agent_commands", on_delete=models.PROTECT)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="cancelled_agent_commands",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField()
    dispatched_at = models.DateTimeField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    acked_at = models.DateTimeField(null=True, blank=True)
    reboot_pending_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    pre_boot_at = models.DateTimeField(null=True, blank=True)
    post_boot_at = models.DateTimeField(null=True, blank=True)
    result_code = models.CharField(max_length=64, blank=True, default="")
    result_detail = models.CharField(max_length=1024, blank=True, default="")
    result = models.JSONField(null=True, blank=True)  # what a read action returned (log tail, process list)

    class Meta:
        db_table = "agents_agentcommand"
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("agent",),
                condition=Q(status__in=OPEN_COMMAND_STATUSES),
                name="agent_command_one_open_per_agent",
            ),
            models.CheckConstraint(
                condition=Q(status__in=AgentCommandStatus.values), name="agent_command_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(action__in=AgentCommandAction.values), name="agent_command_action_valid"
            ),
            models.CheckConstraint(
                condition=Q(override_active_session=False) | ~Q(reason=""),
                name="agent_command_override_needs_reason",
            ),
            models.CheckConstraint(
                # Nobody can power the computer on again remotely, and a command line can do anything as SYSTEM:
                # both always say why.
                condition=~Q(action__in=[AgentCommandAction.SHUTDOWN, AgentCommandAction.RUN_COMMAND]) | ~Q(reason=""),
                name="agent_command_needs_reason",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at")), name="agent_command_expiry_after_create"
            ),
            models.CheckConstraint(
                condition=Q(completed_at__isnull=True, status__in=OPEN_COMMAND_STATUSES)
                | Q(completed_at__isnull=False, status__in=TERMINAL_COMMAND_STATUSES),
                name="agent_command_completed_iff_terminal",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_by__isnull=True) | Q(status=AgentCommandStatus.CANCELLED),
                name="agent_command_cancelled_by_only_cancelled",
            ),
            models.CheckConstraint(
                condition=Q(status=AgentCommandStatus.QUEUED)
                | Q(dispatched_at__isnull=False)
                | Q(status__in=(AgentCommandStatus.EXPIRED, AgentCommandStatus.CANCELLED)),
                name="agent_command_dispatched_at_set",
            ),
            models.CheckConstraint(
                # A report that skips "acked" (the agent restarted before it got through) sets acked_at too.
                condition=~Q(status__in=_ACKED_OR_LATER) | Q(acked_at__isnull=False),
                name="agent_command_acked_at_set",
            ),
            models.CheckConstraint(
                condition=~Q(status=AgentCommandStatus.DISPATCHED) | Q(envelope__isnull=False),
                name="agent_command_dispatched_is_signed",
            ),
            models.CheckConstraint(
                # A command line that timed out still returns the output it had: ``failed`` may carry it too.
                condition=Q(result__isnull=True)
                | Q(status__in=[AgentCommandStatus.SUCCEEDED, AgentCommandStatus.FAILED]),
                name="agent_command_result_only_finished",
            ),
            models.CheckConstraint(
                condition=Q(result__isnull=True)
                | Q(LessThanOrEqual(Length(Cast("result", output_field=TextField())), MAX_RESULT_CHARS)),
                name="agent_command_result_bounded",
            ),
        ]
        indexes = [
            models.Index(fields=("agent", "-created_at"), name="agent_command_agent_idx"),
            models.Index(fields=("status", "expires_at"), name="agent_command_status_exp_idx"),
            models.Index(fields=("created_by", "created_at"), name="agent_command_actor_idx"),
            models.Index(fields=("action", "-created_at"), name="agent_command_action_idx"),
            # Only rows still holding a result: the daily retention purge reads this, nothing else.
            models.Index(
                fields=("completed_at",), condition=Q(result__isnull=False), name="agent_command_result_age_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.agent_id} [{self.status}]"

    @property
    def requested_params(self) -> dict:
        """The parameters without ``files``, which the server adds to an installation for the agent."""
        return {key: value for key, value in self.params.items() if key != "files"}


__all__ = [
    "MAX_RESULT_CHARS",
    "OPEN_COMMAND_STATUSES",
    "TERMINAL_COMMAND_STATUSES",
    "AgentCommand",
    "AgentCommandAction",
    "AgentCommandStatus",
]
