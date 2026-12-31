"""Rules that keep software on lab computers at a version without anyone asking for each update.

A rule never changes: editing it ends it and makes the next one, so a job always leads to the rule that asked for it.
Owned by ``core/agents/features/software_rules``.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower


class SoftwareRuleScope(models.TextChoices):
    INSTALLED = "installed", "Every computer that has it"
    SELECTED = "selected", "Chosen computers"


class SoftwareRule(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    package_name = models.CharField(max_length=100)
    version = models.CharField(
        max_length=64, blank=True, default="", help_text="The version to stay on; empty: always the newest release."
    )
    scope = models.CharField(max_length=16, choices=SoftwareRuleScope.choices)
    is_paused = models.BooleanField(default=False)
    resumed_at = models.DateTimeField(
        null=True, blank=True, help_text="After a pause: what did not work before this is tried again."
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="software_rules", on_delete=models.PROTECT)
    created_at = models.DateTimeField()
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="updated_software_rules",
        on_delete=models.PROTECT,
        help_text="Who made, paused, resumed or ended it last.",
    )
    updated_at = models.DateTimeField()
    # Keyed hash of the rule and its state; without it the rule does nothing (as ``AgentCommand.request_mac``).
    request_mac = models.CharField(max_length=64, editable=False)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="ended_software_rules", on_delete=models.PROTECT, null=True, blank=True
    )

    class Meta:
        db_table = "agents_softwarerule"
        ordering = ("package_name", "created_at", "pk")
        constraints = [
            models.UniqueConstraint(
                Lower("package_name"),
                condition=Q(scope=SoftwareRuleScope.INSTALLED, ended_at__isnull=True),
                name="software_rule_one_for_all_per_package",
            ),
            models.CheckConstraint(condition=Q(scope__in=SoftwareRuleScope.values), name="software_rule_scope_valid"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True, ended_by__isnull=True)
                | Q(ended_at__isnull=False, ended_by__isnull=False),
                name="software_rule_ended_with_author",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.package_name} {self.version or 'newest'} on {self.scope} computers"


class SoftwareRuleComputer(models.Model):
    """A computer named by a rule: one of the chosen ones, one that gets new versions first, or both.

    The equipment and not its agent, so the computer keeps its rule when its agent is enrolled anew.
    """

    rule = models.ForeignKey(SoftwareRule, related_name="computers", on_delete=models.CASCADE)
    equipment = models.ForeignKey("labs.Equipment", related_name="software_rules", on_delete=models.PROTECT)
    is_test = models.BooleanField(default=False, help_text="Gets a new version before the other computers.")
    # Copies of the rule's own values, for the constraint: two rules must not pull one computer in two directions.
    package_key = models.CharField(max_length=100, help_text="The rule's package name in lowercase.")
    is_active = models.BooleanField(default=True, help_text="False once the rule has ended.")

    class Meta:
        db_table = "agents_softwarerulecomputer"
        ordering = ("rule_id", "equipment_id")
        constraints = [
            models.UniqueConstraint(fields=("rule", "equipment"), name="software_rule_computer_once"),
            models.UniqueConstraint(
                fields=("equipment", "package_key"),
                condition=Q(is_active=True),
                name="software_rule_one_per_computer_and_package",
            ),
        ]

    def __str__(self) -> str:
        return f"equipment {self.equipment_id} in rule {self.rule_id}"


__all__ = ["SoftwareRule", "SoftwareRuleComputer", "SoftwareRuleScope"]
