"""Request and response shapes of the 5S audit API (response standard REL, ENU, NAM; request standard BDY)."""

from __future__ import annotations

import json
from typing import Any

from django.db import models
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.search import SearchQueryMixin
from core.common.api.summary_serializers import (
    ChoiceSerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
    to_choice,
)
from core.common.api.wire_names import relation_name
from core.infrastructure.storage.urls import get_media_url
from core.labs.features.five_s_audit.application.access import five_s_actor, target_owner_id
from core.labs.features.five_s_audit.application.fixes import FIX_AUDIT_STATUSES
from core.labs.features.five_s_audit.application.policies import (
    can_read_audit,
    ensure_can_add_after_photo,
    ensure_can_cancel,
    ensure_can_cancel_fix,
    ensure_can_complete_fix,
    ensure_can_edit_fix,
    ensure_can_enter,
    ensure_can_raise_fix,
    ensure_can_reopen_fix,
    ensure_can_review,
    ensure_can_verify_fix,
)
from core.labs.features.five_s_audit.exceptions import FiveSAuditError
from core.labs.features.five_s_audit.queries import reference_photo_for, target_location
from core.labs.models.auditing.five_s import (
    PILLAR_ORDER,
    FiveSAudit,
    FiveSAuditStatus,
    FiveSAutoSource,
    FiveSBand,
    FiveSCadence,
    FiveSEntryMode,
    FiveSFix,
    FiveSFixEventKind,
    FiveSFixKind,
    FiveSFixStatus,
    FiveSPhotoFormat,
    FiveSPhotoKind,
    FiveSPhotoRule,
    FiveSPillar,
    FiveSRedTagDecision,
    FiveSTakenAtSource,
    FiveSTargetKind,
    FiveSTemplateVersionStatus,
)


class FiveSPhotoUploadKind(models.TextChoices):
    """Kinds a client uploads; ``after`` photos belong to a fix (send ``fix_id``)."""

    OVERVIEW = "overview", "Overview"
    BEFORE = "before", "Before"
    GENERAL = "general", "General"
    AFTER = "after", "After"


class FiveSReviewDecision(models.TextChoices):
    APPROVE = "approve", "Approve"
    RETURN = "return", "Send back"


UPLOAD_KIND_CHOICES = FiveSPhotoUploadKind.choices


# --- Relations -----------------------------------------------------------------------------------------------


class FiveSTargetSerializer(serializers.Serializer):
    """REL-13 polymorphic relation ``{id, uid, name, type}`` to the audited room, station or bench."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    type = serializers.ChoiceField(choices=FiveSTargetKind.choices, read_only=True)

    class Meta:
        ref_name = "FiveSTarget"


def target_relation(kind: str, target: Any) -> dict[str, Any] | None:
    if target is None:
        return None
    return {"id": target.pk, "uid": target.uid, "name": relation_name(target), "type": kind}


class FiveSNamedRelationSerializer(serializers.Serializer):
    """REL-3 relation ``{id, name}``."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "FiveSNamedRelation"


class FiveSPillarPercentSerializer(serializers.Serializer):
    """Per-pillar percent; ``null`` when every answer of the pillar was N/A."""

    sort = serializers.IntegerField(allow_null=True, read_only=True)
    set_in_order = serializers.IntegerField(allow_null=True, read_only=True)
    shine = serializers.IntegerField(allow_null=True, read_only=True)
    standardize = serializers.IntegerField(allow_null=True, read_only=True)
    sustain = serializers.IntegerField(allow_null=True, read_only=True)

    class Meta:
        ref_name = "FiveSPillarPercent"


def pillar_percent(value: Any) -> dict[str, int | None] | None:
    if value is None:
        return None
    return {pillar: value.get(pillar) for pillar in PILLAR_ORDER}


# --- Templates -----------------------------------------------------------------------------------------------


@embedded_resource
class FiveSCheckSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    pillar = choice_field(FiveSPillar.choices)
    position = serializers.IntegerField(read_only=True)
    prompt = serializers.CharField(read_only=True)
    guidance = serializers.CharField(read_only=True)
    weight = serializers.IntegerField(read_only=True)
    photo_rule = choice_field(FiveSPhotoRule.choices)
    is_critical = serializers.BooleanField(read_only=True)
    auto_source = choice_field(FiveSAutoSource.choices)

    class Meta:
        ref_name = "FiveSCheck"


@embedded_resource
class FiveSPublishedVersionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    version = serializers.IntegerField(read_only=True)
    check_count = serializers.IntegerField(read_only=True)
    published_at = serializers.DateTimeField(read_only=True)
    good_from = serializers.IntegerField(read_only=True, help_text="Total percent from which the band is good.")
    poor_below = serializers.IntegerField(read_only=True, help_text="Total percent below which the band is poor.")
    photo_threshold = serializers.IntegerField(
        read_only=True, help_text="Answers scoring at or below this need a photo when the rule is on_low."
    )
    is_overview_photo_required = serializers.BooleanField(source="require_overview_photo", read_only=True)

    class Meta:
        ref_name = "FiveSPublishedVersion"


class FiveSTemplateSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    target_types = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(read_only=True)
    published_version = serializers.SerializerMethodField()

    class Meta:
        ref_name = "FiveSTemplate"

    @extend_schema_field(ChoiceSerializer(many=True))
    def get_target_types(self, obj: Any) -> list[dict[str, str] | None]:
        return [to_choice(kind, FiveSTargetKind.choices) for kind in obj.target_kinds]

    @extend_schema_field(FiveSPublishedVersionSerializer(allow_null=True))
    def get_published_version(self, obj: Any) -> dict[str, Any] | None:
        versions = getattr(obj, "published_versions", [])
        return FiveSPublishedVersionSerializer(versions[0]).data if versions else None


@embedded_resource
class FiveSTemplateVersionSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    version = serializers.IntegerField(read_only=True)
    status = choice_field(FiveSTemplateVersionStatus.choices)
    check_count = serializers.IntegerField(read_only=True)
    published_at = serializers.DateTimeField(read_only=True, allow_null=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)

    class Meta:
        ref_name = "FiveSTemplateVersionSummary"


class FiveSTemplateDetailSerializer(FiveSTemplateSerializer):
    """A checklist with every version, newest first, for the editor."""

    versions = FiveSTemplateVersionSummarySerializer(source="all_versions", many=True, read_only=True)

    class Meta:
        ref_name = "FiveSTemplateDetail"


class FiveSTemplateVersionSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    template = serializers.SerializerMethodField()
    version = serializers.IntegerField(read_only=True)
    status = choice_field(FiveSTemplateVersionStatus.choices)
    published_at = serializers.DateTimeField(read_only=True, allow_null=True)
    good_from = serializers.IntegerField(read_only=True, help_text="Total percent from which the band is good.")
    poor_below = serializers.IntegerField(read_only=True, help_text="Total percent below which the band is poor.")
    photo_threshold = serializers.IntegerField(
        read_only=True, help_text="Answers scoring at or below this need a photo when the rule is on_low."
    )
    is_overview_photo_required = serializers.BooleanField(source="require_overview_photo", read_only=True)
    checks = FiveSCheckSerializer(many=True, read_only=True)

    class Meta:
        ref_name = "FiveSTemplateVersion"

    @extend_schema_field(FiveSNamedRelationSerializer)
    def get_template(self, obj: Any) -> dict[str, Any]:
        return {"id": obj.template_id, "name": obj.template.name}


# --- Audits --------------------------------------------------------------------------------------------------


@embedded_resource
class FiveSAnswerSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    check_id = serializers.IntegerField(source="template_check_id", read_only=True)
    pillar = choice_field(FiveSPillar.choices)
    position = serializers.IntegerField(read_only=True)
    prompt = serializers.CharField(read_only=True)
    guidance = serializers.CharField(read_only=True)
    weight = serializers.IntegerField(read_only=True)
    photo_rule = choice_field(FiveSPhotoRule.choices)
    is_critical = serializers.BooleanField(read_only=True)
    score = serializers.IntegerField(read_only=True, allow_null=True, min_value=0, max_value=5)
    is_not_applicable = serializers.BooleanField(source="not_applicable", read_only=True)
    remark = serializers.CharField(read_only=True)
    hint = serializers.CharField(read_only=True)
    hint_score = serializers.IntegerField(read_only=True, allow_null=True)
    answered_by = UserReferenceSerializer(read_only=True, allow_null=True)
    answered_at = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta:
        ref_name = "FiveSAnswer"


@extend_schema_field(OpenApiTypes.URI)
class FiveSPhotoURLField(serializers.Field):
    """Presigned (MinIO) or absolute media URL of the stored JPEG."""

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("source", "file")
        kwargs["read_only"] = True
        super().__init__(**kwargs)

    def to_representation(self, value: Any) -> str | None:
        return get_media_url(value, request=self.context.get("request"))


@embedded_resource
class FiveSReferencePhotoSerializer(serializers.Serializer):
    """How the place should look; the auditor compares it with the "matches its reference photo" check."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    file_url = FiveSPhotoURLField(allow_null=True)
    width = serializers.IntegerField(read_only=True)
    height = serializers.IntegerField(read_only=True)
    caption = serializers.CharField(read_only=True)
    uploaded_by = UserReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)

    class Meta:
        ref_name = "FiveSReferencePhoto"


class FiveSMarkupShapeSerializer(serializers.Serializer):
    type = serializers.CharField(max_length=8, help_text="Shape: circle, arrow or rect.")
    x = serializers.FloatField(min_value=0, max_value=1)
    y = serializers.FloatField(min_value=0, max_value=1)
    w = serializers.FloatField(min_value=-1, max_value=1, help_text="Negative only for an arrow that points left.")
    h = serializers.FloatField(min_value=-1, max_value=1, help_text="Negative only for an arrow that points up.")
    color = serializers.RegexField(r"^#[0-9a-fA-F]{6}$", required=False)

    class Meta:
        ref_name = "FiveSMarkupShape"


@embedded_resource
class FiveSPhotoSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    audit_id = serializers.IntegerField(read_only=True)
    kind = choice_field(FiveSPhotoKind.choices)
    sequence = serializers.IntegerField(read_only=True, allow_null=True, help_text="P-number on the paper sheet.")
    answer_id = serializers.IntegerField(read_only=True, allow_null=True)
    fix_id = serializers.IntegerField(read_only=True, allow_null=True)
    file_url = FiveSPhotoURLField(allow_null=True)
    width = serializers.IntegerField(read_only=True)
    height = serializers.IntegerField(read_only=True)
    size_bytes = serializers.IntegerField(source="size", read_only=True)
    original_filename = serializers.CharField(read_only=True)
    original_format = choice_field(FiveSPhotoFormat.choices)
    taken_at = serializers.DateTimeField(read_only=True)
    taken_at_source = choice_field(FiveSTakenAtSource.choices)
    is_time_mismatch = serializers.BooleanField(source="time_mismatch", read_only=True)
    caption = serializers.CharField(read_only=True)
    markup = FiveSMarkupShapeSerializer(many=True, read_only=True)
    uploaded_by = UserReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)

    class Meta:
        ref_name = "FiveSPhoto"


@embedded_resource
class FiveSFixSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    answer_id = serializers.IntegerField(read_only=True)
    kind = choice_field(FiveSFixKind.choices)
    title = serializers.CharField(read_only=True)
    status = choice_field(FiveSFixStatus.choices)
    owner = UserReferenceSerializer(read_only=True)
    due_date = serializers.DateField(read_only=True)

    class Meta:
        ref_name = "FiveSFixSummary"


class FiveSAuditCapabilitiesSerializer(serializers.Serializer):
    """What the caller may do on this audit now; the server still decides on every request."""

    can_start = serializers.BooleanField(
        read_only=True,
        help_text="The audit is scheduled; starting it, or printing its sheet, moves it to in progress.",
    )
    can_enter = serializers.BooleanField(read_only=True)
    can_review = serializers.BooleanField(read_only=True)
    can_cancel = serializers.BooleanField(read_only=True)
    can_raise_fix = serializers.BooleanField(read_only=True)
    can_set_reference_photo = serializers.BooleanField(
        read_only=True, help_text="The place's owner or a 5S manager may set its reference photo."
    )

    class Meta:
        ref_name = "FiveSAuditCapabilities"


def _allowed(check: Any) -> bool:
    try:
        check()
    except FiveSAuditError:
        return False
    return True


def audit_capabilities(audit: FiveSAudit, request: Any) -> dict[str, bool]:
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return {
            "can_start": False,
            "can_enter": False,
            "can_review": False,
            "can_cancel": False,
            "can_raise_fix": False,
            "can_set_reference_photo": False,
        }
    actor = five_s_actor(user)
    owner_id = target_owner_id(audit)
    open_states = (FiveSAuditStatus.SCHEDULED, FiveSAuditStatus.IN_PROGRESS)
    return {
        "can_start": audit.status == FiveSAuditStatus.SCHEDULED
        and _allowed(lambda: ensure_can_enter(actor, auditor_id=audit.auditor_id)),
        "can_enter": audit.status == FiveSAuditStatus.IN_PROGRESS
        and _allowed(lambda: ensure_can_enter(actor, auditor_id=audit.auditor_id)),
        "can_review": audit.status == FiveSAuditStatus.SUBMITTED
        and _allowed(lambda: ensure_can_review(actor, auditor_id=audit.auditor_id, target_owner_id=owner_id)),
        "can_cancel": audit.status in open_states
        and _allowed(lambda: ensure_can_cancel(actor, auditor_id=audit.auditor_id)),
        "can_raise_fix": audit.status in FIX_AUDIT_STATUSES
        and _allowed(lambda: ensure_can_raise_fix(actor, auditor_id=audit.auditor_id)),
        "can_set_reference_photo": actor.can_manage or (owner_id is not None and owner_id == actor.user_id),
    }


class FiveSAuditSerializer(serializers.Serializer):
    """An audit in lists: target, status, walk date, score and band."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True, help_text="Short audit code printed on the sheet.")
    target = serializers.SerializerMethodField()
    target_location = serializers.SerializerMethodField(help_text="Where the target is (room, station).")
    template_version = serializers.SerializerMethodField()
    status = choice_field(FiveSAuditStatus.choices)
    entry_mode = choice_field(FiveSEntryMode.choices)
    conducted_date = serializers.DateField(read_only=True, allow_null=True, help_text="The day the target was walked.")
    due_date = serializers.DateField(read_only=True, allow_null=True)
    auditor = UserReferenceSerializer(read_only=True)
    total_pct = serializers.IntegerField(read_only=True, allow_null=True)
    band = choice_field(FiveSBand.choices, allow_null=True)
    open_fix_count = serializers.SerializerMethodField()
    started_at = serializers.DateTimeField(read_only=True, allow_null=True)
    submitted_at = serializers.DateTimeField(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)

    class Meta:
        ref_name = "FiveSAudit"

    @extend_schema_field(FiveSTargetSerializer)
    def get_target(self, obj: FiveSAudit) -> dict[str, Any] | None:
        return target_relation(obj.target_kind, obj.target)

    def get_target_location(self, obj: FiveSAudit) -> str:
        return target_location(obj.target_kind, obj.target) if obj.target is not None else ""

    @extend_schema_field(FiveSNamedRelationSerializer)
    def get_template_version(self, obj: FiveSAudit) -> dict[str, Any]:
        version = obj.template_version
        return {"id": version.pk, "name": f"{version.template.name} v{version.version}"}

    def get_open_fix_count(self, obj: FiveSAudit) -> int:
        annotated = getattr(obj, "open_fix_count", None)
        if annotated is not None:
            return int(annotated)
        return sum(1 for fix in obj.fixes.all() if fix.status == FiveSFixStatus.OPEN)


class FiveSAuditDetailSerializer(FiveSAuditSerializer):
    """The whole audit: answers in pillar order, live photos, fixes, scores once submitted."""

    notes = serializers.CharField(read_only=True)
    template_rules = serializers.SerializerMethodField()
    pillar_pct = serializers.SerializerMethodField()
    is_capped_by_critical = serializers.BooleanField(source="capped_by_critical", read_only=True)
    submitted_by = UserReferenceSerializer(read_only=True, allow_null=True)
    reviewer = UserReferenceSerializer(read_only=True, allow_null=True)
    reviewed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    review_comment = serializers.CharField(read_only=True)
    returned_count = serializers.IntegerField(read_only=True)
    cancelled_at = serializers.DateTimeField(read_only=True, allow_null=True)
    cancel_reason = serializers.CharField(read_only=True)
    sheet_printed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    previous_audit_id = serializers.IntegerField(read_only=True, allow_null=True)
    capabilities = serializers.SerializerMethodField()
    answers = FiveSAnswerSerializer(many=True, read_only=True)
    photos = FiveSPhotoSerializer(many=True, read_only=True)
    fixes = FiveSFixSummarySerializer(many=True, read_only=True)
    reference_photo = serializers.SerializerMethodField()

    class Meta:
        ref_name = "FiveSAuditDetail"

    @extend_schema_field(FiveSPublishedVersionSerializer)
    def get_template_rules(self, obj: FiveSAudit) -> dict[str, Any]:
        version = obj.template_version
        return {
            "id": version.pk,
            "version": version.version,
            "check_count": len(obj.answers.all()),
            "published_at": version.published_at,
            "good_from": version.good_from,
            "poor_below": version.poor_below,
            "photo_threshold": version.photo_threshold,
            "is_overview_photo_required": version.require_overview_photo,
        }

    @extend_schema_field(FiveSPillarPercentSerializer(allow_null=True))
    def get_pillar_pct(self, obj: FiveSAudit) -> dict[str, int | None] | None:
        return pillar_percent(obj.pillar_pct)

    @extend_schema_field(FiveSReferencePhotoSerializer(allow_null=True))
    def get_reference_photo(self, obj: FiveSAudit) -> dict[str, Any] | None:
        photo = reference_photo_for(obj)
        return FiveSReferencePhotoSerializer(photo, context=self.context).data if photo is not None else None

    @extend_schema_field(FiveSAuditCapabilitiesSerializer)
    def get_capabilities(self, obj: FiveSAudit) -> dict[str, bool]:
        return audit_capabilities(obj, self.context.get("request"))


@embedded_resource
class FiveSEmbeddedAuditSerializer(FiveSAuditDetailSerializer):
    """The audit inside the sheet and report projections."""

    class Meta:
        ref_name = "FiveSEmbeddedAudit"


@embedded_resource
class FiveSPreviousAuditSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    conducted_date = serializers.DateField(read_only=True, allow_null=True)
    submitted_at = serializers.DateTimeField(read_only=True, allow_null=True)
    total_pct = serializers.IntegerField(read_only=True, allow_null=True)
    band = choice_field(FiveSBand.choices, allow_null=True)
    pillar_pct = serializers.SerializerMethodField()

    class Meta:
        ref_name = "FiveSPreviousAudit"

    @extend_schema_field(FiveSPillarPercentSerializer(allow_null=True))
    def get_pillar_pct(self, obj: Any) -> dict[str, int | None] | None:
        return pillar_percent(obj.pillar_pct)


class FiveSSheetSerializer(serializers.Serializer):
    """Print projection (AC12): the audit, the previous audit's open fixes, and the lab's photo rule."""

    audit = FiveSEmbeddedAuditSerializer(read_only=True)
    previous_open_fixes = FiveSFixSummarySerializer(many=True, read_only=True)
    photo_notice = serializers.CharField(read_only=True, help_text="The lab's photo rule, printed on the sheet.")

    class Meta:
        ref_name = "FiveSSheet"


class FiveSBeforeAfterSerializer(serializers.Serializer):
    fix = FiveSFixSummarySerializer(read_only=True)
    before_photo_ids = serializers.SerializerMethodField()
    after_photo_ids = serializers.SerializerMethodField()

    class Meta:
        ref_name = "FiveSBeforeAfter"

    @extend_schema_field(serializers.ListField(child=serializers.IntegerField()))
    def get_before_photo_ids(self, obj: dict[str, Any]) -> list[int]:
        return [photo.pk for photo in obj["before"]]

    @extend_schema_field(serializers.ListField(child=serializers.IntegerField()))
    def get_after_photo_ids(self, obj: dict[str, Any]) -> list[int]:
        return [photo.pk for photo in obj["after"]]


class FiveSReportSerializer(serializers.Serializer):
    """Report projection (AC11)."""

    audit = FiveSEmbeddedAuditSerializer(read_only=True)
    previous_audit = FiveSPreviousAuditSerializer(read_only=True, allow_null=True)
    before_after = FiveSBeforeAfterSerializer(many=True, read_only=True)

    class Meta:
        ref_name = "FiveSReport"


class FiveSOverviewRowSerializer(serializers.Serializer):
    """One audited target: latest score and band, the score before it, its open audit and fixes."""

    target = serializers.SerializerMethodField()
    target_location = serializers.CharField(read_only=True)
    latest_audit_id = serializers.IntegerField(read_only=True, allow_null=True)
    latest_conducted_date = serializers.DateField(read_only=True, allow_null=True)
    latest_total_pct = serializers.IntegerField(read_only=True, allow_null=True)
    latest_band = choice_field(FiveSBand.choices, allow_null=True)
    previous_total_pct = serializers.IntegerField(read_only=True, allow_null=True)
    open_audit_id = serializers.IntegerField(read_only=True, allow_null=True)
    open_audit_status = choice_field(FiveSAuditStatus.choices, allow_null=True)
    open_audit_entry_mode = choice_field(FiveSEntryMode.choices, allow_null=True)
    open_audit_due_date = serializers.DateField(
        read_only=True, allow_null=True, help_text="When the open audit is due."
    )
    is_audit_overdue = serializers.BooleanField(read_only=True, help_text="The open audit is past its due date.")
    next_due_date = serializers.DateField(
        read_only=True, allow_null=True, help_text="The active schedule's next due date."
    )
    open_fix_count = serializers.IntegerField(read_only=True)
    overdue_fix_count = serializers.IntegerField(read_only=True)
    audit_count = serializers.IntegerField(read_only=True, help_text="Submitted or reviewed audits of the target.")

    class Meta:
        ref_name = "FiveSOverviewRow"

    @extend_schema_field(FiveSTargetSerializer)
    def get_target(self, obj: Any) -> dict[str, Any]:
        return {"id": obj.target_id, "uid": obj.target_uid, "name": obj.target_name, "type": obj.target_kind}


# --- Inputs and queries --------------------------------------------------------------------------------------


class StartFiveSAuditRequestSerializer(serializers.Serializer):
    """Start an audit of one target: ``target_type`` + ``target_id`` from a picker, or ``target_uid`` from a QR."""

    template_id = serializers.IntegerField(min_value=1)
    entry_mode = serializers.ChoiceField(choices=FiveSEntryMode.choices)
    target_type = serializers.ChoiceField(choices=FiveSTargetKind.choices, required=False)
    target_id = serializers.IntegerField(min_value=1, required=False)
    target_uid = serializers.UUIDField(required=False, help_text="The resource uid read from its QR label.")
    notes = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")

    class Meta:
        ref_name = "StartFiveSAuditRequest"

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        by_picker = attrs.get("target_type") is not None or attrs.get("target_id") is not None
        if attrs.get("target_uid") is not None:
            if by_picker:
                raise serializers.ValidationError({"target_uid": "Send target_uid or target_type and target_id."})
        elif attrs.get("target_type") is None or attrs.get("target_id") is None:
            raise serializers.ValidationError({"target_id": "Send target_type and target_id, or target_uid."})
        return attrs


class UpdateFiveSAuditRequestSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    conducted_date = serializers.DateField(required=False, help_text="The day the target was walked.")
    entry_mode = serializers.ChoiceField(choices=FiveSEntryMode.choices, required=False)

    class Meta:
        ref_name = "UpdateFiveSAuditRequest"


class SaveFiveSAnswerRequestSerializer(serializers.Serializer):
    """The whole answer state (PUT): a score 0 to 5, or ``is_not_applicable``, and a remark."""

    score = serializers.IntegerField(min_value=0, max_value=5, allow_null=True)
    is_not_applicable = serializers.BooleanField(default=False)
    remark = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")

    class Meta:
        ref_name = "SaveFiveSAnswerRequest"

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs.get("is_not_applicable") and attrs.get("score") is not None:
            raise serializers.ValidationError({"score": "Leave the score empty when the check is not applicable."})
        return attrs


class SubmitFiveSAuditRequestSerializer(serializers.Serializer):
    conducted_date = serializers.DateField(required=False, help_text="Set or correct the walk date when submitting.")

    class Meta:
        ref_name = "SubmitFiveSAuditRequest"


class ReviewFiveSAuditRequestSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=FiveSReviewDecision.choices)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")

    class Meta:
        ref_name = "ReviewFiveSAuditRequest"


class CancelFiveSAuditRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")

    class Meta:
        ref_name = "CancelFiveSAuditRequest"


class EmptyFiveSActionRequestSerializer(serializers.Serializer):
    class Meta:
        ref_name = "EmptyFiveSActionRequest"


@extend_schema_field(OpenApiTypes.BINARY)
class _PhotoUploadField(serializers.FileField):
    """Documents the multipart part as binary. The server sniffs the type itself."""


@extend_schema_field(serializers.ListField(child=FiveSMarkupShapeSerializer()))
class _MarkupJSONField(serializers.Field):
    """Markup shapes, sent as a JSON string inside the multipart body."""

    def to_internal_value(self, data: Any) -> list[dict[str, Any]]:
        if isinstance(data, list):
            return data
        try:
            parsed = json.loads(data or "[]")
        except (TypeError, ValueError) as exc:
            raise serializers.ValidationError("Send markup as a JSON list.") from exc
        if not isinstance(parsed, list):
            raise serializers.ValidationError("Send markup as a JSON list.")
        return parsed

    def to_representation(self, value: Any) -> Any:
        return value


class UploadFiveSPhotoRequestSerializer(serializers.Serializer):
    file = _PhotoUploadField(help_text="JPEG, PNG, WebP or HEIC camera original, at most 15 MB.")
    kind = serializers.ChoiceField(choices=UPLOAD_KIND_CHOICES, required=False, default=FiveSPhotoKind.GENERAL)
    answer_id = serializers.RegexField(
        r"^[1-9][0-9]{0,17}$", required=False, help_text="Id of the answer this photo is evidence for."
    )
    fix_id = serializers.RegexField(
        r"^[1-9][0-9]{0,17}$", required=False, help_text="Id of the fix an after photo shows done (kind after)."
    )
    client_modified_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
        help_text="The file's last-modified time; used when the photo has no EXIF time.",
    )
    original_filename = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")
    caption = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")
    markup = _MarkupJSONField(required=False)

    class Meta:
        ref_name = "UploadFiveSPhotoRequest"


class UpdateFiveSPhotoRequestSerializer(serializers.Serializer):
    answer_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    kind = serializers.ChoiceField(choices=UPLOAD_KIND_CHOICES, required=False)
    caption = serializers.CharField(required=False, allow_blank=True, max_length=255)
    markup = FiveSMarkupShapeSerializer(many=True, required=False)

    class Meta:
        ref_name = "UpdateFiveSPhotoRequest"


class FiveSAuditListQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    target_type = serializers.ChoiceField(choices=FiveSTargetKind.choices, required=False)
    room_id = serializers.IntegerField(min_value=1, required=False)
    station_id = serializers.IntegerField(min_value=1, required=False)
    bench_id = serializers.IntegerField(min_value=1, required=False)
    status = serializers.ChoiceField(choices=FiveSAuditStatus.choices, required=False)
    band = serializers.ChoiceField(choices=FiveSBand.choices, required=False)
    entry_mode = serializers.ChoiceField(choices=FiveSEntryMode.choices, required=False)
    auditor_id = serializers.IntegerField(min_value=1, required=False)

    class Meta:
        ref_name = "FiveSAuditListQuery"


class FiveSOverviewQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    target_type = serializers.ChoiceField(choices=FiveSTargetKind.choices, required=False)
    band = serializers.ChoiceField(choices=FiveSBand.choices, required=False)
    owner_id = serializers.IntegerField(min_value=1, required=False)
    is_overdue = serializers.BooleanField(
        required=False, allow_null=True, default=None, help_text="Only targets whose open audit is past due."
    )

    class Meta:
        ref_name = "FiveSOverviewQuery"


# --- Fixes ---------------------------------------------------------------------------------------------------


class FiveSFixCapabilitiesSerializer(serializers.Serializer):
    """What the caller may do on this fix now; the server still decides on every request."""

    can_edit = serializers.BooleanField(read_only=True)
    can_complete = serializers.BooleanField(read_only=True)
    can_add_photo = serializers.BooleanField(read_only=True)
    can_verify = serializers.BooleanField(read_only=True)
    can_reopen = serializers.BooleanField(read_only=True)
    can_cancel = serializers.BooleanField(read_only=True)
    can_raise_ticket = serializers.BooleanField(read_only=True)
    can_read_audit = serializers.BooleanField(
        read_only=True,
        help_text="The caller may open the audit; a fix owner who is neither auditor nor owner may not.",
    )

    class Meta:
        ref_name = "FiveSFixCapabilities"


def fix_capabilities(fix: FiveSFix, request: Any) -> dict[str, bool]:
    user = getattr(request, "user", None)
    keys = (
        "can_edit",
        "can_complete",
        "can_add_photo",
        "can_verify",
        "can_reopen",
        "can_cancel",
        "can_raise_ticket",
        "can_read_audit",
    )
    if user is None or not getattr(user, "is_authenticated", False):
        return dict.fromkeys(keys, False)
    actor = five_s_actor(user)
    audit = fix.audit
    owner_id = target_owner_id(audit)
    is_open = fix.status == FiveSFixStatus.OPEN
    is_live = audit.status != FiveSAuditStatus.CANCELLED  # I2: a fix of a cancelled audit does not move
    return {
        "can_edit": is_open
        and _allowed(lambda: ensure_can_edit_fix(actor, auditor_id=audit.auditor_id, raised_by_id=fix.creator_id)),
        "can_complete": is_open and _allowed(lambda: ensure_can_complete_fix(actor, fix_owner_id=fix.owner_id)),
        "can_add_photo": is_open and _allowed(lambda: ensure_can_add_after_photo(actor, fix_owner_id=fix.owner_id)),
        "can_verify": is_live
        and fix.status == FiveSFixStatus.DONE
        and _allowed(
            lambda: ensure_can_verify_fix(
                actor, auditor_id=audit.auditor_id, target_owner_id=owner_id, completed_by_id=fix.completed_by_id
            )
        ),
        "can_reopen": is_live
        and fix.status in (FiveSFixStatus.DONE, FiveSFixStatus.VERIFIED)
        and _allowed(lambda: ensure_can_reopen_fix(actor, auditor_id=audit.auditor_id, target_owner_id=owner_id)),
        "can_cancel": is_open
        and _allowed(lambda: ensure_can_cancel_fix(actor, auditor_id=audit.auditor_id, raised_by_id=fix.creator_id)),
        "can_raise_ticket": actor.can_manage
        and is_live
        and not fix.ticket_key
        and fix.status in (FiveSFixStatus.OPEN, FiveSFixStatus.DONE),
        "can_read_audit": can_read_audit(actor, auditor_id=audit.auditor_id, target_owner_id=owner_id),
    }


class FiveSFixSerializer(serializers.Serializer):
    """A fix in lists: what, where, who, by when, and its state (overdue is derived, I11)."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    audit_id = serializers.IntegerField(read_only=True)
    answer_id = serializers.IntegerField(read_only=True)
    kind = choice_field(FiveSFixKind.choices)
    title = serializers.CharField(read_only=True)
    status = choice_field(FiveSFixStatus.choices)
    is_overdue = serializers.SerializerMethodField()
    owner = UserReferenceSerializer(read_only=True)
    due_date = serializers.DateField(read_only=True)
    target = serializers.SerializerMethodField()
    target_location = serializers.SerializerMethodField()
    check_prompt = serializers.CharField(source="answer.prompt", read_only=True, help_text="The check it came from.")
    red_tag_decision = choice_field(FiveSRedTagDecision.choices, allow_null=True)
    reopened_count = serializers.IntegerField(read_only=True)
    ticket_key = serializers.CharField(read_only=True, help_text="The Support Desk ticket, when one was opened.")
    completed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    verified_at = serializers.DateTimeField(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        ref_name = "FiveSFix"

    @extend_schema_field(serializers.BooleanField())
    def get_is_overdue(self, obj: FiveSFix) -> bool:
        from django.utils import timezone

        return obj.status == FiveSFixStatus.OPEN and obj.due_date < timezone.localdate()

    @extend_schema_field(FiveSTargetSerializer)
    def get_target(self, obj: FiveSFix) -> dict[str, Any] | None:
        return target_relation(obj.audit.target_kind, obj.audit.target)

    @extend_schema_field(serializers.CharField())
    def get_target_location(self, obj: FiveSFix) -> str:
        return target_location(obj.audit.target_kind, obj.audit.target)

    @extend_schema_field(FiveSFixCapabilitiesSerializer)
    def get_capabilities(self, obj: FiveSFix) -> dict[str, bool]:
        return fix_capabilities(obj, self.context.get("request"))


@embedded_resource
class FiveSFixEventSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    event = choice_field(FiveSFixEventKind.choices)
    actor = UserReferenceSerializer(read_only=True, allow_null=True)
    comment = serializers.CharField(read_only=True)
    occurred_at = serializers.DateTimeField(source="at", read_only=True)

    class Meta:
        ref_name = "FiveSFixEvent"


class FiveSFixDetailSerializer(FiveSFixSerializer):
    """One fix with its description, the photos of its check (before), its own after photos and its history."""

    description = serializers.CharField(read_only=True)
    last_comment = serializers.CharField(read_only=True, help_text="The latest reopen or cancel reason.")
    raised_by = UserReferenceSerializer(source="creator", read_only=True, allow_null=True)
    completed_by = UserReferenceSerializer(read_only=True, allow_null=True)
    verified_by = UserReferenceSerializer(read_only=True, allow_null=True)
    resource_uid = serializers.UUIDField(read_only=True, allow_null=True)
    before_photos = FiveSPhotoSerializer(many=True, read_only=True)
    after_photos = FiveSPhotoSerializer(many=True, read_only=True)
    events = FiveSFixEventSerializer(source="event_list", many=True, read_only=True)

    class Meta:
        ref_name = "FiveSFixDetail"


class RaiseFiveSFixRequestSerializer(serializers.Serializer):
    answer_id = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=FiveSFixKind.choices, required=False, default=FiveSFixKind.FIX)
    title = serializers.CharField(max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, max_length=4000, default="")
    owner_id = serializers.IntegerField(min_value=1)
    due_date = serializers.DateField()
    resource_uid = serializers.UUIDField(
        required=False, allow_null=True, help_text="Inventory item a red tag is about (never changed by the fix)."
    )

    class Meta:
        ref_name = "RaiseFiveSFixRequest"


class UpdateFiveSFixRequestSerializer(serializers.Serializer):
    title = serializers.CharField(required=False, max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    owner_id = serializers.IntegerField(min_value=1, required=False)
    due_date = serializers.DateField(required=False)

    class Meta:
        ref_name = "UpdateFiveSFixRequest"


class CompleteFiveSFixRequestSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")
    red_tag_decision = serializers.ChoiceField(
        choices=FiveSRedTagDecision.choices, required=False, help_text="Required for a red tag (I10)."
    )

    class Meta:
        ref_name = "CompleteFiveSFixRequest"


class FiveSFixCommentRequestSerializer(serializers.Serializer):
    comment = serializers.CharField(max_length=2000)

    class Meta:
        ref_name = "FiveSFixCommentRequest"


class FiveSFixListQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    status = serializers.ChoiceField(choices=FiveSFixStatus.choices, required=False)
    is_overdue = serializers.BooleanField(required=False, allow_null=True, default=None)
    owner_id = serializers.IntegerField(min_value=1, required=False)
    is_mine = serializers.BooleanField(required=False, default=False, help_text="Only fixes the caller owns.")
    room_id = serializers.IntegerField(min_value=1, required=False)
    audit_id = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=FiveSFixKind.choices, required=False)

    class Meta:
        ref_name = "FiveSFixListQuery"


# --- Schedules and trends ------------------------------------------------------------------------------------


class FiveSScheduleSerializer(serializers.Serializer):
    """Audit one target with one checklist on a cadence; the rotation names the auditors in turn."""

    id = serializers.IntegerField(read_only=True)
    target = serializers.SerializerMethodField()
    target_location = serializers.SerializerMethodField()
    template = serializers.SerializerMethodField()
    cadence = choice_field(FiveSCadence.choices)
    start_date = serializers.DateField(read_only=True)
    next_due_date = serializers.DateField(read_only=True)
    lead_days = serializers.IntegerField(read_only=True, help_text="Days before the due date the audit appears.")
    rotation = UserReferenceSerializer(
        source="rotation_users", many=True, read_only=True, help_text="Auditors in turn; empty means the owner."
    )
    is_active = serializers.BooleanField(read_only=True)
    missed_count = serializers.IntegerField(read_only=True, help_text="Scheduled audits that expired unwalked.")
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)

    class Meta:
        ref_name = "FiveSSchedule"

    @extend_schema_field(FiveSTargetSerializer)
    def get_target(self, obj: Any) -> dict[str, Any] | None:
        return target_relation(obj.target_kind, obj.target)

    @extend_schema_field(serializers.CharField())
    def get_target_location(self, obj: Any) -> str:
        return target_location(obj.target_kind, obj.target) if obj.target is not None else ""

    @extend_schema_field(FiveSNamedRelationSerializer)
    def get_template(self, obj: Any) -> dict[str, Any]:
        return {"id": obj.template_id, "name": obj.template.name}


class CreateFiveSScheduleRequestSerializer(serializers.Serializer):
    target_type = serializers.ChoiceField(choices=FiveSTargetKind.choices)
    target_id = serializers.IntegerField(min_value=1)
    template_id = serializers.IntegerField(min_value=1)
    cadence = serializers.ChoiceField(choices=FiveSCadence.choices)
    start_date = serializers.DateField(help_text="The first due date.")
    lead_days = serializers.IntegerField(min_value=0, max_value=30, required=False, default=2)
    rotation_user_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, default=list, max_length=20
    )

    class Meta:
        ref_name = "CreateFiveSScheduleRequest"


class UpdateFiveSScheduleRequestSerializer(serializers.Serializer):
    cadence = serializers.ChoiceField(choices=FiveSCadence.choices, required=False)
    lead_days = serializers.IntegerField(min_value=0, max_value=30, required=False)
    rotation_user_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, max_length=20
    )
    next_due_date = serializers.DateField(required=False)
    is_active = serializers.BooleanField(required=False)

    class Meta:
        ref_name = "UpdateFiveSScheduleRequest"


class FiveSScheduleListQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    is_active = serializers.BooleanField(required=False, allow_null=True, default=None)
    target_type = serializers.ChoiceField(choices=FiveSTargetKind.choices, required=False)

    class Meta:
        ref_name = "FiveSScheduleListQuery"


class FiveSTrendPointSerializer(serializers.Serializer):
    audit_id = serializers.IntegerField(source="id", read_only=True)
    conducted_date = serializers.DateField(read_only=True, allow_null=True)
    submitted_at = serializers.DateTimeField(read_only=True, allow_null=True)
    total_pct = serializers.IntegerField(read_only=True, allow_null=True)
    band = choice_field(FiveSBand.choices, allow_null=True)
    pillar_pct = serializers.SerializerMethodField()

    class Meta:
        ref_name = "FiveSTrendPoint"

    @extend_schema_field(FiveSPillarPercentSerializer(allow_null=True))
    def get_pillar_pct(self, obj: Any) -> dict[str, int | None] | None:
        return pillar_percent(obj.pillar_pct)


class FiveSTrendQuerySerializer(serializers.Serializer):
    target_type = serializers.ChoiceField(choices=FiveSTargetKind.choices)
    target_id = serializers.IntegerField(min_value=1)
    limit = serializers.IntegerField(min_value=1, max_value=24, required=False, default=12)

    class Meta:
        ref_name = "FiveSTrendQuery"


class BeginFiveSAuditRequestSerializer(serializers.Serializer):
    entry_mode = serializers.ChoiceField(
        choices=FiveSEntryMode.choices, required=False, help_text="Direct entry or paper; paper when left out."
    )

    class Meta:
        ref_name = "BeginFiveSAuditRequest"


# --- Checklist editor, reference photos ----------------------------------------------------------------------


class CreateFiveSTemplateRequestSerializer(serializers.Serializer):
    code = serializers.RegexField(r"^[a-z0-9][a-z0-9-]{1,63}$", help_text="Stable key, lowercase with hyphens.")
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(required=False, allow_blank=True, max_length=4000, default="")
    target_types = serializers.ListField(
        child=serializers.ChoiceField(choices=FiveSTargetKind.choices), min_length=1, max_length=3
    )

    class Meta:
        ref_name = "CreateFiveSTemplateRequest"


class UpdateFiveSTemplateRequestSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=120)
    description = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    target_types = serializers.ListField(
        child=serializers.ChoiceField(choices=FiveSTargetKind.choices), required=False, min_length=1, max_length=3
    )
    is_active = serializers.BooleanField(required=False)

    class Meta:
        ref_name = "UpdateFiveSTemplateRequest"


class FiveSCheckInputSerializer(serializers.Serializer):
    pillar = serializers.ChoiceField(choices=FiveSPillar.choices)
    prompt = serializers.CharField(max_length=255)
    guidance = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")
    weight = serializers.IntegerField(min_value=1, max_value=3, required=False, default=1)
    photo_rule = serializers.ChoiceField(choices=FiveSPhotoRule.choices, required=False, default=FiveSPhotoRule.ON_LOW)
    is_critical = serializers.BooleanField(required=False, default=False)
    auto_source = serializers.ChoiceField(
        choices=FiveSAutoSource.choices, required=False, default=FiveSAutoSource.NONE
    )

    class Meta:
        ref_name = "FiveSCheckInput"


class UpdateFiveSTemplateVersionRequestSerializer(serializers.Serializer):
    good_from = serializers.IntegerField(min_value=1, max_value=100, required=False)
    poor_below = serializers.IntegerField(min_value=0, max_value=99, required=False)
    photo_threshold = serializers.IntegerField(min_value=0, max_value=5, required=False)
    is_overview_photo_required = serializers.BooleanField(required=False)
    checks = FiveSCheckInputSerializer(
        many=True, required=False, help_text="The whole list, in order within each pillar (replaces the draft's)."
    )

    class Meta:
        ref_name = "UpdateFiveSTemplateVersionRequest"


class FiveSTemplateListQuerySerializer(PageNumberQuerySerializer):
    include_inactive = serializers.BooleanField(
        required=False,
        default=False,
        help_text="5S managers: also list switched-off checklists and ones without a published version.",
    )

    class Meta:
        ref_name = "FiveSTemplateListQuery"


class SetFiveSReferencePhotoRequestSerializer(serializers.Serializer):
    file = _PhotoUploadField(help_text="JPEG, PNG, WebP or HEIC photo of how the place should look, at most 15 MB.")
    caption = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")

    class Meta:
        ref_name = "SetFiveSReferencePhotoRequest"


class FiveSReferencePhotoStateSerializer(serializers.Serializer):
    """The place's current reference photo, or ``null`` when none was set."""

    reference_photo = FiveSReferencePhotoSerializer(read_only=True, allow_null=True)

    class Meta:
        ref_name = "FiveSReferencePhotoState"


__all__ = [
    "CreateFiveSTemplateRequestSerializer",
    "FiveSCheckInputSerializer",
    "FiveSReferencePhotoSerializer",
    "FiveSReferencePhotoStateSerializer",
    "FiveSTemplateDetailSerializer",
    "FiveSTemplateListQuerySerializer",
    "FiveSTemplateVersionSummarySerializer",
    "SetFiveSReferencePhotoRequestSerializer",
    "UpdateFiveSTemplateRequestSerializer",
    "UpdateFiveSTemplateVersionRequestSerializer",
    "BeginFiveSAuditRequestSerializer",
    "CreateFiveSScheduleRequestSerializer",
    "FiveSScheduleListQuerySerializer",
    "FiveSScheduleSerializer",
    "FiveSTrendPointSerializer",
    "FiveSTrendQuerySerializer",
    "UpdateFiveSScheduleRequestSerializer",
    "CompleteFiveSFixRequestSerializer",
    "FiveSFixCapabilitiesSerializer",
    "FiveSFixCommentRequestSerializer",
    "FiveSFixDetailSerializer",
    "FiveSFixEventSerializer",
    "FiveSFixListQuerySerializer",
    "FiveSFixSerializer",
    "RaiseFiveSFixRequestSerializer",
    "UpdateFiveSFixRequestSerializer",
    "CancelFiveSAuditRequestSerializer",
    "EmptyFiveSActionRequestSerializer",
    "FiveSAnswerSerializer",
    "FiveSAuditCapabilitiesSerializer",
    "FiveSAuditDetailSerializer",
    "FiveSAuditListQuerySerializer",
    "FiveSAuditSerializer",
    "FiveSBeforeAfterSerializer",
    "FiveSCheckSerializer",
    "FiveSEmbeddedAuditSerializer",
    "FiveSFixSummarySerializer",
    "FiveSMarkupShapeSerializer",
    "FiveSNamedRelationSerializer",
    "FiveSOverviewQuerySerializer",
    "FiveSOverviewRowSerializer",
    "FiveSPhotoSerializer",
    "FiveSPillarPercentSerializer",
    "FiveSPreviousAuditSerializer",
    "FiveSPublishedVersionSerializer",
    "FiveSReportSerializer",
    "FiveSSheetSerializer",
    "FiveSTargetSerializer",
    "FiveSTemplateSerializer",
    "FiveSTemplateVersionSerializer",
    "ReviewFiveSAuditRequestSerializer",
    "SaveFiveSAnswerRequestSerializer",
    "StartFiveSAuditRequestSerializer",
    "SubmitFiveSAuditRequestSerializer",
    "UpdateFiveSAuditRequestSerializer",
    "UpdateFiveSPhotoRequestSerializer",
    "UploadFiveSPhotoRequestSerializer",
    "audit_capabilities",
    "pillar_percent",
    "target_relation",
]
