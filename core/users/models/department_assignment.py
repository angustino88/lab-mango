"""Which departments a lab operator may change (department scope within a workspace).

Design: ``docs/proposals/department-scope-within-a-workspace.md`` (DS5). Lab Administrators write these
rows; ``core.users.access.department_scope`` is the only reader. ``User.department`` (free text) is never used
for access.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


class DepartmentAssignment(models.Model):
    """One user may change resources and records of one department."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="department_assignments",
        on_delete=models.CASCADE,
    )
    department = models.ForeignKey(
        "labs.Department",
        related_name="operator_assignments",
        on_delete=models.CASCADE,
    )
    assigned_at = models.DateTimeField(default=timezone.now, editable=False)
    assigned_by_id = models.BigIntegerField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "department assignment"
        verbose_name_plural = "department assignments"
        ordering = ("user_id", "department_id")
        constraints = [
            models.UniqueConstraint(fields=("user", "department"), name="users_department_assignment_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.user} → {self.department}"
