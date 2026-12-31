"""Software an operator asked for on one or more computers: a batch and its jobs, one per computer and package.

A job only waits its turn. When it is the computer's turn it becomes an agent command (``agent_command.py``), and from
then on that command's status says how it goes. Owned by ``core/agents/features/software_jobs``.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from .agent_command import AgentCommand, AgentCommandAction
from .agent_identity import AgentIdentity
from .software_rule import SoftwareRule


class SoftwareJobAction(models.TextChoices):
    INSTALL_SOFTWARE = AgentCommandAction.INSTALL_SOFTWARE.value, AgentCommandAction.INSTALL_SOFTWARE.label
    REMOVE_SOFTWARE = AgentCommandAction.REMOVE_SOFTWARE.value, AgentCommandAction.REMOVE_SOFTWARE.label


class SoftwareJobStatus(models.TextChoices):
    WAITING = "waiting", "Waiting"
    STARTED = "started", "Started"
    NOT_STARTED = "not_started", "Not started"
    CANCELLED = "cancelled", "Cancelled"


class SoftwareBatch(models.Model):
    """One request of one operator, or of a rule. Its jobs carry everything else."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    override_active_session = models.BooleanField(default=False)
    reason = models.CharField(max_length=500, blank=True, default="")
    rule = models.ForeignKey(
        SoftwareRule,
        related_name="batches",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="The rule that asked for it, in the name of the rule's author.",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="software_batches", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "agents_softwarebatch"
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(override_active_session=False) | ~Q(reason=""), name="software_batch_override_needs_reason"
            )
        ]

    def __str__(self) -> str:
        return f"software batch {self.pk}"


class SoftwareJob(models.Model):
    """One package to install on or remove from one computer. Jobs of a computer run one after the other."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(SoftwareBatch, related_name="jobs", on_delete=models.PROTECT)
    agent = models.ForeignKey(AgentIdentity, related_name="software_jobs", on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField(help_text="Order within the batch.")
    action = models.CharField(max_length=16, choices=SoftwareJobAction.choices)
    package_name = models.CharField(max_length=100)
    version = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=16, choices=SoftwareJobStatus.choices, default=SoftwareJobStatus.WAITING)
    command = models.OneToOneField(
        AgentCommand, related_name="software_job", on_delete=models.PROTECT, null=True, blank=True
    )
    result_code = models.CharField(max_length=64, blank=True, default="", help_text="Why it was not started.")
    result_detail = models.CharField(max_length=1024, blank=True, default="")
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="cancelled_software_jobs",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    override_booking_id = models.PositiveBigIntegerField(
        null=True, blank=True, help_text="The booking in progress on this computer that the batch may override."
    )
    created_at = models.DateTimeField(help_text="When the batch was requested.")
    # Keyed hash written with the job; without it the job never becomes a command (as ``AgentCommand.request_mac``).
    request_mac = models.CharField(max_length=64, editable=False)
    completed_at = models.DateTimeField(null=True, blank=True, help_text="Only of a job that never started.")

    class Meta:
        db_table = "agents_softwarejob"
        ordering = ("-created_at", "batch_id", "agent_id", "position")
        constraints = [
            models.UniqueConstraint("batch", "agent", Lower("package_name"), name="software_job_package_once"),
            models.CheckConstraint(
                condition=Q(action=SoftwareJobAction.INSTALL_SOFTWARE) & ~Q(version="")
                | Q(action=SoftwareJobAction.REMOVE_SOFTWARE, version=""),
                name="software_job_action_version",
            ),
            models.CheckConstraint(
                condition=Q(status=SoftwareJobStatus.STARTED, command__isnull=False)
                | ~Q(status=SoftwareJobStatus.STARTED) & Q(command__isnull=True),
                name="software_job_started_iff_command",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=(SoftwareJobStatus.NOT_STARTED, SoftwareJobStatus.CANCELLED), completed_at__isnull=False
                )
                | Q(status__in=(SoftwareJobStatus.WAITING, SoftwareJobStatus.STARTED), completed_at__isnull=True),
                name="software_job_completed_iff_ended",  # also refuses any other status
            ),
        ]
        indexes = [
            models.Index(fields=("-created_at", "batch", "agent", "position"), name="software_job_list_idx"),
            # Only jobs still waiting: the next job of a computer, and the computers that have one.
            models.Index(
                fields=("agent", "created_at", "position"),
                condition=Q(status=SoftwareJobStatus.WAITING),
                name="software_job_waiting_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.package_name} on agent {self.agent_id} [{self.status}]"


__all__ = ["SoftwareBatch", "SoftwareJob", "SoftwareJobAction", "SoftwareJobStatus"]
