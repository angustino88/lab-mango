"""Scoped & hierarchical audit sessions and point-in-time item reconciliation snapshots."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel


class AuditSessionStatus(models.TextChoices):
    IN_PROGRESS = "in_progress", "In progress"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


class AuditScopeKind(models.TextChoices):
    CONTAINER = "container", "Space / setup"
    FILTER = "filter", "Category / group"
    CUSTOM = "custom", "Selected resources"
    ALL = "all", "All inventory"


class AuditContainerKind(models.TextChoices):
    BUILDING = "building", "Building"
    ROOM = "room", "Room"
    STATION = "station", "Station"
    BENCH = "bench", "Bench"


class AuditResourceType(models.TextChoices):
    EQUIPMENT = "equipment", "Equipment"
    BENCH = "bench", "Bench"
    STATION = "station", "Station"
    ROOM = "room", "Room"
    LICENSE = "license", "License"


class AuditSessionItemMembership(models.TextChoices):
    EXPECTED = "expected", "Expected"
    UNEXPECTED = "unexpected", "Unexpected"


class AuditSessionItemStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PASS = "pass", "Pass"
    FAIL = "fail", "Fail"
    MISSING = "missing", "Missing"
    NOT_ASSESSED = "not_assessed", "Not assessed"


AUDIT_SESSION_STATUS_TRANSITIONS: dict[AuditSessionStatus, frozenset[AuditSessionStatus]] = {
    AuditSessionStatus.IN_PROGRESS: frozenset({AuditSessionStatus.COMPLETED, AuditSessionStatus.CANCELLED}),
    AuditSessionStatus.COMPLETED: frozenset(),
    AuditSessionStatus.CANCELLED: frozenset(),
}


def ensure_audit_session_transition(*, current: str, target: str) -> None:
    """Validate audit session lifecycle transitions (write-safety section 4)."""
    if target not in AuditSessionStatus.values:
        raise ValidationError({"status": "Select in_progress, completed or cancelled."})
    if target != current and target not in AUDIT_SESSION_STATUS_TRANSITIONS[AuditSessionStatus(current)]:
        raise ValidationError({"status": f"Cannot change audit session status from {current} to {target}."})


class AuditSession(TimeStampedModel, UserStampedModel):
    """One scoped inventory audit run (multi-day, multi-auditor, offline-capable)."""

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    title = models.CharField(max_length=160)
    notes = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=AuditSessionStatus.choices,
        default=AuditSessionStatus.IN_PROGRESS,
        db_index=True,
    )
    scope_kind = models.CharField(
        max_length=16,
        choices=AuditScopeKind.choices,
        db_index=True,
    )

    # Optional physical/logical container root (at most one set).
    root_building = models.ForeignKey(
        "labs.Building",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    root_room = models.ForeignKey(
        "labs.Room",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    root_station = models.ForeignKey(
        "labs.Station",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    root_bench = models.ForeignKey(
        "labs.Bench",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    include_descendants = models.BooleanField(
        default=True,
        help_text="Expand container roots (or selected container resources) to include nested children.",
    )
    include_licenses = models.BooleanField(
        default=True,
        help_text="Include licenses actively assigned to equipment in the audited subtree.",
    )

    # Composable organizational and taxonomy filters.
    resource_types = ArrayField(
        models.CharField(max_length=16, choices=AuditResourceType.choices),
        default=list,
        blank=True,
    )
    department = models.ForeignKey(
        "labs.Department",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    group = models.ForeignKey(
        "labs.Group",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="owned_audit_sessions",
    )
    equipment_category = models.ForeignKey(
        "labs.EquipmentCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    equipment_kind = models.ForeignKey(
        "labs.EquipmentKind",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    bench_group = models.ForeignKey(
        "labs.BenchGroup",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    license_category = models.ForeignKey(
        "labs.LicenseCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_sessions",
    )
    include_inactive = models.BooleanField(
        default=False,
        help_text="Include retired, lost, planned, or transferred-out resources in expected scope.",
    )

    source_session = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="followup_sessions",
    )

    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="started_audit_sessions",
    )
    started_at = models.DateTimeField(default=timezone.now)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="completed_audit_sessions",
    )
    completed_at = models.DateTimeField(null=True, blank=True)

    idempotency_key = models.CharField(max_length=128, null=True, blank=True, editable=False)
    request_hash = models.CharField(max_length=64, blank=True, default="", editable=False)

    @property
    def root_kind(self) -> str | None:
        if self.root_building_id is not None:
            return AuditContainerKind.BUILDING.value
        if self.root_room_id is not None:
            return AuditContainerKind.ROOM.value
        if self.root_station_id is not None:
            return AuditContainerKind.STATION.value
        if self.root_bench_id is not None:
            return AuditContainerKind.BENCH.value
        return None

    def clean(self) -> None:
        super().clean()
        roots = [
            self.root_building_id is not None,
            self.root_room_id is not None,
            self.root_station_id is not None,
            self.root_bench_id is not None,
        ]
        if sum(roots) > 1:
            raise ValidationError({"scope_kind": "Select at most one container root."})
        if self.scope_kind == AuditScopeKind.CONTAINER and sum(roots) != 1:
            raise ValidationError(
                {"scope_kind": "Container audit sessions require one building, room, station, or bench."}
            )
        if self.group is not None and self.department_id and self.group.department_id != self.department_id:
            raise ValidationError({"group": "The selected group does not belong to the selected department."})
        if (
            self.equipment_kind is not None
            and self.equipment_category_id
            and self.equipment_kind.category_id != self.equipment_category_id
        ):
            raise ValidationError(
                {"equipment_kind": "The selected equipment kind does not belong to the selected category."}
            )
        if self.status == AuditSessionStatus.IN_PROGRESS and self.completed_at is not None:
            raise ValidationError({"completed_at": "An in-progress session cannot have a completion timestamp."})
        if self.status != AuditSessionStatus.IN_PROGRESS and self.completed_at is None:
            raise ValidationError(
                {"completed_at": "A completed or cancelled session requires a completion timestamp."}
            )

    def __str__(self) -> str:
        return f"{self.title} ({self.get_status_display()})"

    class Meta:
        app_label = "labs"
        ordering = ("-started_at", "-id")
        indexes = [
            models.Index(fields=("status", "-started_at"), name="audit_session_status_idx"),
            models.Index(fields=("started_by", "-started_at"), name="audit_session_started_by_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=AuditSessionStatus.values),
                name="audit_session_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(scope_kind__in=AuditScopeKind.values),
                name="audit_session_scope_kind_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        root_building__isnull=True,
                        root_room__isnull=True,
                        root_station__isnull=True,
                        root_bench__isnull=True,
                    )
                    | Q(
                        root_building__isnull=False,
                        root_room__isnull=True,
                        root_station__isnull=True,
                        root_bench__isnull=True,
                    )
                    | Q(
                        root_building__isnull=True,
                        root_room__isnull=False,
                        root_station__isnull=True,
                        root_bench__isnull=True,
                    )
                    | Q(
                        root_building__isnull=True,
                        root_room__isnull=True,
                        root_station__isnull=False,
                        root_bench__isnull=True,
                    )
                    | Q(
                        root_building__isnull=True,
                        root_room__isnull=True,
                        root_station__isnull=True,
                        root_bench__isnull=False,
                    )
                ),
                name="audit_session_at_most_one_root",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(scope_kind=AuditScopeKind.CONTAINER)
                    | Q(root_building__isnull=False)
                    | Q(root_room__isnull=False)
                    | Q(root_station__isnull=False)
                    | Q(root_bench__isnull=False)
                ),
                name="audit_session_container_requires_root",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status=AuditSessionStatus.IN_PROGRESS, completed_at__isnull=True)
                    | (~Q(status=AuditSessionStatus.IN_PROGRESS) & Q(completed_at__isnull=False))
                ),
                name="audit_session_completed_at_consistency",
            ),
            models.UniqueConstraint(
                fields=("started_by", "idempotency_key"),
                condition=Q(idempotency_key__isnull=False),
                name="audit_session_idempotency_uniq",
            ),
        ]


class AuditSessionItem(TimeStampedModel):
    """Point-in-time expected resource snapshot or unexpected finding inside an AuditSession."""

    session = models.ForeignKey(
        AuditSession,
        on_delete=models.CASCADE,
        related_name="items",
    )
    resource_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        related_name="audit_session_items",
    )
    resource_object_id = models.PositiveBigIntegerField()
    resource = GenericForeignKey(
        "resource_content_type",
        "resource_object_id",
        for_concrete_model=False,
    )
    resource_uid = models.UUIDField(db_index=True)
    resource_type = models.CharField(max_length=16, choices=AuditResourceType.choices)

    membership = models.CharField(
        max_length=16,
        choices=AuditSessionItemMembership.choices,
        default=AuditSessionItemMembership.EXPECTED,
    )
    status = models.CharField(
        max_length=16,
        choices=AuditSessionItemStatus.choices,
        default=AuditSessionItemStatus.PENDING,
    )

    # Immutable snapshot captured at session start (or at scan time for unexpected items).
    expected_parent_uid = models.UUIDField(null=True, blank=True)
    expected_sku = models.CharField(max_length=64, blank=True, default="")
    expected_name = models.CharField(max_length=255, blank=True, default="")
    expected_serial_number = models.CharField(max_length=128, blank=True, default="")
    expected_location_path = models.CharField(max_length=255, blank=True, default="")
    expected_category = models.CharField(max_length=120, blank=True, default="")
    expected_department = models.CharField(max_length=120, blank=True, default="")
    expected_group = models.CharField(max_length=120, blank=True, default="")

    latest_audit = models.ForeignKey(
        "labs.ResourceAudit",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="session_items",
    )
    scanned_at = models.DateTimeField(null=True, blank=True)
    scanned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="scanned_audit_session_items",
    )
    remarks = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("id",)
        indexes = [
            models.Index(
                fields=("session", "membership", "status"),
                name="audit_session_item_summary_idx",
            ),
            models.Index(
                fields=("session", "expected_parent_uid", "resource_type", "expected_sku"),
                name="audit_session_item_tree_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("session", "resource_uid"),
                name="audit_session_item_resource_uniq",
            ),
            models.CheckConstraint(
                condition=Q(membership__in=AuditSessionItemMembership.values),
                name="audit_session_item_membership_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=AuditSessionItemStatus.values),
                name="audit_session_item_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(resource_type__in=AuditResourceType.values),
                name="audit_session_item_resource_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(membership=AuditSessionItemMembership.UNEXPECTED)
                    | ~Q(status__in=(AuditSessionItemStatus.PENDING, AuditSessionItemStatus.MISSING))
                ),
                name="audit_session_item_unexpected_not_pending",
            ),
        ]

    def __str__(self) -> str:
        return f"Session {self.session_id} · {self.expected_sku or self.resource_uid} ({self.status})"
