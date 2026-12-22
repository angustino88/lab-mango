"""5S workplace audits: versioned checklists, audits of one room, station or bench, answers, photos and fixes.

Owner: ``core/labs/features/five_s_audit``. Design: ``docs/proposals/five-s-audit.md`` (lab-mango PR 165).
Phase 1 creates every table of phases 1 to 3 so later phases add behavior without schema churn.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel


class FiveSPillar(models.TextChoices):
    SORT = "sort", "Sort"
    SET_IN_ORDER = "set_in_order", "Set in order"
    SHINE = "shine", "Shine"
    STANDARDIZE = "standardize", "Standardize"
    SUSTAIN = "sustain", "Sustain"


PILLAR_ORDER: tuple[str, ...] = tuple(FiveSPillar.values)


class FiveSTargetKind(models.TextChoices):
    ROOM = "room", "Room"
    STATION = "station", "Station"
    BENCH = "bench", "Bench"


class FiveSTemplateVersionStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PUBLISHED = "published", "Published"
    RETIRED = "retired", "Retired"


class FiveSPhotoRule(models.TextChoices):
    NEVER = "never", "Never"
    ON_LOW = "on_low", "When the score is low"
    ALWAYS = "always", "Always"


class FiveSAutoSource(models.TextChoices):
    NONE = "none", "None"
    PLACEMENT = "placement", "Equipment placement"
    CALIBRATION = "calibration", "Calibration status"
    PREVIOUS_FIXES = "previous_fixes", "Previous fixes"
    SCHEDULE = "schedule", "Schedule"
    TREND = "trend", "Score trend"


class FiveSCadence(models.TextChoices):
    WEEKLY = "weekly", "Weekly"
    EVERY_2_WEEKS = "every_2_weeks", "Every 2 weeks"
    MONTHLY = "monthly", "Monthly"
    EVERY_2_MONTHS = "every_2_months", "Every 2 months"


class FiveSAuditStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Scheduled"
    IN_PROGRESS = "in_progress", "In progress"
    SUBMITTED = "submitted", "Submitted"
    REVIEWED = "reviewed", "Reviewed"
    CANCELLED = "cancelled", "Cancelled"


OPEN_AUDIT_STATUSES: tuple[str, ...] = (FiveSAuditStatus.SCHEDULED, FiveSAuditStatus.IN_PROGRESS)
SCORED_AUDIT_STATUSES: tuple[str, ...] = (FiveSAuditStatus.SUBMITTED, FiveSAuditStatus.REVIEWED)


class FiveSEntryMode(models.TextChoices):
    LIVE = "live", "Direct entry"
    PAPER = "paper", "Print and enter later"


class FiveSBand(models.TextChoices):
    GOOD = "good", "Good"
    NEEDS_WORK = "needs_work", "Needs work"
    POOR = "poor", "Poor"


class FiveSPhotoKind(models.TextChoices):
    OVERVIEW = "overview", "Overview"
    BEFORE = "before", "Before"
    AFTER = "after", "After"
    GENERAL = "general", "General"


class FiveSPhotoFormat(models.TextChoices):
    JPEG = "jpeg", "JPEG"
    PNG = "png", "PNG"
    WEBP = "webp", "WebP"
    HEIF = "heif", "HEIC/HEIF"


class FiveSTakenAtSource(models.TextChoices):
    EXIF = "exif", "Camera (EXIF)"
    CLIENT = "client", "File time"
    UPLOAD = "upload", "Upload time"


class FiveSScanStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    CLEAN = "clean", "Clean"
    INFECTED = "infected", "Infected"
    FAILED = "failed", "Failed"


class FiveSFixKind(models.TextChoices):
    FIX = "fix", "Fix"
    RED_TAG = "red_tag", "Red tag"


class FiveSFixStatus(models.TextChoices):
    OPEN = "open", "Open"
    DONE = "done", "Done"
    VERIFIED = "verified", "Verified"
    CANCELLED = "cancelled", "Cancelled"


class FiveSRedTagDecision(models.TextChoices):
    DISPOSE = "dispose", "Dispose"
    MOVE = "move", "Move"
    KEEP = "keep", "Keep"
    RETURN_TO_OWNER = "return_to_owner", "Return to owner"


class FiveSFixEventKind(models.TextChoices):
    RAISED = "raised", "Raised"
    UPDATED = "updated", "Updated"
    COMPLETED = "completed", "Completed"
    VERIFIED = "verified", "Verified"
    REOPENED = "reopened", "Reopened"
    CANCELLED = "cancelled", "Cancelled"


FIVE_S_AUDIT_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    FiveSAuditStatus.SCHEDULED: frozenset({FiveSAuditStatus.IN_PROGRESS, FiveSAuditStatus.CANCELLED}),
    FiveSAuditStatus.IN_PROGRESS: frozenset({FiveSAuditStatus.SUBMITTED, FiveSAuditStatus.CANCELLED}),
    FiveSAuditStatus.SUBMITTED: frozenset({FiveSAuditStatus.REVIEWED, FiveSAuditStatus.IN_PROGRESS}),
    FiveSAuditStatus.REVIEWED: frozenset(),
    FiveSAuditStatus.CANCELLED: frozenset(),
}

FIVE_S_FIX_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    FiveSFixStatus.OPEN: frozenset({FiveSFixStatus.DONE, FiveSFixStatus.CANCELLED}),
    FiveSFixStatus.DONE: frozenset({FiveSFixStatus.VERIFIED, FiveSFixStatus.OPEN}),
    FiveSFixStatus.VERIFIED: frozenset({FiveSFixStatus.OPEN}),
    FiveSFixStatus.CANCELLED: frozenset(),
}


def is_allowed_five_s_audit_transition(*, current: str, target: str) -> bool:
    """True when ``current -> target`` is allowed by the audit lifecycle (write-safety section 4)."""
    return target in FIVE_S_AUDIT_STATUS_TRANSITIONS.get(current, frozenset())


def is_allowed_five_s_fix_transition(*, current: str, target: str) -> bool:
    """True when ``current -> target`` is allowed by the fix lifecycle."""
    return target in FIVE_S_FIX_STATUS_TRANSITIONS.get(current, frozenset())


def _exactly_one_target(prefix: str) -> models.CheckConstraint:
    """Exactly one of ``target_room``, ``target_station``, ``target_bench`` is set, matching ``target_kind``."""
    return models.CheckConstraint(
        condition=(
            Q(
                target_kind=FiveSTargetKind.ROOM,
                target_room__isnull=False,
                target_station__isnull=True,
                target_bench__isnull=True,
            )
            | Q(
                target_kind=FiveSTargetKind.STATION,
                target_room__isnull=True,
                target_station__isnull=False,
                target_bench__isnull=True,
            )
            | Q(
                target_kind=FiveSTargetKind.BENCH,
                target_room__isnull=True,
                target_station__isnull=True,
                target_bench__isnull=False,
            )
        ),
        name=f"{prefix}_exactly_one_target",
    )


class FiveSTargetMixin(models.Model):
    """Target columns shared by audits and schedules: exactly one room, station or bench (decision D1)."""

    target_kind = models.CharField(max_length=16, choices=FiveSTargetKind.choices)
    target_room = models.ForeignKey(
        "labs.Room",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_targets",
    )
    target_station = models.ForeignKey(
        "labs.Station",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_targets",
    )
    target_bench = models.ForeignKey(
        "labs.Bench",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_targets",
    )

    class Meta:
        abstract = True

    @property
    def target(self) -> models.Model | None:
        """The audited room, station or bench."""
        if self.target_kind == FiveSTargetKind.ROOM:
            return self.target_room
        if self.target_kind == FiveSTargetKind.STATION:
            return self.target_station
        return self.target_bench

    @property
    def target_id(self) -> int | None:
        ids: dict[str, int | None] = {
            FiveSTargetKind.ROOM: self.target_room_id,
            FiveSTargetKind.STATION: self.target_station_id,
            FiveSTargetKind.BENCH: self.target_bench_id,
        }
        return ids.get(self.target_kind)


class FiveSTemplate(TimeStampedModel, UserStampedModel):
    """A named 5S checklist for one kind of area (for example "E/E test lab"). Its checks live in versions."""

    code = models.SlugField(max_length=64, unique=True, help_text="Stable key; the seed migration looks it up.")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    target_kinds = ArrayField(
        models.CharField(max_length=16, choices=FiveSTargetKind.choices),
        help_text="Target kinds this template may audit (room, station, bench).",
    )
    is_active = models.BooleanField(default=True, help_text="Inactive templates cannot start audits.")

    class Meta:
        app_label = "labs"
        ordering = ("name", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(target_kinds__len__gt=0),
                name="five_s_template_target_kinds_nonempty",
            ),
            models.CheckConstraint(
                condition=Q(target_kinds__contained_by=FiveSTargetKind.values),
                name="five_s_template_target_kinds_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class FiveSTemplateVersion(TimeStampedModel, UserStampedModel):
    """One version of a template. Published and retired versions are immutable (AC7)."""

    template = models.ForeignKey(FiveSTemplate, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=16,
        choices=FiveSTemplateVersionStatus.choices,
        default=FiveSTemplateVersionStatus.DRAFT,
    )
    good_from = models.PositiveSmallIntegerField(default=80, help_text="Total percent from which the band is good.")
    poor_below = models.PositiveSmallIntegerField(default=60, help_text="Total percent below which the band is poor.")
    photo_threshold = models.PositiveSmallIntegerField(
        default=2, help_text="Answers scoring at or below this need a photo when the check's rule is on_low."
    )
    require_overview_photo = models.BooleanField(default=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="published_five_s_template_versions",
    )

    class Meta:
        app_label = "labs"
        ordering = ("template_id", "-version")
        constraints = [
            models.UniqueConstraint(fields=("template", "version"), name="five_s_template_version_uniq"),
            models.UniqueConstraint(
                fields=("template",),
                condition=Q(status=FiveSTemplateVersionStatus.PUBLISHED),
                name="five_s_one_published_version",
            ),
            models.CheckConstraint(
                condition=Q(status__in=FiveSTemplateVersionStatus.values),
                name="five_s_template_version_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(good_from__lte=100) & Q(poor_below__lt=models.F("good_from")),
                name="five_s_template_version_bands_valid",
            ),
            models.CheckConstraint(condition=Q(photo_threshold__lte=5), name="five_s_template_version_threshold"),
            models.CheckConstraint(
                condition=~Q(status=FiveSTemplateVersionStatus.PUBLISHED) | Q(published_at__isnull=False),
                name="five_s_template_version_published_at",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.template} v{self.version}"


class FiveSCheck(TimeStampedModel):
    """One question in a template version; belongs to one pillar."""

    version = models.ForeignKey(FiveSTemplateVersion, on_delete=models.CASCADE, related_name="checks")
    pillar = models.CharField(max_length=16, choices=FiveSPillar.choices)
    position = models.PositiveSmallIntegerField()
    prompt = models.CharField(max_length=255)
    guidance = models.TextField(blank=True, default="", help_text="What counts as a problem; shown to auditors.")
    weight = models.PositiveSmallIntegerField(default=1)
    photo_rule = models.CharField(max_length=16, choices=FiveSPhotoRule.choices, default=FiveSPhotoRule.ON_LOW)
    is_critical = models.BooleanField(default=False)
    auto_source = models.CharField(max_length=16, choices=FiveSAutoSource.choices, default=FiveSAutoSource.NONE)

    class Meta:
        app_label = "labs"
        ordering = ("version_id", "pillar", "position")
        constraints = [
            models.UniqueConstraint(fields=("version", "pillar", "position"), name="five_s_check_position_uniq"),
            models.CheckConstraint(condition=Q(pillar__in=FiveSPillar.values), name="five_s_check_pillar_valid"),
            models.CheckConstraint(condition=Q(weight__gte=1, weight__lte=3), name="five_s_check_weight_range"),
            models.CheckConstraint(
                condition=Q(photo_rule__in=FiveSPhotoRule.values), name="five_s_check_photo_rule_valid"
            ),
            models.CheckConstraint(
                condition=Q(auto_source__in=FiveSAutoSource.values), name="five_s_check_auto_source_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_pillar_display()} {self.position}: {self.prompt}"


class FiveSSchedule(FiveSTargetMixin, TimeStampedModel, UserStampedModel):
    """Audit one target with one template on a cadence, rotating the auditor (phase 3 behavior)."""

    template = models.ForeignKey(FiveSTemplate, on_delete=models.PROTECT, related_name="schedules")
    cadence = models.CharField(max_length=16, choices=FiveSCadence.choices)
    start_date = models.DateField()
    next_due_date = models.DateField()
    lead_days = models.PositiveSmallIntegerField(default=2)
    rotation = ArrayField(models.BigIntegerField(), default=list, blank=True, help_text="Auditor user ids in order.")
    rotation_index = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    missed_count = models.PositiveIntegerField(default=0)

    class Meta:
        app_label = "labs"
        ordering = ("next_due_date", "id")
        indexes = [models.Index(fields=("is_active", "next_due_date"), name="five_s_schedule_due_idx")]
        constraints = [
            _exactly_one_target("five_s_schedule"),
            models.CheckConstraint(condition=Q(cadence__in=FiveSCadence.values), name="five_s_schedule_cadence_valid"),
            models.UniqueConstraint(
                fields=("target_room", "template"),
                condition=Q(is_active=True, target_room__isnull=False),
                name="five_s_schedule_one_active_per_room",
            ),
            models.UniqueConstraint(
                fields=("target_station", "template"),
                condition=Q(is_active=True, target_station__isnull=False),
                name="five_s_schedule_one_active_per_station",
            ),
            models.UniqueConstraint(
                fields=("target_bench", "template"),
                condition=Q(is_active=True, target_bench__isnull=False),
                name="five_s_schedule_one_active_per_bench",
            ),
        ]


class FiveSAudit(FiveSTargetMixin, TimeStampedModel, UserStampedModel):
    """One run of one published template version against one target."""

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    template_version = models.ForeignKey(FiveSTemplateVersion, on_delete=models.PROTECT, related_name="audits")
    schedule = models.ForeignKey(
        FiveSSchedule, null=True, blank=True, on_delete=models.SET_NULL, related_name="audits"
    )
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=FiveSAuditStatus.choices, default=FiveSAuditStatus.IN_PROGRESS)
    entry_mode = models.CharField(
        max_length=16,
        choices=FiveSEntryMode.choices,
        help_text="live: entered on a company device in the room; paper: printed, walked, entered later.",
    )
    conducted_date = models.DateField(null=True, blank=True, help_text="The day the auditor walked the target.")
    sheet_printed_at = models.DateTimeField(null=True, blank=True)
    auditor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="five_s_audits")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reviewed_five_s_audits",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="submitted_five_s_audits",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True, default="")
    returned_count = models.PositiveSmallIntegerField(default=0)
    review_comment = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")
    total_pct = models.PositiveSmallIntegerField(null=True, blank=True)
    pillar_pct = models.JSONField(null=True, blank=True, help_text='Per-pillar percent, e.g. {"sort": 84}.')
    band = models.CharField(max_length=16, choices=FiveSBand.choices, blank=True, default="")
    capped_by_critical = models.BooleanField(default=False)
    previous_audit = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="next_audits"
    )

    class Meta:
        app_label = "labs"
        ordering = ("-created", "-id")
        indexes = [
            models.Index(fields=("target_room", "-conducted_date"), name="five_s_audit_room_walk_idx"),
            models.Index(fields=("target_station", "-conducted_date"), name="five_s_audit_station_walk_idx"),
            models.Index(fields=("target_bench", "-conducted_date"), name="five_s_audit_bench_walk_idx"),
            models.Index(fields=("status", "entry_mode", "sheet_printed_at"), name="five_s_audit_entry_idx"),
            models.Index(fields=("status", "due_date"), name="five_s_audit_status_due_idx"),
            models.Index(fields=("auditor", "status"), name="five_s_audit_auditor_idx"),
        ]
        constraints = [
            _exactly_one_target("five_s_audit"),
            models.CheckConstraint(condition=Q(status__in=FiveSAuditStatus.values), name="five_s_audit_status_valid"),
            models.CheckConstraint(
                condition=Q(entry_mode__in=FiveSEntryMode.values), name="five_s_audit_entry_mode_valid"
            ),
            models.CheckConstraint(
                condition=Q(band="") | Q(band__in=FiveSBand.values), name="five_s_audit_band_valid"
            ),
            models.UniqueConstraint(
                fields=("target_room",),
                condition=Q(status__in=OPEN_AUDIT_STATUSES, target_room__isnull=False),
                name="five_s_audit_one_open_per_room",
            ),
            models.UniqueConstraint(
                fields=("target_station",),
                condition=Q(status__in=OPEN_AUDIT_STATUSES, target_station__isnull=False),
                name="five_s_audit_one_open_per_station",
            ),
            models.UniqueConstraint(
                fields=("target_bench",),
                condition=Q(status__in=OPEN_AUDIT_STATUSES, target_bench__isnull=False),
                name="five_s_audit_one_open_per_bench",
            ),
            models.UniqueConstraint(
                fields=("schedule", "due_date"),
                condition=Q(schedule__isnull=False),
                name="five_s_audit_schedule_due_uniq",
            ),
            models.CheckConstraint(condition=Q(returned_count__lte=1), name="five_s_audit_returned_once"),
            models.CheckConstraint(
                condition=~Q(status__in=SCORED_AUDIT_STATUSES)
                | Q(conducted_date__isnull=False, submitted_at__isnull=False, total_pct__isnull=False),
                name="five_s_audit_scored_fields",
            ),
            models.CheckConstraint(
                condition=Q(status__in=SCORED_AUDIT_STATUSES) | Q(total_pct__isnull=True, pillar_pct__isnull=True),
                name="five_s_audit_scores_only_when_scored",
            ),
            models.CheckConstraint(condition=Q(total_pct__lte=100), name="five_s_audit_total_pct_range"),
            models.CheckConstraint(
                condition=~Q(status=FiveSAuditStatus.REVIEWED) | Q(reviewed_at__isnull=False),
                name="five_s_audit_reviewed_at",
            ),
            models.CheckConstraint(
                condition=~Q(status=FiveSAuditStatus.CANCELLED) | Q(cancelled_at__isnull=False),
                name="five_s_audit_cancelled_at",
            ),
            models.CheckConstraint(
                # A scheduled audit that expires unwalked (I7) is cancelled without ever starting.
                condition=Q(status__in=(FiveSAuditStatus.SCHEDULED, FiveSAuditStatus.CANCELLED))
                | Q(started_at__isnull=False),
                name="five_s_audit_started_at",
            ),
        ]

    @property
    def code(self) -> str:
        """Short audit code printed on the sheet: the first eight hex digits of the uid."""
        return self.uid.hex[:8].upper()

    def __str__(self) -> str:
        return f"5S audit {self.code} ({self.get_status_display()})"


class FiveSAnswer(TimeStampedModel):
    """The score (0 to 5, or N/A) and remark for one check in one audit; the check is snapshotted at start."""

    audit = models.ForeignKey(FiveSAudit, on_delete=models.PROTECT, related_name="answers")
    template_check = models.ForeignKey(FiveSCheck, on_delete=models.PROTECT, related_name="answers")
    pillar = models.CharField(max_length=16, choices=FiveSPillar.choices)
    position = models.PositiveSmallIntegerField()
    prompt = models.CharField(max_length=255)
    guidance = models.TextField(blank=True, default="")
    weight = models.PositiveSmallIntegerField()
    photo_rule = models.CharField(max_length=16, choices=FiveSPhotoRule.choices)
    is_critical = models.BooleanField(default=False)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    not_applicable = models.BooleanField(default=False)
    remark = models.CharField(max_length=500, blank=True, default="")
    hint = models.CharField(max_length=255, blank=True, default="")
    hint_score = models.PositiveSmallIntegerField(null=True, blank=True)
    answered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="five_s_answers",
    )
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "labs"
        ordering = ("audit_id", "id")
        constraints = [
            models.UniqueConstraint(fields=("audit", "template_check"), name="five_s_answer_check_uniq"),
            models.CheckConstraint(condition=Q(score__lte=5), name="five_s_answer_score_range"),
            models.CheckConstraint(
                condition=~Q(not_applicable=True, score__isnull=False), name="five_s_answer_score_or_na"
            ),
            models.CheckConstraint(condition=Q(hint_score__lte=5), name="five_s_answer_hint_score_range"),
        ]

    @property
    def is_answered(self) -> bool:
        return self.not_applicable or self.score is not None

    def __str__(self) -> str:
        return f"{self.audit_id} · {self.prompt}"


class FiveSFix(TimeStampedModel, UserStampedModel):
    """A corrective action (or red tag) raised from an answer (phase 2 behavior)."""

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    audit = models.ForeignKey(FiveSAudit, on_delete=models.PROTECT, related_name="fixes")
    answer = models.ForeignKey(FiveSAnswer, on_delete=models.PROTECT, related_name="fixes")
    kind = models.CharField(max_length=16, choices=FiveSFixKind.choices, default=FiveSFixKind.FIX)
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="five_s_fixes")
    due_date = models.DateField()
    status = models.CharField(max_length=16, choices=FiveSFixStatus.choices, default=FiveSFixStatus.OPEN)
    red_tag_decision = models.CharField(max_length=16, choices=FiveSRedTagDecision.choices, blank=True, default="")
    resource_uid = models.UUIDField(null=True, blank=True, help_text="Optional inventory resource of a red tag.")
    ticket_key = models.CharField(max_length=32, blank=True, default="")
    reopened_count = models.PositiveSmallIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="completed_five_s_fixes",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="verified_five_s_fixes",
    )
    last_comment = models.TextField(blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("due_date", "id")
        indexes = [
            models.Index(fields=("owner", "status", "due_date"), name="five_s_fix_owner_idx"),
            models.Index(fields=("audit", "status"), name="five_s_fix_audit_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=FiveSFixKind.values), name="five_s_fix_kind_valid"),
            models.CheckConstraint(condition=Q(status__in=FiveSFixStatus.values), name="five_s_fix_status_valid"),
            models.CheckConstraint(
                condition=Q(red_tag_decision="")
                | Q(kind=FiveSFixKind.RED_TAG, red_tag_decision__in=FiveSRedTagDecision.values),
                name="five_s_fix_red_tag_decision",
            ),
        ]

    def __str__(self) -> str:
        return self.title


class FiveSFixEvent(models.Model):
    """Append-only log of fix transitions for the report and the fix drawer. Holds no state of its own."""

    fix = models.ForeignKey(FiveSFix, on_delete=models.PROTECT, related_name="events")
    event = models.CharField(max_length=16, choices=FiveSFixEventKind.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="five_s_fix_events",
    )
    comment = models.TextField(blank=True, default="")
    at = models.DateTimeField()

    class Meta:
        app_label = "labs"
        ordering = ("fix_id", "at", "id")
        constraints = [
            models.CheckConstraint(condition=Q(event__in=FiveSFixEventKind.values), name="five_s_fix_event_valid"),
        ]


def five_s_photo_upload_path(instance: FiveSPhoto, filename: str) -> str:
    """The storage key chosen by the upload command; the client filename is never used."""
    return instance.storage_key


class FiveSPhoto(TimeStampedModel):
    """An image on an audit, optionally evidence for an answer or the after photo of a fix.

    Only the server's re-encoded JPEG is stored (metadata, GPS included, is dropped on upload).
    ``sequence`` is the P-number the auditor writes on the paper sheet.
    """

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    audit = models.ForeignKey(FiveSAudit, on_delete=models.PROTECT, related_name="photos")
    answer = models.ForeignKey(FiveSAnswer, null=True, blank=True, on_delete=models.SET_NULL, related_name="photos")
    fix = models.ForeignKey(FiveSFix, null=True, blank=True, on_delete=models.SET_NULL, related_name="photos")
    kind = models.CharField(max_length=16, choices=FiveSPhotoKind.choices, default=FiveSPhotoKind.GENERAL)
    storage_key = models.CharField(max_length=255, unique=True)
    original_filename = models.CharField(max_length=255, blank=True, default="")
    original_format = models.CharField(max_length=8, choices=FiveSPhotoFormat.choices)
    sequence = models.PositiveSmallIntegerField(null=True, blank=True, help_text="P-number within the audit.")
    file = models.ImageField(upload_to=five_s_photo_upload_path, max_length=255)
    content_type = models.CharField(max_length=64, default="image/jpeg")
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64, help_text="SHA-256 of the stored (re-encoded) file.")
    original_sha256 = models.CharField(
        max_length=64, help_text="SHA-256 of the uploaded bytes; the same file is attached once per audit or fix."
    )
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    taken_at = models.DateTimeField()
    taken_at_source = models.CharField(max_length=8, choices=FiveSTakenAtSource.choices)
    time_mismatch = models.BooleanField(default=False)
    caption = models.CharField(max_length=255, blank=True, default="")
    markup = models.JSONField(default=list, blank=True, help_text="Shapes in 0-1 coordinates, at most 20.")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="five_s_photos")
    scan_status = models.CharField(max_length=16, choices=FiveSScanStatus.choices, default=FiveSScanStatus.CLEAN)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "labs"
        ordering = ("audit_id", "sequence", "id")
        indexes = [models.Index(fields=("audit", "deleted_at"), name="five_s_photo_audit_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=FiveSPhotoKind.values), name="five_s_photo_kind_valid"),
            models.CheckConstraint(
                condition=~Q(kind=FiveSPhotoKind.AFTER) | Q(fix__isnull=False), name="five_s_photo_after_has_fix"
            ),
            models.CheckConstraint(
                condition=Q(original_format__in=FiveSPhotoFormat.values), name="five_s_photo_format_valid"
            ),
            models.CheckConstraint(
                condition=Q(taken_at_source__in=FiveSTakenAtSource.values), name="five_s_photo_taken_source_valid"
            ),
            models.UniqueConstraint(
                fields=("audit", "sequence"),
                condition=Q(deleted_at__isnull=True, sequence__isnull=False),
                name="five_s_photo_sequence_uniq",
            ),
            models.UniqueConstraint(
                fields=("audit", "original_sha256"),
                condition=Q(deleted_at__isnull=True, fix__isnull=True),
                name="five_s_photo_original_uniq",
            ),
            models.UniqueConstraint(
                # After photos: one picture may show several fixes done, so it is unique per fix.
                fields=("fix", "original_sha256"),
                condition=Q(deleted_at__isnull=True, fix__isnull=False),
                name="five_s_photo_after_original_uniq",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.kind == FiveSPhotoKind.AFTER and self.fix_id is None:
            raise ValidationError({"kind": "An after photo must belong to a fix."})

    @property
    def p_number(self) -> str:
        return f"P{self.sequence}" if self.sequence is not None else ""

    def __str__(self) -> str:
        return f"{self.audit_id} · {self.p_number or self.uid}"


def five_s_reference_upload_path(instance: FiveSReferencePhoto, filename: str) -> str:
    """The storage key chosen by the upload command; the client filename is never used."""
    return instance.storage_key


class FiveSReferencePhoto(FiveSTargetMixin, TimeStampedModel):
    """How a room, station or bench should look, for the "layout matches its reference photo" check (phase 4).

    One current photo per target; replacing it keeps the old row (``replaced_at``) so past reports still show what
    the auditor compared against.
    """

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    storage_key = models.CharField(max_length=255, unique=True)
    file = models.ImageField(upload_to=five_s_reference_upload_path, max_length=255)
    content_type = models.CharField(max_length=64, default="image/jpeg")
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    caption = models.CharField(max_length=255, blank=True, default="")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="five_s_reference_photos"
    )
    replaced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "labs"
        ordering = ("-created", "-id")
        constraints = [
            _exactly_one_target("five_s_reference"),
            models.UniqueConstraint(
                fields=("target_room",),
                condition=Q(replaced_at__isnull=True, target_room__isnull=False),
                name="five_s_reference_one_current_per_room",
            ),
            models.UniqueConstraint(
                fields=("target_station",),
                condition=Q(replaced_at__isnull=True, target_station__isnull=False),
                name="five_s_reference_one_current_per_station",
            ),
            models.UniqueConstraint(
                fields=("target_bench",),
                condition=Q(replaced_at__isnull=True, target_bench__isnull=False),
                name="five_s_reference_one_current_per_bench",
            ),
        ]

    def __str__(self) -> str:
        return f"Reference {self.target_kind} {self.target_id}"
