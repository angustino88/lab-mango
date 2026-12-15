from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel
from core.labs.models.resource.base.generic_links import resource_content_types


class ResourceAuditQuerySet(models.QuerySet["ResourceAudit"]):
    def for_resource(self, resource: models.Model) -> "ResourceAuditQuerySet":
        if resource.pk is None:
            return self.none()
        return self.filter(
            resource_content_type__in=resource_content_types(resource),
            resource_object_id=resource.pk,
        )


class ResourceAuditResult(models.TextChoices):
    PASS = "PASS", "Pass"
    FAIL = "FAIL", "Fail"
    MISSING = "MISSING", "Missing"
    NOT_ASSESSED = "NOT_ASSESSED", "Not assessed"


class ResourceAudit(TimeStampedModel, UserStampedModel):
    """Historical audit record for a lab resource."""

    Result = ResourceAuditResult

    resource_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        related_name="resource_audits",
    )
    resource_object_id = models.PositiveBigIntegerField()
    resource_uid = models.UUIDField(db_index=True)
    resource = GenericForeignKey(
        "resource_content_type",
        "resource_object_id",
        for_concrete_model=False,
    )
    session = models.ForeignKey(
        "labs.AuditSession",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audits",
    )
    audited_at = models.DateTimeField()
    auditor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="resource_audits",
        on_delete=models.PROTECT,
    )
    result = models.CharField(
        max_length=16,
        choices=ResourceAuditResult.choices,
    )
    remarks = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )
    # Set only when the client sent an Idempotency-Key (RW-6); unique per auditor.
    idempotency_key = models.CharField(max_length=128, null=True, blank=True, editable=False)
    request_hash = models.CharField(max_length=64, blank=True, default="", editable=False)

    objects = ResourceAuditQuerySet.as_manager()

    class Meta:
        app_label = "labs"
        ordering = ("-audited_at", "-id")
        indexes = [
            models.Index(
                fields=(
                    "resource_content_type",
                    "resource_object_id",
                    "-audited_at",
                ),
                name="resource_audit_latest_idx",
            ),
            models.Index(
                fields=("resource_uid", "-audited_at", "-id"),
                name="resource_audit_uid_latest_idx",
            ),
            models.Index(
                fields=("session", "-audited_at"),
                name="resource_audit_session_idx",
            ),
            models.Index(
                fields=("result", "-audited_at"),
                name="resource_audit_result_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(result__in=ResourceAuditResult.values),
                name="resource_audit_result_valid",
            ),
            models.UniqueConstraint(
                fields=("auditor", "idempotency_key"),
                condition=Q(idempotency_key__isnull=False),
                name="resource_audit_idempotency_uniq",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.resource is None:
            raise ValidationError({"resource_object_id": "Resource must exist."})

    def __str__(self) -> str:
        return f"{self.resource} - {self.get_result_display()} - {self.audited_at:%Y-%m-%d}"
