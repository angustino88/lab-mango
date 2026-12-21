"""Serializers for resource auditing and scoped audit session API endpoints."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api import AppModelSerializer
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.search import SearchQueryMixin
from core.common.api.summary_serializers import (
    ChoiceSerializer,
    RelationSerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
    to_choice,
)
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.common.api.wire_names import relation_name
from core.labs.features.resource_audit.public import (
    CATALOG_PAGE_SIZE_DEFAULT,
    CATALOG_PAGE_SIZE_MAX,
    MAX_CUSTOM_RESOURCE_UIDS,
)
from core.labs.models.auditing.audit_session import (
    AuditContainerKind,
    AuditResourceType,
    AuditScopeKind,
    AuditSession,
    AuditSessionItem,
    AuditSessionItemMembership,
    AuditSessionItemStatus,
    AuditSessionStatus,
)
from core.labs.models.auditing.resource_audit import ResourceAudit

AUDIT_RESULT_INPUT_CHOICES = ResourceAudit.Result.choices


class NamedRelationSerializer(serializers.Serializer):
    """REL-3 relation ``{id, name}`` for dict-backed projections."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "AuditNamedRelation"


class UidRelationSerializer(serializers.Serializer):
    """REL-3 relation ``{id, uid, name}`` for resources carrying a UUID."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "AuditUidRelation"


class AuditedResourceSerializer(serializers.Serializer):
    """REL-13 polymorphic relation ``{id, uid, name, type}`` to the audited resource."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    type = serializers.ChoiceField(choices=AuditResourceType.choices, read_only=True)

    class Meta:
        ref_name = "AuditedResource"


@embedded_resource
class ResourceAuditItemSerializer(AppModelSerializer):
    """Full detail of a recorded resource audit."""

    resource = serializers.SerializerMethodField()
    session = serializers.SerializerMethodField()
    auditor = UserReferenceSerializer(read_only=True)
    result = choice_field(ResourceAudit._meta.get_field("result").choices)
    created_at = serializers.DateTimeField(source="created", read_only=True)

    class Meta:
        model = ResourceAudit
        fields = (
            "id",
            "resource",
            "session",
            "auditor",
            "result",
            "remarks",
            "audited_at",
            "created_at",
        )
        ref_name = "ResourceAuditItem"

    @extend_schema_field(AuditedResourceSerializer)
    def get_resource(self, obj: ResourceAudit) -> dict[str, Any]:
        resource_type = obj.resource_content_type.model if obj.resource_content_type else ""
        target = obj.resource
        name = relation_name(target) if target is not None else f"Deleted {resource_type}"  # REL-12
        return {
            "id": int(obj.resource_object_id),
            "uid": obj.resource_uid,
            "name": name,
            "type": resource_type,
        }

    @extend_schema_field(NamedRelationSerializer(allow_null=True))
    def get_session(self, obj: ResourceAudit) -> dict[str, Any] | None:
        if obj.session_id is None:
            return None
        title = obj.session.title if obj.session is not None else f"Session #{obj.session_id}"
        return {"id": obj.session_id, "name": title}


class RecordResourceAuditRequestSerializer(serializers.Serializer):
    """Payload to record an ad-hoc audit on a specific resource by UID."""

    result = serializers.ChoiceField(choices=AUDIT_RESULT_INPUT_CHOICES, required=True)
    remarks = serializers.CharField(required=False, allow_blank=True, default="", max_length=255)
    audited_at = serializers.DateTimeField(required=False, allow_null=True)

    class Meta:
        ref_name = "RecordResourceAuditRequest"


class UpdateResourceAuditRequestSerializer(serializers.Serializer):
    """Payload to update an existing audit record."""

    result = serializers.ChoiceField(choices=AUDIT_RESULT_INPUT_CHOICES, required=False)
    remarks = serializers.CharField(required=False, allow_blank=True, max_length=255)
    audited_at = serializers.DateTimeField(required=False, allow_null=True)

    class Meta:
        ref_name = "UpdateResourceAuditRequest"


class ResourceAuditListQuerySerializer(TemporalRangeQueryMixin, SearchQueryMixin, PageNumberQuerySerializer):
    """Query filters for the global audit log; free text uses ``q``."""

    search_target = "search"
    temporal_range_fields = ("audited_at_gte", "audited_at_lt")

    resource_type = serializers.ChoiceField(choices=AuditResourceType.choices, required=False)
    result = serializers.ChoiceField(choices=AUDIT_RESULT_INPUT_CHOICES, required=False)
    auditor_id = serializers.IntegerField(required=False, min_value=1)
    session_id = serializers.IntegerField(required=False, min_value=1)
    audited_at_gte = TemporalBoundField(
        required=False,
        help_text=(
            "Inclusive lower bound: only audits with audited_at at or after this instant. YYYY-MM-DD (midnight in "
            "the server time zone) or an offset-aware RFC 3339 datetime."
        ),
    )
    audited_at_lt = TemporalBoundField(
        required=False,
        help_text=(
            "Exclusive upper bound: only audits with audited_at before this instant. YYYY-MM-DD (midnight in the "
            "server time zone) or an offset-aware RFC 3339 datetime. For 2-8 Dec, send audited_at_gte=2026-12-02 "
            "and audited_at_lt=2026-12-09."
        ),
    )

    class Meta:
        ref_name = "ResourceAuditListQuery"


# --- Audit Catalog v2 --------------------------------------------------------------------------------------


class AuditCatalogQuerySerializer(serializers.Serializer):
    """Query for the audit catalog: start a sync with ``changed_at_gte``/``page_size``, continue with ``cursor``."""

    changed_at_gte = TemporalBoundField(
        required=False,
        help_text=(
            "Inclusive lower bound: return only rows created, changed, audited, or deleted at or after this time "
            "(change time >= value). Send the previous sync's meta server_time. YYYY-MM-DD (midnight in the server "
            "time zone) or an offset-aware RFC 3339 datetime."
        ),
    )
    cursor = serializers.CharField(
        required=False,
        max_length=2048,
        help_text="Opaque next_cursor from the previous page. Send it alone; it carries the filter and page size.",
    )
    page_size = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=CATALOG_PAGE_SIZE_MAX,
        default=CATALOG_PAGE_SIZE_DEFAULT,
    )

    class Meta:
        ref_name = "AuditCatalogQuery"

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if "cursor" in self.initial_data and ({"changed_at_gte", "page_size"} & set(self.initial_data)):
            raise serializers.ValidationError(
                {"cursor": ["Send cursor alone; changed_at_gte and page_size come from the cursor."]}
            )
        return attrs


class AuditCatalogHierarchySerializer(serializers.Serializer):
    """Structured placement ancestry for offline hierarchy filtering and container expansion."""

    building = NamedRelationSerializer(allow_null=True, read_only=True)
    room = UidRelationSerializer(allow_null=True, read_only=True)
    station = UidRelationSerializer(allow_null=True, read_only=True)
    bench = UidRelationSerializer(allow_null=True, read_only=True)
    parent_uid = serializers.UUIDField(allow_null=True, read_only=True)
    location_path = serializers.CharField(allow_blank=True, read_only=True)

    class Meta:
        ref_name = "AuditCatalogHierarchy"


class AuditCatalogLastAuditSerializer(serializers.Serializer):
    """Most recent recorded audit for a catalog resource."""

    audited_at = serializers.DateTimeField(read_only=True)
    result = serializers.SerializerMethodField()

    class Meta:
        ref_name = "AuditCatalogLastAudit"

    @extend_schema_field(ChoiceSerializer)
    def get_result(self, obj: dict[str, Any]) -> dict[str, str] | None:
        return to_choice(obj.get("result"), ResourceAudit.Result.choices)


class AuditCatalogItemSerializer(serializers.Serializer):
    """One auditable resource in the offline catalog v2. Never carries secret license keys."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    resource_type = serializers.SerializerMethodField()
    sku = serializers.CharField(allow_blank=True, read_only=True)
    name = serializers.CharField(allow_blank=True, read_only=True)
    serial_number = serializers.CharField(allow_blank=True, read_only=True)
    log_label = serializers.CharField(
        allow_blank=True, read_only=True, help_text="Equipment LOG label printed on the asset; empty for other types."
    )
    status = serializers.CharField(allow_blank=True, read_only=True)
    condition = serializers.CharField(allow_blank=True, read_only=True)
    category = NamedRelationSerializer(allow_null=True, read_only=True)
    kind = NamedRelationSerializer(allow_null=True, read_only=True)
    department = NamedRelationSerializer(allow_null=True, read_only=True)
    group = NamedRelationSerializer(allow_null=True, read_only=True)
    owner = serializers.SerializerMethodField()
    hierarchy = AuditCatalogHierarchySerializer(read_only=True)
    location = serializers.CharField(allow_blank=True, read_only=True)
    expires_at = serializers.DateTimeField(source="expiry_date", allow_null=True, read_only=True)
    last_audit = AuditCatalogLastAuditSerializer(allow_null=True, read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)
    is_deleted = serializers.BooleanField(source="deleted", read_only=True)

    class Meta:
        ref_name = "AuditCatalogItem"

    @extend_schema_field(ChoiceSerializer)
    def get_resource_type(self, row: dict[str, Any]) -> dict[str, str] | None:
        return to_choice(row["resource_type"], AuditResourceType.choices)

    @extend_schema_field(UserReferenceSerializer(allow_null=True))
    def get_owner(self, row: dict[str, Any]) -> dict[str, Any] | None:
        return row.get("owner")


class AuditCatalogPaginationSerializer(serializers.Serializer):
    count = serializers.IntegerField(allow_null=True)
    page_size = serializers.IntegerField(min_value=1)
    next_cursor = serializers.CharField(allow_null=True)
    previous_cursor = serializers.CharField(allow_null=True)

    class Meta:
        ref_name = "AuditCatalogPagination"


class AuditCatalogMetaSerializer(serializers.Serializer):
    pagination = AuditCatalogPaginationSerializer()
    sync_started_at = serializers.DateTimeField(source="server_time")

    class Meta:
        ref_name = "AuditCatalogMeta"


class AuditCatalogResponseSerializer(serializers.Serializer):
    class Meta:
        ref_name = "AuditCatalogResponse"

    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        fields["data"] = AuditCatalogItemSerializer(many=True)
        fields["meta"] = AuditCatalogMetaSerializer()
        return fields


# --- Scoped & Hierarchical Audit Sessions ------------------------------------------------------------------


class AuditSessionTypeBreakdownSerializer(serializers.Serializer):
    """Per-resource-type reconciliation counts inside an AuditSession."""

    resource_type = serializers.SerializerMethodField()
    expected_count = serializers.IntegerField(min_value=0, read_only=True)
    pending_count = serializers.IntegerField(min_value=0, read_only=True)
    pass_count = serializers.IntegerField(min_value=0, read_only=True)
    fail_count = serializers.IntegerField(min_value=0, read_only=True)
    missing_count = serializers.IntegerField(min_value=0, read_only=True)
    not_assessed_count = serializers.IntegerField(min_value=0, read_only=True)
    unexpected_count = serializers.IntegerField(min_value=0, read_only=True)

    class Meta:
        ref_name = "AuditSessionTypeBreakdown"

    @extend_schema_field(ChoiceSerializer)
    def get_resource_type(self, row: dict[str, Any]) -> dict[str, str] | None:
        return to_choice(row["resource_type"], AuditResourceType.choices)


class AuditSessionSummarySerializer(serializers.Serializer):
    """Live reconciliation progress counters for an AuditSession."""

    expected_count = serializers.IntegerField(min_value=0, read_only=True)
    audited_count = serializers.IntegerField(min_value=0, read_only=True)
    pending_count = serializers.IntegerField(min_value=0, read_only=True)
    pass_count = serializers.IntegerField(min_value=0, read_only=True)
    fail_count = serializers.IntegerField(min_value=0, read_only=True)
    missing_count = serializers.IntegerField(min_value=0, read_only=True)
    not_assessed_count = serializers.IntegerField(min_value=0, read_only=True)
    unexpected_count = serializers.IntegerField(min_value=0, read_only=True)
    progress_pct = serializers.IntegerField(min_value=0, max_value=100, read_only=True)
    by_type = AuditSessionTypeBreakdownSerializer(many=True, read_only=True)

    class Meta:
        ref_name = "AuditSessionSummary"


class AuditSessionSerializer(AppModelSerializer):
    """Summary & scope representation of an AuditSession."""

    status = choice_field(AuditSessionStatus.choices)
    scope_kind = choice_field(AuditScopeKind.choices)
    root_kind = serializers.SerializerMethodField()
    root_building = RelationSerializer(allow_null=True, read_only=True)
    root_room = UidRelationSerializer(allow_null=True, read_only=True)
    root_station = UidRelationSerializer(allow_null=True, read_only=True)
    root_bench = UidRelationSerializer(allow_null=True, read_only=True)
    is_descendants_included = serializers.BooleanField(source="include_descendants", read_only=True)
    is_licenses_included = serializers.BooleanField(source="include_licenses", read_only=True)
    is_inactive_included = serializers.BooleanField(source="include_inactive", read_only=True)
    resource_types = serializers.SerializerMethodField()
    department = RelationSerializer(allow_null=True, read_only=True)
    group = RelationSerializer(allow_null=True, read_only=True)
    owner = UserReferenceSerializer(allow_null=True, read_only=True)
    equipment_category = RelationSerializer(allow_null=True, read_only=True)
    equipment_kind = RelationSerializer(allow_null=True, read_only=True)
    bench_group = RelationSerializer(allow_null=True, read_only=True)
    license_category = RelationSerializer(allow_null=True, read_only=True)
    source_session = serializers.SerializerMethodField()
    started_by = UserReferenceSerializer(read_only=True)
    completed_by = UserReferenceSerializer(allow_null=True, read_only=True)

    expected_count = serializers.SerializerMethodField()
    audited_count = serializers.SerializerMethodField()
    pending_count = serializers.SerializerMethodField()
    pass_count = serializers.SerializerMethodField()
    fail_count = serializers.SerializerMethodField()
    missing_count = serializers.SerializerMethodField()
    not_assessed_count = serializers.SerializerMethodField()
    unexpected_count = serializers.SerializerMethodField()
    progress_pct = serializers.SerializerMethodField()

    class Meta:
        model = AuditSession
        fields = (
            "id",
            "uid",
            "title",
            "notes",
            "status",
            "scope_kind",
            "root_kind",
            "root_building",
            "root_room",
            "root_station",
            "root_bench",
            "is_descendants_included",
            "is_licenses_included",
            "is_inactive_included",
            "resource_types",
            "department",
            "group",
            "owner",
            "equipment_category",
            "equipment_kind",
            "bench_group",
            "license_category",
            "source_session",
            "started_by",
            "started_at",
            "completed_by",
            "completed_at",
            "expected_count",
            "audited_count",
            "pending_count",
            "pass_count",
            "fail_count",
            "missing_count",
            "not_assessed_count",
            "unexpected_count",
            "progress_pct",
        )
        ref_name = "AuditSession"

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_root_kind(self, obj: AuditSession) -> dict[str, str] | None:
        return to_choice(obj.root_kind, AuditContainerKind.choices) if obj.root_kind else None

    @extend_schema_field(ChoiceSerializer(many=True))
    def get_resource_types(self, obj: AuditSession) -> list[dict[str, str]]:
        out = [to_choice(rt, AuditResourceType.choices) for rt in (obj.resource_types or [])]
        return [item for item in out if item is not None]

    @extend_schema_field(NamedRelationSerializer(allow_null=True))
    def get_source_session(self, obj: AuditSession) -> dict[str, Any] | None:
        if obj.source_session_id is None:
            return None
        title = obj.source_session.title if obj.source_session is not None else f"Session #{obj.source_session_id}"
        return {"id": obj.source_session_id, "name": title}

    def get_expected_count(self, obj: AuditSession) -> int:
        return int(getattr(obj, "expected_count", 0) or 0)

    def get_pending_count(self, obj: AuditSession) -> int:
        return int(getattr(obj, "pending_count", 0) or 0)

    def get_pass_count(self, obj: AuditSession) -> int:
        return int(getattr(obj, "pass_count", 0) or 0)

    def get_fail_count(self, obj: AuditSession) -> int:
        return int(getattr(obj, "fail_count", 0) or 0)

    def get_missing_count(self, obj: AuditSession) -> int:
        return int(getattr(obj, "missing_count", 0) or 0)

    def get_not_assessed_count(self, obj: AuditSession) -> int:
        return int(getattr(obj, "not_assessed_count", 0) or 0)

    def get_unexpected_count(self, obj: AuditSession) -> int:
        return int(getattr(obj, "unexpected_count", 0) or 0)

    def get_audited_count(self, obj: AuditSession) -> int:
        return (
            self.get_pass_count(obj)
            + self.get_fail_count(obj)
            + self.get_missing_count(obj)
            + self.get_not_assessed_count(obj)
        )

    def get_progress_pct(self, obj: AuditSession) -> int:
        expected = self.get_expected_count(obj)
        if expected <= 0:
            return 100
        return round((self.get_audited_count(obj) / expected) * 100)


@embedded_resource
class AuditSessionItemSerializer(AppModelSerializer):
    """Snapshot item (expected or unexpected) inside an AuditSession."""

    resource_type = choice_field(AuditResourceType.choices)
    membership = choice_field(AuditSessionItemMembership.choices)
    status = choice_field(AuditSessionItemStatus.choices)
    scanned_by = UserReferenceSerializer(allow_null=True, read_only=True)
    latest_audit_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = AuditSessionItem
        fields = (
            "id",
            "resource_uid",
            "resource_object_id",
            "resource_type",
            "membership",
            "status",
            "expected_parent_uid",
            "expected_sku",
            "expected_name",
            "expected_serial_number",
            "expected_location_path",
            "expected_category",
            "expected_department",
            "expected_group",
            "latest_audit_id",
            "scanned_at",
            "scanned_by",
            "remarks",
        )
        ref_name = "AuditSessionItem"


@embedded_resource
class AuditSessionOverlapSerializer(serializers.Serializer):
    """Compact summary of an existing in-progress session covering the same scope."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    title = serializers.CharField(read_only=True)
    status = choice_field(AuditSessionStatus.choices)
    started_at = serializers.DateTimeField(read_only=True)
    started_by = UserReferenceSerializer(read_only=True)

    class Meta:
        ref_name = "AuditSessionOverlap"


class AuditScopeSampleItemSerializer(serializers.Serializer):
    """Preview sample item returned by GET /api/labs/audit-sessions/preview."""

    uid = serializers.UUIDField(read_only=True)
    resource_type = serializers.SerializerMethodField()
    sku = serializers.CharField(allow_blank=True, read_only=True)
    name = serializers.CharField(allow_blank=True, read_only=True)
    location_path = serializers.CharField(allow_blank=True, read_only=True)

    class Meta:
        ref_name = "AuditScopeSampleItem"

    @extend_schema_field(ChoiceSerializer)
    def get_resource_type(self, item: Any) -> dict[str, str] | None:
        return to_choice(item.resource_type, AuditResourceType.choices)


class AuditScopePreviewSerializer(serializers.Serializer):
    """Dry-run scope preview response."""

    total_count = serializers.IntegerField(min_value=0, read_only=True)
    by_type = serializers.DictField(child=serializers.IntegerField(min_value=0), read_only=True)
    is_over_limit = serializers.BooleanField(read_only=True)
    limit = serializers.IntegerField(min_value=1, read_only=True)
    sample_items = AuditScopeSampleItemSerializer(many=True, read_only=True)
    overlapping_sessions = AuditSessionOverlapSerializer(many=True, read_only=True)

    class Meta:
        ref_name = "AuditScopePreview"


class AuditScopePreviewQuerySerializer(serializers.Serializer):
    """Query parameters for dry-run scope preview."""

    scope_kind = serializers.ChoiceField(choices=AuditScopeKind.choices, required=True)
    root_building_id = serializers.IntegerField(required=False, min_value=1)
    root_room_id = serializers.IntegerField(required=False, min_value=1)
    root_station_id = serializers.IntegerField(required=False, min_value=1)
    root_bench_id = serializers.IntegerField(required=False, min_value=1)
    include_descendants = serializers.BooleanField(required=False, default=True)
    include_licenses = serializers.BooleanField(required=False, default=True)
    resource_types = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Optional comma-separated subset of: equipment, bench, station, room, license.",
    )
    department_id = serializers.IntegerField(required=False, min_value=1)
    group_id = serializers.IntegerField(required=False, min_value=1)
    owner_id = serializers.IntegerField(required=False, min_value=1)
    equipment_category_id = serializers.IntegerField(required=False, min_value=1)
    equipment_kind_id = serializers.IntegerField(required=False, min_value=1)
    bench_group_id = serializers.IntegerField(required=False, min_value=1)
    license_category_id = serializers.IntegerField(required=False, min_value=1)
    include_inactive = serializers.BooleanField(required=False, default=False)
    resource_uids = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Optional comma-separated UUIDs for scope_kind=custom.",
    )
    source_session_id = serializers.IntegerField(required=False, min_value=1)

    class Meta:
        ref_name = "AuditScopePreviewQuery"


class CreateAuditSessionRequestSerializer(serializers.Serializer):
    """Request body to start a new scoped AuditSession."""

    title = serializers.CharField(required=False, allow_blank=True, default="", max_length=160)
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)
    scope_kind = serializers.ChoiceField(choices=AuditScopeKind.choices, required=True)
    root_building_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    root_room_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    root_station_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    root_bench_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    include_descendants = serializers.BooleanField(required=False, default=True)
    include_licenses = serializers.BooleanField(required=False, default=True)
    resource_types = serializers.ListField(
        child=serializers.ChoiceField(choices=AuditResourceType.choices),
        required=False,
        default=list,
        max_length=5,
    )
    department_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    group_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    owner_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    equipment_category_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    equipment_kind_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    bench_group_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    license_category_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    include_inactive = serializers.BooleanField(required=False, default=False)
    resource_uids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
        max_length=MAX_CUSTOM_RESOURCE_UIDS,
    )
    source_session_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    class Meta:
        ref_name = "CreateAuditSessionRequest"


class UpdateAuditSessionRequestSerializer(serializers.Serializer):
    """Partial update payload for an in-progress AuditSession."""

    title = serializers.CharField(required=False, max_length=160)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=2000)

    class Meta:
        ref_name = "UpdateAuditSessionRequest"


class AuditSessionActionRequestSerializer(serializers.Serializer):
    """Optional notes when completing or cancelling an AuditSession."""

    notes = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=2000)

    class Meta:
        ref_name = "AuditSessionActionRequest"


class AuditSessionListQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    """Query filters for GET /api/labs/audit-sessions."""

    search_target = "search"

    status = serializers.ChoiceField(choices=AuditSessionStatus.choices, required=False)
    scope_kind = serializers.ChoiceField(choices=AuditScopeKind.choices, required=False)
    started_by_id = serializers.IntegerField(required=False, min_value=1)

    class Meta:
        ref_name = "AuditSessionListQuery"


class AuditSessionItemListQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    """Query filters for GET /api/labs/audit-sessions/{session_id}/items."""

    search_target = "search"

    membership = serializers.ChoiceField(choices=AuditSessionItemMembership.choices, required=False)
    status = serializers.ChoiceField(choices=AuditSessionItemStatus.choices, required=False)
    resource_type = serializers.ChoiceField(choices=AuditResourceType.choices, required=False)
    parent_uid = serializers.UUIDField(required=False)

    class Meta:
        ref_name = "AuditSessionItemListQuery"


class RecordSessionScanRequestSerializer(serializers.Serializer):
    """Payload to record a scanned/inspected resource inside an AuditSession."""

    resource_uid = serializers.UUIDField(required=True)
    result = serializers.ChoiceField(choices=AUDIT_RESULT_INPUT_CHOICES, required=True)
    remarks = serializers.CharField(required=False, allow_blank=True, default="", max_length=255)
    audited_at = serializers.DateTimeField(required=False, allow_null=True)

    class Meta:
        ref_name = "RecordSessionScanRequest"


class AuditSessionScanResponseSerializer(serializers.Serializer):
    """Result returned when recording a scan into an AuditSession."""

    audit = ResourceAuditItemSerializer(read_only=True)
    item = AuditSessionItemSerializer(read_only=True)
    summary = AuditSessionSummarySerializer(read_only=True)

    class Meta:
        ref_name = "AuditSessionScanResponse"
