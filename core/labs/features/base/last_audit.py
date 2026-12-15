"""Latest audit of a resource, for list and detail projections of rooms, stations, benches, equipment and licenses.

Every auditable resource has a ``uid``; audits are stored in ``ResourceAudit`` by that UID. ``with_last_audit``
adds two correlated subqueries (served by ``resource_audit_uid_latest_idx``) that run only for the returned rows,
so a paginated list stays one query. ``LastAuditField`` projects them as ``last_audit``.
"""

from typing import Any

from django.db.models import CharField, DateTimeField, OuterRef, QuerySet, Subquery
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.summary_serializers import ChoiceSerializer, to_choice
from core.labs.models.auditing.resource_audit import ResourceAudit

LAST_AUDIT_AT = "last_audit_at"
LAST_AUDIT_RESULT = "last_audit_result"


def last_audit_subqueries() -> dict[str, Subquery]:
    """``last_audit_at`` and ``last_audit_result`` of the newest audit of ``OuterRef("uid")``."""
    newest = ResourceAudit.objects.filter(resource_uid=OuterRef("uid")).order_by("-audited_at", "-id")
    return {
        LAST_AUDIT_AT: Subquery(newest.values("audited_at")[:1], output_field=DateTimeField()),
        LAST_AUDIT_RESULT: Subquery(newest.values("result")[:1], output_field=CharField()),
    }


def with_last_audit(queryset: QuerySet) -> QuerySet:
    """``queryset`` annotated for ``LastAuditField``."""
    return queryset.annotate(**last_audit_subqueries())


class LastAuditSerializer(serializers.Serializer):
    """Most recent audit of a resource."""

    audited_at = serializers.DateTimeField(read_only=True)
    result = serializers.SerializerMethodField()

    class Meta:
        ref_name = "ResourceLastAudit"

    @extend_schema_field(ChoiceSerializer)
    def get_result(self, obj: dict[str, Any]) -> dict[str, str] | None:
        return to_choice(obj.get("result"), ResourceAudit.Result.choices)


@extend_schema_field(LastAuditSerializer(allow_null=True))
class LastAuditField(serializers.Field):
    """``last_audit`` from ``with_last_audit`` annotations; ``null`` when never audited or not annotated."""

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("source", "*")
        kwargs.setdefault("read_only", True)
        kwargs.setdefault("allow_null", True)
        kwargs.setdefault(
            "help_text", "Most recent audit (date and result); null when the resource has never been audited."
        )
        super().__init__(**kwargs)

    def to_representation(self, value: Any) -> dict[str, Any] | None:
        audited_at = getattr(value, LAST_AUDIT_AT, None)
        if audited_at is None:
            return None
        return LastAuditSerializer({"audited_at": audited_at, "result": getattr(value, LAST_AUDIT_RESULT, None)}).data
