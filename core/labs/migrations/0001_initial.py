"""Initial Labs schema, part 1 (ADR 010, regenerated 2026-12-02; no deployed database).

Hand-written: the pg_trgm and btree_gist extensions (first; reverse is a no-op because extensions are
database-wide).
"""

import uuid
from decimal import Decimal

import django.contrib.postgres.fields
import django.core.validators
import django.db.models.functions.comparison
import django.db.models.functions.text
import django.db.models.manager
import django.utils.timezone
import model_utils.fields
from django.db import migrations, models

import core.infrastructure.storage.uploads
import core.labs.models.finance.billing


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.RunSQL("CREATE EXTENSION IF NOT EXISTS pg_trgm;", reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL("CREATE EXTENSION IF NOT EXISTS btree_gist;", reverse_sql=migrations.RunSQL.noop),
        migrations.CreateModel(
            name="Bench",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "deleted_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("sku", models.CharField(max_length=255)),
                (
                    "name",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                ("remark", models.CharField(blank=True, default="", max_length=255)),
                (
                    "image",
                    models.ImageField(
                        blank=True,
                        null=True,
                        upload_to=core.infrastructure.storage.uploads.ResourceImageUploadPath(),
                    ),
                ),
                ("description", models.TextField(blank=True, default="")),
                (
                    "documentation_url",
                    models.URLField(blank=True, default="", max_length=500),
                ),
                (
                    "lifecycle_status",
                    models.CharField(
                        choices=[
                            ("planned", "Planned"),
                            ("in_service", "In service"),
                            ("retired", "Retired"),
                        ],
                        default="in_service",
                        max_length=32,
                    ),
                ),
                (
                    "criticality",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                (
                    "requested_power_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                (
                    "requested_load_kg",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                (
                    "requested_cooling_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                ("required_utilities", models.JSONField(blank=True, default=dict)),
                ("commissioning_date", models.DateField(blank=True, null=True)),
            ],
            options={
                "verbose_name_plural": "benches",
                "ordering": ("sku",),
            },
        ),
        migrations.CreateModel(
            name="BenchBooking",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "booking_code",
                    models.CharField(db_index=True, max_length=64, unique=True),
                ),
                ("starts_at", models.DateTimeField(db_index=True)),
                ("ends_at", models.DateTimeField(db_index=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("reserved", "Reserved"),
                            ("in_progress", "In progress"),
                            ("completed", "Completed"),
                            ("cancelled", "Cancelled"),
                            ("expired", "Expired"),
                        ],
                        db_index=True,
                        default="reserved",
                        max_length=32,
                    ),
                ),
                (
                    "approval_status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                        ],
                        db_index=True,
                        default="approved",
                        max_length=32,
                    ),
                ),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                (
                    "completed_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="When the booking was completed: when the user ended it, or its end time when the scheduled job completed it. Set exactly when the status is completed. ends_at keeps the booked end.",
                        null=True,
                    ),
                ),
                ("rejection_reason", models.TextField(blank=True, default="")),
                ("reason", models.TextField(blank=True, default="")),
                ("cancellation_reason", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("-starts_at", "-created"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="BenchBookingDecisionReceipt",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "operation",
                    models.CharField(
                        choices=[("approve", "Approve"), ("reject", "Reject")],
                        max_length=8,
                    ),
                ),
                ("key", models.CharField(max_length=36)),
                ("request_hash", models.CharField(max_length=64)),
                ("status_code", models.PositiveSmallIntegerField()),
                ("response_body", models.JSONField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="BenchBookingWriteReceipt",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "operation",
                    models.CharField(
                        choices=[
                            ("create", "Create"),
                            ("update", "Update"),
                            ("cancel", "Cancel"),
                        ],
                        max_length=8,
                    ),
                ),
                ("key", models.CharField(max_length=36)),
                ("request_hash", models.CharField(max_length=64)),
                ("status_code", models.PositiveSmallIntegerField()),
                ("response_body", models.JSONField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="BenchFavorite",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
            ],
            options={
                "verbose_name": "Bench Favorite",
                "verbose_name_plural": "Bench Favorites",
                "ordering": ("-created", "-pk"),
            },
        ),
        migrations.CreateModel(
            name="BenchGroup",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
                ("description", models.TextField(blank=True, default="")),
                ("active", models.BooleanField(db_index=True, default=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="BenchSlotNotification",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("event_id", models.UUIDField()),
                ("dedupe_key", models.CharField(max_length=64, unique=True)),
                ("channel", models.CharField(max_length=16)),
                ("kind", models.CharField(blank=True, default="", max_length=32)),
                ("state", models.CharField(default="pending", max_length=16)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("lease_token", models.UUIDField(blank=True, null=True)),
                ("lease_until", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "available_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
                ("expires_at", models.DateTimeField()),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("outcome", models.CharField(blank=True, default="", max_length=32)),
                ("snapshot", models.JSONField()),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="BenchSlotWatch",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("range_start", models.DateTimeField()),
                ("range_end", models.DateTimeField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("active", "Active"),
                            ("cancelled", "Cancelled"),
                            ("expired", "Expired"),
                            ("fulfilled", "Notified"),
                        ],
                        default="active",
                        max_length=16,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="BenchType",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
                ("description", models.TextField(blank=True, default="")),
                ("active", models.BooleanField(db_index=True, default=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="BookingNotification",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("event_id", models.UUIDField()),
                ("dedupe_key", models.CharField(max_length=64, unique=True)),
                (
                    "channel",
                    models.CharField(
                        choices=[
                            ("email", "Email"),
                            ("teams", "Teams"),
                            ("in_app", "Web"),
                        ],
                        max_length=8,
                    ),
                ),
                ("kind", models.CharField(max_length=16)),
                ("snapshot", models.JSONField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("expires_at", models.DateTimeField()),
                (
                    "available_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
                ("state", models.CharField(default="pending", max_length=12)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("lease_token", models.UUIDField(null=True)),
                ("lease_until", models.DateTimeField(null=True)),
                ("finished_at", models.DateTimeField(null=True)),
                ("outcome", models.CharField(blank=True, default="", max_length=32)),
            ],
        ),
        migrations.CreateModel(
            name="BookingOutcomeObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "resource_kind",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Optional resource category, such as equipment or bench.",
                        max_length=32,
                    ),
                ),
                (
                    "completed_count",
                    models.PositiveIntegerField(
                        default=0,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "cancelled_count",
                    models.PositiveIntegerField(
                        default=0,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "expired_count",
                    models.PositiveIntegerField(
                        default=0,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "rejected_count",
                    models.PositiveIntegerField(
                        default=0,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="BookingVolumeObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "booking_count",
                    models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Building",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=100)),
                ("address", models.CharField(blank=True, default="", max_length=255)),
            ],
            options={
                "ordering": ("city__name", "name"),
            },
        ),
        migrations.CreateModel(
            name="ChannelTargetBinding",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("valid_from", models.DateTimeField()),
                ("valid_to", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="City",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=100)),
            ],
            options={
                "verbose_name_plural": "Cities",
                "ordering": ("country__code", "name"),
            },
        ),
        migrations.CreateModel(
            name="ComputingActivity",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("offline", "Offline"),
                            ("free", "Free"),
                            ("active", "Active"),
                            ("inactive", "Inactive"),
                            ("maintaining", "Maintaining"),
                        ],
                        db_index=True,
                        default="offline",
                        max_length=16,
                    ),
                ),
                (
                    "remote_user",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "remote_user_display_name",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "remote_computer",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                ("remote_ip", models.GenericIPAddressField(blank=True, null=True)),
                (
                    "booking_code",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                ("last_agent_report_at", models.DateTimeField(blank=True, null=True)),
                ("offline_at", models.DateTimeField(blank=True, null=True)),
                ("inactive_at", models.DateTimeField(blank=True, null=True)),
                ("inactive_reminder_count", models.PositiveIntegerField(default=0)),
            ],
            options={
                "verbose_name_plural": "computing activities",
            },
        ),
        migrations.CreateModel(
            name="Equipment",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "deleted_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("sku", models.CharField(max_length=255)),
                (
                    "name",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                ("remark", models.CharField(blank=True, default="", max_length=255)),
                (
                    "image",
                    models.ImageField(
                        blank=True,
                        null=True,
                        upload_to=core.infrastructure.storage.uploads.ResourceImageUploadPath(),
                    ),
                ),
                (
                    "serial_number",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "firmware_version",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Firmware currently installed on this unit.",
                        max_length=255,
                    ),
                ),
                (
                    "log_label",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Label that already existed on the asset before it was registered.",
                        max_length=255,
                        verbose_name="previous / legacy label",
                    ),
                ),
                ("details", models.TextField(blank=True, default="")),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "lifecycle_state",
                    models.CharField(
                        choices=[
                            ("planned", "Planned"),
                            ("in_service", "In service"),
                            ("transferred_out", "Transferred out"),
                            ("retired", "Retired"),
                            ("lost", "Lost"),
                        ],
                        db_index=True,
                        default="in_service",
                        help_text="Changed only by the change_lifecycle command; history is in EquipmentEvent.",
                        max_length=32,
                    ),
                ),
                (
                    "replacement_date",
                    models.DateField(
                        blank=True,
                        help_text="Planned date when the equipment should be replaced.",
                        null=True,
                    ),
                ),
                ("warranty_until", models.DateField(blank=True, null=True)),
                (
                    "power_draw_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Nameplate power consumption in watts.",
                        null=True,
                    ),
                ),
                (
                    "weight_kg",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        max_digits=8,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "calibration_required",
                    models.BooleanField(
                        default=False,
                        help_text="History and due dates are kept as ResourceServiceRecord (kind=calibration).",
                    ),
                ),
                (
                    "mac_address",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=17,
                        validators=[
                            django.core.validators.RegexValidator(
                                message="Enter a MAC address like AA:BB:CC:DD:EE:FF.",
                                regex="^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$",
                            )
                        ],
                    ),
                ),
                (
                    "channels",
                    models.PositiveSmallIntegerField(blank=True, help_text="Output channels (power).", null=True),
                ),
                (
                    "power_rating",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Output capacity in watts (power).",
                        null=True,
                    ),
                ),
                (
                    "dimensions",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Keys length_mm, width_mm, height_mm (mechanical, furniture).",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "equipment",
            },
        ),
        migrations.CreateModel(
            name="Country",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("code", models.CharField(max_length=10, unique=True)),
                ("name", models.CharField(max_length=100)),
            ],
            options={
                "verbose_name_plural": "Countries",
            },
        ),
        migrations.CreateModel(
            name="Department",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
                ("description", models.TextField(blank=True, default="")),
                ("active", models.BooleanField(db_index=True, default=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="DeviceConnection",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("collector_key", models.CharField(max_length=32)),
                ("observation_key", models.CharField(max_length=255)),
                ("generation_key", models.UUIDField()),
                ("name", models.CharField(blank=True, max_length=255)),
                ("serial_number", models.CharField(blank=True, max_length=255)),
                (
                    "hardware_ids",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text="Reported hardware IDs, [{kind, value}]; matched to EquipmentHardwareId.",
                    ),
                ),
                ("interface_name", models.CharField(max_length=255)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("connected", "Connected"),
                            ("disconnected", "Disconnected"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "match_status",
                    models.CharField(
                        choices=[
                            ("matched", "Matched"),
                            ("unmatched", "Unmatched"),
                            ("ambiguous", "Ambiguous"),
                            ("interface_mismatch", "Interface mismatch"),
                        ],
                        max_length=24,
                    ),
                ),
                ("observed_at", models.DateTimeField()),
                ("received_at", models.DateTimeField()),
                ("first_seen_at", models.DateTimeField()),
                ("sequence", models.PositiveBigIntegerField()),
            ],
            options={
                "ordering": ("collector_key", "observation_key", "pk"),
            },
        ),
        migrations.CreateModel(
            name="DeviceObservationBatch",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("generation_key", models.UUIDField()),
                ("batch_key", models.UUIDField()),
                ("collector_key", models.CharField(max_length=32)),
                ("sequence", models.PositiveBigIntegerField()),
                ("content_hash", models.CharField(max_length=64)),
                ("is_applied", models.BooleanField(default=False)),
                ("received_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="DeviceObservationCursor",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("collector_key", models.CharField(max_length=32)),
                ("generation_key", models.UUIDField()),
                ("sequence", models.PositiveBigIntegerField()),
                ("is_current", models.BooleanField(default=False)),
                ("last_collected_at", models.DateTimeField()),
                ("last_received_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="DeviceProfile",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "key",
                    models.SlugField(help_text="Model code, e.g. chint_ddsu666.", max_length=64),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                (
                    "protocol",
                    models.CharField(choices=[("modbus", "Modbus")], max_length=16),
                ),
                (
                    "manufacturer",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                ("model", models.CharField(blank=True, default="", max_length=120)),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Draft"), ("approved", "Approved")],
                        default="draft",
                        max_length=16,
                    ),
                ),
                (
                    "read_map",
                    models.JSONField(
                        default=dict,
                        help_text="Per metric key, protocol-specific read instructions (validated per protocol).",
                    ),
                ),
                (
                    "comm_defaults",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Informational defaults, e.g. serial settings from the manual.",
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "ordering": ("key", "-version"),
            },
        ),
        migrations.CreateModel(
            name="DisplayResolution",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "resolution",
                    models.CharField(
                        help_text="Label shown in the select, e.g. QHD.",
                        max_length=255,
                        unique=True,
                    ),
                ),
                ("width_px", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("height_px", models.PositiveSmallIntegerField(blank=True, null=True)),
            ],
            options={
                "ordering": ("resolution",),
            },
        ),
        migrations.CreateModel(
            name="DisplaySize",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "size",
                    models.CharField(
                        help_text='Label shown in the select, e.g. 27".',
                        max_length=255,
                        unique=True,
                    ),
                ),
                (
                    "diagonal_in",
                    models.DecimalField(
                        blank=True,
                        decimal_places=1,
                        help_text="Diagonal in inches.",
                        max_digits=4,
                        null=True,
                        unique=True,
                    ),
                ),
            ],
            options={
                "ordering": ("size",),
            },
        ),
        migrations.CreateModel(
            name="EquipmentAssignment",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "location_note",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Required when no bench, station or room is set; otherwise an optional detail such as a shelf.",
                        max_length=255,
                    ),
                ),
                ("role", models.CharField(default="default", max_length=64)),
                (
                    "position",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Display order of this equipment assignment within the bench; lower values appear first.",
                    ),
                ),
                ("monitor", models.BooleanField(default=False)),
                ("rack_unit", models.PositiveSmallIntegerField(blank=True, null=True)),
                (
                    "rack_unit_height",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                (
                    "rack_face",
                    models.CharField(
                        blank=True,
                        choices=[("front", "Front"), ("rear", "Rear")],
                        default="",
                        max_length=8,
                    ),
                ),
                ("assigned_at", models.DateTimeField()),
                ("unassigned_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "base_manager_name": "all_placements",
                "default_manager_name": "objects",
            },
            managers=[
                ("objects", django.db.models.manager.Manager()),
                ("all_placements", django.db.models.manager.Manager()),
            ],
        ),
        migrations.CreateModel(
            name="EquipmentBooking",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "booking_code",
                    models.CharField(db_index=True, max_length=64, unique=True),
                ),
                ("starts_at", models.DateTimeField(db_index=True)),
                ("ends_at", models.DateTimeField(db_index=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("reserved", "Reserved"),
                            ("in_progress", "In progress"),
                            ("completed", "Completed"),
                            ("cancelled", "Cancelled"),
                            ("expired", "Expired"),
                        ],
                        db_index=True,
                        default="reserved",
                        max_length=32,
                    ),
                ),
                (
                    "approval_status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                        ],
                        db_index=True,
                        default="approved",
                        max_length=32,
                    ),
                ),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                (
                    "completed_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="When the booking was completed: when the user ended it, or its end time when the scheduled job completed it. Set exactly when the status is completed. ends_at keeps the booked end.",
                        null=True,
                    ),
                ),
                ("rejection_reason", models.TextField(blank=True, default="")),
                ("reason", models.TextField(blank=True, default="")),
                ("cancellation_reason", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("-starts_at", "-created"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="EquipmentCategory",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("active", models.BooleanField(db_index=True, default=True)),
                ("name", models.CharField(max_length=120)),
                (
                    "key",
                    models.SlugField(
                        blank=True,
                        help_text="Stable code used by the code base (e.g. 'computing'). Filled from the name when empty. Renaming the category never changes it.",
                        max_length=32,
                        null=True,
                        unique=True,
                    ),
                ),
                ("definition", models.TextField()),
                (
                    "bookable",
                    models.BooleanField(default=True, help_text="Units can be lent and reserved."),
                ),
                (
                    "placeable_on_bench",
                    models.BooleanField(default=True, help_text="Units can be assigned to a bench."),
                ),
                (
                    "calibratable",
                    models.BooleanField(default=True, help_text="Units may require calibration."),
                ),
                (
                    "monitored",
                    models.BooleanField(
                        default=False,
                        help_text="Units carry computing columns and may run the monitoring agent (ComputingProfile).",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "equipment categories",
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="EquipmentEvent",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "axis",
                    models.CharField(choices=[("lifecycle", "Lifecycle")], max_length=16),
                ),
                (
                    "from_value",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Empty for the initial state.",
                        max_length=32,
                    ),
                ),
                ("to_value", models.CharField(max_length=32)),
                ("reason", models.CharField(blank=True, default="", max_length=500)),
                (
                    "details",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Structured facts, e.g. receiving_organisation and transfer_date.",
                    ),
                ),
                (
                    "occurred_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
            ],
            options={
                "ordering": ("occurred_at", "id"),
            },
        ),
        migrations.CreateModel(
            name="EquipmentHardwareId",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("pnp_id", "PnP device ID"),
                            ("vector_device", "Vector device name"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "value",
                    models.CharField(
                        help_text="Normalised: upper case, backslash separators.",
                        max_length=512,
                    ),
                ),
            ],
            options={
                "ordering": ("equipment_id", "kind", "value"),
            },
        ),
        migrations.CreateModel(
            name="EquipmentInterface",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="EquipmentKind",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("active", models.BooleanField(db_index=True, default=True)),
                ("name", models.CharField(max_length=120)),
            ],
            options={
                "ordering": ("category__name", "name"),
            },
        ),
        migrations.CreateModel(
            name="EquipmentLoan",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("handed_over_at", models.DateTimeField()),
                ("due_at", models.DateTimeField()),
                ("returned_at", models.DateTimeField(blank=True, null=True)),
                (
                    "condition_out",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "condition_in",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "close_reason",
                    models.CharField(
                        blank=True,
                        choices=[("returned", "Returned"), ("lost", "Lost")],
                        max_length=16,
                        null=True,
                    ),
                ),
            ],
            options={
                "ordering": ("-handed_over_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="EquipmentLoanBatch",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "borrower_name",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "borrower_contact",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Email or phone of a borrower without an account.",
                        max_length=255,
                    ),
                ),
                ("purpose", models.CharField(blank=True, default="", max_length=2000)),
                (
                    "idempotency_key",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                (
                    "request_hash",
                    models.CharField(blank=True, default="", max_length=64),
                ),
            ],
            options={
                "ordering": ("-created", "-id"),
            },
        ),
        migrations.CreateModel(
            name="EquipmentLoanReminder",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("slot", models.PositiveSmallIntegerField()),
                ("recipient_email", models.EmailField(max_length=254)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("expires_at", models.DateTimeField()),
                (
                    "available_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
                ("state", models.CharField(default="pending", max_length=12)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("lease_token", models.UUIDField(blank=True, null=True)),
                ("lease_until", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("outcome", models.CharField(blank=True, default="", max_length=32)),
            ],
            options={
                "ordering": ("batch", "slot"),
            },
        ),
        migrations.CreateModel(
            name="EquipmentManufacturer",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("active", models.BooleanField(db_index=True, default=True)),
                ("name", models.CharField(max_length=120)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="EquipmentProductModel",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("active", models.BooleanField(db_index=True, default=True)),
                ("name", models.CharField(max_length=120)),
                (
                    "default_power_draw_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Copied to new assets of this model when empty.",
                        null=True,
                    ),
                ),
                (
                    "default_weight_kg",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        help_text="Copied to new assets of this model when empty.",
                        max_digits=8,
                        null=True,
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="EquipmentType",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("active", models.BooleanField(db_index=True, default=True)),
                ("name", models.CharField(max_length=120)),
            ],
            options={
                "ordering": ("kind__category__name", "kind__name", "name"),
            },
        ),
        migrations.CreateModel(
            name="ExpectedDevice",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("notify_on_disconnect", models.BooleanField(default=False)),
            ],
            options={
                "ordering": ("computing_id", "equipment_id"),
            },
        ),
        migrations.CreateModel(
            name="Expense",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("resource_id", models.PositiveBigIntegerField()),
                ("name", models.CharField(max_length=255)),
                (
                    "expense_type",
                    models.CharField(
                        choices=[
                            ("rent", "Rent"),
                            ("utilities", "Utilities"),
                            ("maintenance", "Maintenance"),
                            ("calibration", "Calibration"),
                            ("repair", "Repair"),
                            ("service_contract", "Service contract"),
                            ("license_fee", "License fee"),
                            ("insurance", "Insurance"),
                            ("other", "Other"),
                        ],
                        max_length=20,
                    ),
                ),
                ("supplier", models.CharField(blank=True, default="", max_length=255)),
                ("reference", models.CharField(blank=True, default="", max_length=255)),
                (
                    "amount",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                (
                    "currency",
                    models.CharField(
                        default=core.labs.models.finance.billing.default_currency,
                        max_length=3,
                        validators=[core.labs.models.finance.billing.validate_currency_code],
                    ),
                ),
                (
                    "billing_period",
                    models.CharField(
                        choices=[
                            ("one_time", "One-time"),
                            ("monthly", "Monthly"),
                            ("quarterly", "Quarterly"),
                            ("annual", "Annual"),
                        ],
                        default="one_time",
                        max_length=20,
                    ),
                ),
                ("valid_from", models.DateField()),
                ("valid_until", models.DateField(blank=True, null=True)),
                ("notes", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("-valid_from", "-id"),
            },
        ),
        migrations.CreateModel(
            name="ExpensePayment",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "transaction_type",
                    models.CharField(
                        choices=[("payment", "Payment"), ("refund", "Refund")],
                        default="payment",
                        max_length=10,
                    ),
                ),
                (
                    "amount",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                ("paid_at", models.DateField()),
                ("reference", models.CharField(blank=True, default="", max_length=255)),
                ("notes", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("-paid_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="GatewayScopeBinding",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "gateway_kind",
                    models.CharField(
                        choices=[
                            ("room_host", "Room gateway"),
                            ("station_pc", "Station gateway"),
                            ("equipment_agent", "Equipment self-reporting agent"),
                        ],
                        max_length=32,
                    ),
                ),
                ("valid_from", models.DateTimeField()),
                ("valid_to", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="GoodsReceipt",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "sequence",
                    models.PositiveIntegerField(help_text="Receipt number within the requisition (1, 2, ...)."),
                ),
                (
                    "received_at",
                    models.DateTimeField(help_text="When the goods physically arrived."),
                ),
                (
                    "received_by_name",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Person who physically took delivery, if not the recording user.",
                        max_length=255,
                    ),
                ),
                ("carrier", models.CharField(blank=True, default="", max_length=255)),
                (
                    "delivery_note_number",
                    models.CharField(blank=True, default="", max_length=100),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("recorded_at", models.DateTimeField(auto_now_add=True)),
                ("voided_at", models.DateTimeField(blank=True, null=True)),
                ("void_reason", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("requisition", "sequence"),
            },
        ),
        migrations.CreateModel(
            name="GoodsReceiptLine",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("quantity_accepted", models.PositiveIntegerField(default=0)),
                ("quantity_rejected", models.PositiveIntegerField(default=0)),
                ("serial_numbers", models.JSONField(blank=True, default=list)),
                ("condition_notes", models.TextField(blank=True, default="")),
                (
                    "discrepancy",
                    models.CharField(
                        choices=[
                            ("none", "As ordered"),
                            ("substitute", "Substitute (different brand/model)"),
                            ("spec_mismatch", "Specification differs"),
                            ("damaged", "Damaged"),
                            ("wrong_item", "Wrong item"),
                            ("over_delivery", "Delivered more than ordered"),
                            ("other", "Other deviation"),
                        ],
                        default="none",
                        max_length=20,
                    ),
                ),
                (
                    "received_description",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="What actually arrived (brand, model, specification) when it differs from the ordered line.",
                        max_length=255,
                    ),
                ),
            ],
            options={
                "ordering": ("receipt", "id"),
            },
        ),
        migrations.CreateModel(
            name="Group",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
                ("description", models.TextField(blank=True, default="")),
                ("active", models.BooleanField(db_index=True, default=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="LaboratoryAvailabilityObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "laboratory_identifier",
                    models.CharField(
                        help_text="Stable identifier supplied by the laboratory operations system.",
                        max_length=255,
                    ),
                ),
                (
                    "available_seconds",
                    models.PositiveBigIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
                (
                    "unavailable_seconds",
                    models.PositiveBigIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LaboratoryVisitEvent",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "occurred_at",
                    models.DateTimeField(help_text="Time at which the operational event occurred."),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "external_reference",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Optional idempotency key from the source system.",
                        max_length=255,
                    ),
                ),
                (
                    "facility_identifier",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Stable identifier supplied by the laboratory access system.",
                        max_length=255,
                    ),
                ),
            ],
            options={
                "ordering": ("-occurred_at", "-id"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LabProject",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "project_name",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                (
                    "code",
                    models.CharField(
                        blank=True,
                        help_text="Short unique project code, e.g. a cost-center number.",
                        max_length=50,
                        null=True,
                        unique=True,
                    ),
                ),
                ("starts_on", models.DateField(blank=True, null=True)),
                ("ends_on", models.DateField(blank=True, null=True)),
                ("active", models.BooleanField(db_index=True, default=True)),
            ],
            options={
                "ordering": ("project_name",),
            },
        ),
        migrations.CreateModel(
            name="LabSessionLog",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("agent_id", models.CharField(max_length=128)),
                (
                    "agent_version",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                ("event_id", models.UUIDField()),
                (
                    "reported_at",
                    models.DateTimeField(help_text="Timestamp at which the agent emitted the report."),
                ),
                ("login_time", models.DateTimeField(blank=True, null=True)),
                ("logout_time", models.DateTimeField(blank=True, null=True)),
                ("host_name", models.CharField(blank=True, max_length=255, null=True)),
                (
                    "remote_host",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                (
                    "remote_user",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                (
                    "remote_user_display_name",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                ("remote_ip", models.GenericIPAddressField(blank=True, null=True)),
                (
                    "booking_code",
                    models.CharField(blank=True, max_length=255, null=True),
                ),
                ("active_duration_seconds", models.FloatField(blank=True, null=True)),
                (
                    "access_type",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("booked", "Booked"),
                            ("ad_hoc", "Ad hoc (no booking)"),
                            ("unverified_booking", "Booking not verified"),
                        ],
                        help_text="How the user got access. Null only on rows stored before access types existed.",
                        max_length=32,
                        null=True,
                    ),
                ),
            ],
            options={
                "verbose_name": "Lab session log",
                "verbose_name_plural": "Lab session logs",
                "ordering": ("-login_time", "-created"),
            },
        ),
        migrations.CreateModel(
            name="License",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "deleted_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("sku", models.CharField(max_length=255)),
                (
                    "name",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                ("remark", models.CharField(blank=True, default="", max_length=255)),
                (
                    "image",
                    models.ImageField(
                        blank=True,
                        null=True,
                        upload_to=core.infrastructure.storage.uploads.ResourceImageUploadPath(),
                    ),
                ),
                (
                    "max_version",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "serial_number",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Vendor's license serial or ID (for example the Vector license ID). Not secret; agents match the licenses they find to this value.",
                        max_length=255,
                    ),
                ),
                (
                    "identifier",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="License key (activation key). Secret: never log or export it.",
                        max_length=255,
                    ),
                ),
                ("expiry_date", models.DateTimeField(blank=True, null=True)),
                (
                    "seats",
                    models.PositiveSmallIntegerField(
                        default=1,
                        help_text="How many assets may use the license at the same time.",
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="LicenseAlert",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[("expiry", "Expiry"), ("missing", "Missing")],
                        max_length=16,
                    ),
                ),
                ("key", models.CharField(max_length=64)),
                ("sent_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name="LicenseAssignment",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "assigned_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
                ("unassigned_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="LicenseCategory",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255)),
            ],
            options={
                "verbose_name_plural": "License categories",
                "ordering": ("name",),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LicenseCheck",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "key",
                    models.CharField(
                        max_length=32,
                        unique=True,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[a-z][a-z0-9_-]{0,31}$",
                                "Use a lowercase slug of at most 32 characters.",
                            )
                        ],
                    ),
                ),
                ("name", models.CharField(max_length=128)),
                ("vendor", models.CharField(blank=True, default="", max_length=128)),
                (
                    "probe",
                    models.JSONField(help_text="Probe of the closed catalog: command, file or registry."),
                ),
                (
                    "extract",
                    models.JSONField(help_text="Declarative mapping from the probe output to license fields."),
                ),
                (
                    "carrier",
                    models.JSONField(
                        help_text="What holds the licenses: computer, device, dongle, server, equipment, mapped."
                    ),
                ),
                (
                    "interval_minutes",
                    models.PositiveIntegerField(
                        default=360,
                        validators=[django.core.validators.MinValueValidator(15)],
                    ),
                ),
                ("is_enabled", models.BooleanField(default=True)),
                (
                    "is_lab_wide",
                    models.BooleanField(default=False, help_text="Runs on every computer with an agent."),
                ),
                ("revision", models.PositiveIntegerField(default=1)),
                (
                    "preset_key",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Preset it was created from.",
                        max_length=32,
                    ),
                ),
            ],
            options={
                "ordering": ("name", "pk"),
            },
        ),
        migrations.CreateModel(
            name="LicenseCheckRun",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("agent_uid", models.UUIDField()),
                ("idempotency_key", models.UUIDField()),
                ("content_hash", models.CharField(max_length=64)),
                ("revision", models.PositiveIntegerField()),
                ("sequence", models.PositiveBigIntegerField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("ok", "OK"),
                            ("not_installed", "Not installed"),
                            ("failed", "Failed"),
                            ("rejected", "Rejected by the agent"),
                        ],
                        max_length=16,
                    ),
                ),
                ("error_code", models.CharField(blank=True, default="", max_length=64)),
                (
                    "error_message",
                    models.CharField(blank=True, default="", max_length=512),
                ),
                ("started_at", models.DateTimeField()),
                ("duration_ms", models.PositiveIntegerField(default=0)),
                ("license_count", models.PositiveIntegerField(default=0)),
                (
                    "is_applied",
                    models.BooleanField(
                        default=False,
                        help_text="False for stale or outdated-revision runs.",
                    ),
                ),
                ("received_at", models.DateTimeField()),
            ],
            options={
                "ordering": ("-received_at", "-pk"),
            },
        ),
        migrations.CreateModel(
            name="LicenseCheckTarget",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="LicenseObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("observation_key", models.CharField(max_length=255)),
                ("vendor", models.CharField(blank=True, default="", max_length=128)),
                (
                    "product_code",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                ("product_name", models.CharField(max_length=255)),
                (
                    "license_serial",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                ("carrier_type", models.CharField(max_length=16)),
                (
                    "carrier_hardware_kind",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                (
                    "carrier_hardware_value",
                    models.CharField(blank=True, default="", max_length=512),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("matched", "Matched"),
                            ("unregistered", "Not in inventory"),
                            ("ambiguous", "Several licenses match"),
                            ("carrier_unlinked", "Carrier not linked"),
                            ("carrier_not_at_computer", "Carrier not at this computer"),
                            ("carrier_mismatch", "Assigned elsewhere"),
                            ("unassigned", "Not assigned"),
                        ],
                        max_length=32,
                    ),
                ),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
                ("final_expires_at", models.DateTimeField(blank=True, null=True)),
                (
                    "max_version",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                ("is_reactivatable", models.BooleanField(default=False)),
                ("first_seen_at", models.DateTimeField()),
                ("last_seen_at", models.DateTimeField()),
                ("removed_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "ordering": ("computing_id", "product_name", "pk"),
            },
        ),
        migrations.CreateModel(
            name="LicenseProduct",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255)),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LicenseRestriction",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255)),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LicenseStatusRecord",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("available", "Available"),
                            ("assigned", "Assigned"),
                            ("expired", "Expired"),
                            ("revoked", "Revoked"),
                            ("suspended", "Suspended"),
                        ],
                        max_length=255,
                    ),
                ),
            ],
            options={
                "ordering": ("-created", "-id"),
            },
        ),
        migrations.CreateModel(
            name="LicenseType",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255)),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="LicenseVendor",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255)),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Material",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="MetricDefinition",
            fields=[
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "key",
                    models.SlugField(
                        help_text="Stable code, e.g. temperature_c.",
                        max_length=64,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("name", models.CharField(max_length=120)),
                (
                    "unit",
                    models.CharField(help_text="Display unit, e.g. °C, %, W.", max_length=32),
                ),
                (
                    "value_min",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
                (
                    "value_max",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[("gauge", "Gauge"), ("counter", "Counter")],
                        default="gauge",
                        max_length=16,
                    ),
                ),
                (
                    "aggregation",
                    models.CharField(
                        choices=[
                            ("mean", "Mean"),
                            ("min", "Minimum"),
                            ("max", "Maximum"),
                            ("last", "Last value"),
                            ("delta", "Delta (counters)"),
                        ],
                        default="mean",
                        max_length=16,
                    ),
                ),
                (
                    "combine",
                    models.CharField(
                        choices=[
                            ("sum", "Sum"),
                            ("mean", "Mean"),
                            ("max", "Maximum"),
                            ("min", "Minimum"),
                        ],
                        default="mean",
                        help_text="How several channels of this metric on one target form the target's value (power: sum).",
                        max_length=8,
                    ),
                ),
                ("decimals", models.PositiveSmallIntegerField(default=2)),
                ("is_active", models.BooleanField(default=True)),
            ],
            options={
                "ordering": ("key",),
            },
        ),
        migrations.CreateModel(
            name="TelemetryChannel",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("label", models.CharField(blank=True, default="", max_length=120)),
                ("is_enabled", models.BooleanField(default=True)),
            ],
        ),
        migrations.CreateModel(
            name="TelemetryDevice",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "role",
                    models.CharField(
                        choices=[("gateway", "Gateway"), ("source", "Source")],
                        max_length=16,
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("room_host", "Room gateway"),
                            ("station_pc", "Station gateway"),
                            ("equipment_agent", "Equipment self-reporting agent"),
                            ("modbus_tcp", "Modbus TCP endpoint"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "device_uid",
                    models.CharField(
                        help_text="Source: normalized MAC or serial. Gateway: its agent_uid.",
                        max_length=64,
                        unique=True,
                    ),
                ),
                (
                    "manufacturer",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                ("model", models.CharField(blank=True, default="", max_length=120)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("discovered", "Discovered"),
                            ("claimed", "Claimed"),
                            ("retired", "Retired"),
                        ],
                        default="discovered",
                        max_length=16,
                    ),
                ),
                (
                    "last_seen_address",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Informational address from the latest discovery report.",
                        max_length=255,
                    ),
                ),
                (
                    "config_version",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Gateways: bumped on any change to its config.",
                    ),
                ),
                (
                    "config_version_applied",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Gateways: last config version the gateway reported using.",
                        null=True,
                    ),
                ),
                ("first_seen_at", models.DateTimeField(blank=True, null=True)),
                ("last_seen_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="MonitoringEvent",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("agent_id", models.CharField(max_length=128)),
                (
                    "agent_version",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                ("event_id", models.UUIDField()),
                (
                    "reported_at",
                    models.DateTimeField(help_text="Timestamp at which the agent emitted the report."),
                ),
                ("occurred_at", models.DateTimeField()),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("heartbeat", "Heartbeat"),
                            ("device_inserted", "Device inserted"),
                            ("device_removed", "Device removed"),
                            ("device_changed", "Device changed"),
                            ("device_status_changed", "Device status changed"),
                            ("inventory_snapshot", "Inventory snapshot"),
                            ("metric_reported", "Metric reported"),
                            ("alert_raised", "Alert raised"),
                            ("alert_resolved", "Alert resolved"),
                            ("custom", "Custom"),
                        ],
                        max_length=64,
                    ),
                ),
                (
                    "action_name",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                (
                    "subject_type",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                (
                    "subject_id",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "subject_name",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                ("payload", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "ordering": ("-occurred_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="NetworkingProtocol",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=25, unique=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="ProductModelSpecification",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("value", models.CharField(max_length=255)),
                (
                    "value_number",
                    models.GeneratedField(
                        db_persist=True,
                        expression=models.Case(
                            models.When(
                                models.Q(
                                    (
                                        "value__regex",
                                        "^\\s*[-+]?[0-9]{1,24}([.,][0-9]+)?\\s*$",
                                    )
                                ),
                                then=django.db.models.functions.comparison.Cast(
                                    django.db.models.functions.text.Trim(
                                        django.db.models.functions.text.Replace(
                                            "value",
                                            models.Value(","),
                                            models.Value("."),
                                        )
                                    ),
                                    models.DecimalField(decimal_places=12, max_digits=38),
                                ),
                            ),
                            default=None,
                        ),
                        help_text="value as a number when it is a plain decimal, else empty. Kept by PostgreSQL; used to compare number specifications.",
                        output_field=models.DecimalField(decimal_places=12, max_digits=38, null=True),
                    ),
                ),
            ],
            options={
                "ordering": ("product_model", "definition__name"),
            },
        ),
        migrations.CreateModel(
            name="ProjectUsageObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "project_identifier",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Stable external project identifier retained after project removal.",
                        max_length=255,
                    ),
                ),
                (
                    "booking_count",
                    models.PositiveIntegerField(
                        default=0,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "booked_seconds",
                    models.PositiveBigIntegerField(
                        default=0,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Requisition",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "supplier",
                    models.CharField(
                        blank=True,
                        help_text="Suggested supplier in the request; the vendor the company bought from once known.",
                        max_length=255,
                    ),
                ),
                (
                    "purchase_order_number",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="PO number issued by the company to the vendor.",
                        max_length=100,
                    ),
                ),
                (
                    "company_request_number",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Reference of this request in the company procurement system (PR / ticket number).",
                        max_length=100,
                    ),
                ),
                (
                    "sourcing_channel",
                    models.CharField(
                        choices=[
                            ("company_procurement", "Company procurement"),
                            ("direct_purchase", "Direct purchase by the lab"),
                            ("donation", "Donation / sponsorship"),
                            ("internal_transfer", "Internal transfer"),
                            ("loan", "Loan / rental"),
                        ],
                        default="company_procurement",
                        help_text="How the goods reach the lab; fixed once the request leaves draft.",
                        max_length=32,
                    ),
                ),
                (
                    "loan_return_date",
                    models.DateField(
                        blank=True,
                        help_text="Loan channel: date the equipment must be returned to the lender.",
                        null=True,
                    ),
                ),
                (
                    "needed_by_date",
                    models.DateField(blank=True, help_text="Date the lab needs the goods.", null=True),
                ),
                (
                    "submitted_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="When the request was sent to the company.",
                        null=True,
                    ),
                ),
                ("request_date", models.DateField()),
                (
                    "currency",
                    models.CharField(
                        default=core.labs.models.finance.billing.default_currency,
                        help_text="ISO 4217 currency code.",
                        max_length=3,
                        validators=[core.labs.models.finance.billing.validate_currency_code],
                    ),
                ),
                (
                    "total_amount",
                    models.DecimalField(
                        decimal_places=2,
                        help_text="Agreed total requisition amount.",
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.00"))],
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("submitted", "Sent to company"),
                            ("ordered", "Ordered by company"),
                            ("received", "Received"),
                            ("cancelled", "Cancelled"),
                        ],
                        default="draft",
                        max_length=20,
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("version", models.PositiveIntegerField(default=1)),
            ],
            options={
                "ordering": ("-request_date", "-id"),
            },
        ),
        migrations.CreateModel(
            name="RequisitionAuditEvent",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("item_id", models.PositiveBigIntegerField(blank=True, null=True)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("create", "Create"),
                            ("update", "Update"),
                            ("delete", "Delete"),
                            ("transition", "Status transition"),
                            ("receive", "Goods received"),
                            ("attach", "Document attached"),
                            ("void", "Voided"),
                            ("reprice", "Price revision"),
                            ("allocate", "Resource allocated"),
                            ("transaction", "Payment or refund"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "entity_type",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                ("entity_id", models.PositiveBigIntegerField(blank=True, null=True)),
                (
                    "actor_ref",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Immutable actor label captured at the time of the event (survives account removal).",
                        max_length=255,
                    ),
                ),
                (
                    "credential_ref",
                    models.CharField(blank=True, max_length=128, null=True),
                ),
                ("request_id", models.CharField(max_length=128)),
                ("reason", models.TextField(blank=True, default="")),
                ("before", models.JSONField(blank=True, null=True)),
                ("after", models.JSONField(blank=True, null=True)),
                (
                    "occurred_at",
                    models.DateTimeField(default=django.utils.timezone.now, editable=False),
                ),
                ("prev_hash", models.CharField(blank=True, default="", max_length=64)),
                ("event_hash", models.CharField(max_length=64)),
            ],
            options={
                "ordering": ("occurred_at", "id"),
            },
        ),
        migrations.CreateModel(
            name="RequisitionDocument",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "document_type",
                    models.CharField(
                        choices=[
                            ("quotation", "Quotation"),
                            ("purchase_order", "Requisition order"),
                            ("order_confirmation", "Order confirmation"),
                            ("contract", "Contract"),
                            ("packing_list", "Packing list"),
                            ("delivery_note", "Delivery note"),
                            ("goods_receipt", "Signed goods receipt"),
                            ("handover_record", "Handover record"),
                            ("inspection_report", "Inspection / acceptance report"),
                            ("photo", "Photo of received goods"),
                            ("invoice", "Invoice"),
                            ("payment_proof", "Payment proof"),
                            ("warranty", "Warranty certificate"),
                            ("certificate", "Certificate (CO/CQ, calibration)"),
                            ("donation_agreement", "Donation / sponsorship agreement"),
                            ("transfer_record", "Internal transfer record"),
                            ("loan_agreement", "Loan / rental agreement"),
                            ("correction", "Correction / cancellation record"),
                            ("other", "Other"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "reference_number",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Number printed on the document (invoice no., delivery note no., ...).",
                        max_length=100,
                    ),
                ),
                ("document_date", models.DateField(blank=True, null=True)),
                (
                    "description",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                (
                    "file",
                    models.FileField(max_length=500, upload_to="procurement/documents/%Y/%m/"),
                ),
                ("original_filename", models.CharField(max_length=255)),
                ("content_type", models.CharField(max_length=100)),
                ("size", models.PositiveBigIntegerField()),
                ("sha256", models.CharField(max_length=64)),
                ("uploaded_at", models.DateTimeField(auto_now_add=True)),
                ("voided_at", models.DateTimeField(blank=True, null=True)),
                ("void_reason", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("uploaded_at", "id"),
            },
        ),
        migrations.CreateModel(
            name="RequisitionIdempotencyRecord",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("credential_ref", models.CharField(max_length=128)),
                ("key", models.CharField(max_length=64)),
                ("method", models.CharField(max_length=8)),
                ("path", models.CharField(max_length=512)),
                ("body_hash", models.CharField(max_length=64)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("in_progress", "In progress"),
                            ("completed", "Completed"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "status_code",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                ("response_body", models.JSONField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="RequisitionItem",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("description", models.CharField(max_length=255)),
                (
                    "quantity",
                    models.PositiveIntegerField(
                        default=1,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "unit_price",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.00"))],
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("purpose", models.TextField(blank=True, null=True)),
                ("unit", models.CharField(blank=True, max_length=32, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
            ],
            options={
                "ordering": ("id",),
            },
        ),
        migrations.CreateModel(
            name="RequisitionItemResource",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("resource_id", models.PositiveBigIntegerField()),
                (
                    "acquisition_price",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.00"))],
                    ),
                ),
            ],
            options={
                "ordering": ("id",),
            },
        ),
        migrations.CreateModel(
            name="RequisitionPriority",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("code", models.SlugField(max_length=32, unique=True)),
                ("name", models.CharField(max_length=64)),
                ("rank", models.PositiveSmallIntegerField()),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name_plural": "requisition priorities",
                "ordering": ("-rank", "id"),
            },
        ),
        migrations.CreateModel(
            name="RequisitionTransaction",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "transaction_type",
                    models.CharField(
                        choices=[("payment", "Payment"), ("refund", "Refund")],
                        max_length=10,
                    ),
                ),
                (
                    "amount",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                ("settled_at", models.DateTimeField()),
                (
                    "reference",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Invoice, receipt, bank transaction, or refund reference.",
                        max_length=255,
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("-settled_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="ResourceAudit",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("resource_object_id", models.CharField(max_length=64)),
                ("audited_at", models.DateTimeField()),
                (
                    "result",
                    models.CharField(
                        choices=[
                            ("PASS", "Pass"),
                            ("FAIL", "Fail"),
                            ("NOT_ASSESSED", "Not assessed"),
                        ],
                        max_length=12,
                    ),
                ),
                ("remarks", models.CharField(blank=True, default="", max_length=255)),
                (
                    "idempotency_key",
                    models.CharField(blank=True, editable=False, max_length=128, null=True),
                ),
                (
                    "request_hash",
                    models.CharField(blank=True, default="", editable=False, max_length=64),
                ),
            ],
            options={
                "ordering": ("-audited_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="ResourceChangeLog",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("resource_object_id", models.CharField(max_length=64)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("CREATE", "Create"),
                            ("UPDATE", "Update"),
                            ("DELETE", "Delete"),
                        ],
                        max_length=8,
                    ),
                ),
                (
                    "field_name",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                ("old_value", models.JSONField(blank=True, null=True)),
                ("new_value", models.JSONField(blank=True, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "ordering": ("-created", "-id"),
            },
        ),
        migrations.CreateModel(
            name="ResourceDowntime",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("resource_object_id", models.CharField(max_length=64)),
                (
                    "condition",
                    models.CharField(
                        choices=[
                            ("in_maintenance", "In maintenance"),
                            ("out_of_service", "Out of service"),
                        ],
                        help_text="The condition of the resource during the window.",
                        max_length=32,
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[("planned", "Planned"), ("unplanned", "Unplanned")],
                        default="unplanned",
                        max_length=16,
                    ),
                ),
                (
                    "reason",
                    models.CharField(
                        choices=[
                            ("maintenance", "Maintenance"),
                            ("fault", "Fault"),
                            ("calibration", "Calibration"),
                            ("safety_hold", "Safety hold"),
                            ("renovation", "Renovation"),
                            ("other", "Other"),
                        ],
                        default="other",
                        max_length=32,
                    ),
                ),
                (
                    "booking_access",
                    models.CharField(
                        choices=[
                            ("closed", "Closed to all bookings"),
                            ("lab_operators", "Lab operators only"),
                        ],
                        db_default="closed",
                        default="closed",
                        help_text="Who may still book the covered benches during the window.",
                        max_length=16,
                    ),
                ),
                ("starts_at", models.DateTimeField()),
                (
                    "ends_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Empty while the end is not known.",
                        null=True,
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "ordering": ("-starts_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="ResourceServiceRecord",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("resource_object_id", models.CharField(max_length=64)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("calibration", "Calibration"),
                            ("inspection", "Inspection"),
                            ("maintenance", "Maintenance"),
                            ("safety_test", "Safety test"),
                        ],
                        max_length=16,
                    ),
                ),
                ("performed_at", models.DateTimeField()),
                ("next_due_at", models.DateTimeField(blank=True, null=True)),
                ("vendor", models.CharField(blank=True, default="", max_length=255)),
                (
                    "result",
                    models.CharField(
                        choices=[
                            ("pass", "Pass"),
                            ("fail", "Fail"),
                            ("adjusted", "Adjusted"),
                            ("unknown", "Not recorded"),
                        ],
                        default="pass",
                        max_length=12,
                    ),
                ),
                (
                    "certificate_no",
                    models.CharField(blank=True, default="", max_length=100),
                ),
                (
                    "certificate",
                    models.FileField(blank=True, null=True, upload_to="service_certificates/"),
                ),
                ("notes", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("-performed_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="ResourceUtilizationObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "resource_identifier",
                    models.CharField(
                        help_text="Stable identifier supplied by the resource scheduling system.",
                        max_length=255,
                    ),
                ),
                (
                    "resource_kind",
                    models.CharField(
                        help_text="Resource category, such as equipment or bench.",
                        max_length=32,
                    ),
                ),
                (
                    "booked_seconds",
                    models.PositiveBigIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
                (
                    "available_seconds",
                    models.PositiveBigIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Room",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "deleted_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("sku", models.CharField(max_length=255)),
                (
                    "name",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                ("remark", models.CharField(blank=True, default="", max_length=255)),
                (
                    "image",
                    models.ImageField(
                        blank=True,
                        null=True,
                        upload_to=core.infrastructure.storage.uploads.ResourceImageUploadPath(),
                    ),
                ),
                (
                    "label",
                    models.CharField(
                        blank=True,
                        help_text="Position within the parent location, e.g. R1C1 or U12.",
                        max_length=255,
                        null=True,
                    ),
                ),
                ("map_url", models.URLField(blank=True, default="", max_length=500)),
                (
                    "length_m",
                    models.DecimalField(
                        blank=True,
                        decimal_places=3,
                        max_digits=9,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.001"))],
                    ),
                ),
                (
                    "width_m",
                    models.DecimalField(
                        blank=True,
                        decimal_places=3,
                        max_digits=9,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.001"))],
                    ),
                ),
                ("floor", models.CharField(blank=True, default="", max_length=50)),
                (
                    "layout_rows",
                    models.PositiveIntegerField(
                        blank=True,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "layout_columns",
                    models.PositiveIntegerField(
                        blank=True,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "usable_height_m",
                    models.DecimalField(
                        blank=True,
                        decimal_places=3,
                        max_digits=9,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.001"))],
                    ),
                ),
                (
                    "coordinate_unit",
                    models.CharField(default="mm", editable=False, max_length=8),
                ),
                (
                    "floor_plan_revision",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "floor_plan_url",
                    models.URLField(blank=True, default="", max_length=500),
                ),
                (
                    "lifecycle_status",
                    models.CharField(
                        choices=[
                            ("planned", "Planned"),
                            ("in_service", "In service"),
                            ("retired", "Retired"),
                        ],
                        db_index=True,
                        default="in_service",
                        help_text="Whether the lab runs it. Changed only by the change-lifecycle command; history is in status_records.",
                        max_length=32,
                    ),
                ),
                (
                    "access_policy",
                    models.CharField(
                        choices=[("open", "Open"), ("restricted", "Restricted")],
                        default="open",
                        help_text="Who may use it. Not a status: a restricted resource can be fully working.",
                        max_length=16,
                    ),
                ),
                (
                    "max_occupancy",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                (
                    "power_capacity_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                (
                    "cooling_capacity_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                (
                    "network_port_capacity",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                ("utilities", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "ordering": ("sku",),
            },
        ),
        migrations.CreateModel(
            name="RoomObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("observed_at", models.DateTimeField()),
                ("source", models.CharField(max_length=100)),
                (
                    "temperature_c",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        max_digits=6,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("-273.15"))],
                    ),
                ),
                (
                    "humidity_percent",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        max_digits=5,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("0")),
                            django.core.validators.MaxValueValidator(Decimal("100")),
                        ],
                    ),
                ),
                ("power_usage_w", models.PositiveIntegerField(blank=True, null=True)),
            ],
            options={
                "ordering": ("-observed_at", "-pk"),
            },
        ),
        migrations.CreateModel(
            name="RoomSlot",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("row_index", models.PositiveIntegerField()),
                ("col_index", models.PositiveIntegerField()),
                ("slot_code", models.CharField(max_length=16)),
                (
                    "slot_type",
                    models.CharField(
                        choices=[
                            ("station", "Station"),
                            ("storage", "Storage"),
                            ("aisle", "Aisle"),
                            ("safety", "Safety"),
                            ("utility", "Utility"),
                            ("reserved", "Reserved"),
                        ],
                        default="station",
                        max_length=16,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("usable", "Usable"),
                            ("blocked", "Blocked"),
                            ("retired", "Retired"),
                        ],
                        default="usable",
                        max_length=16,
                    ),
                ),
                (
                    "x_mm",
                    models.IntegerField(
                        blank=True,
                        help_text="Slot centre from the room's back-left corner, across the room's width (mm).",
                        null=True,
                    ),
                ),
                (
                    "y_mm",
                    models.IntegerField(
                        blank=True,
                        help_text="Slot centre from the room's back-left corner, along the room's length (mm).",
                        null=True,
                    ),
                ),
                ("width_mm", models.PositiveIntegerField(blank=True, null=True)),
                ("depth_mm", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "orientation_degrees",
                    models.PositiveSmallIntegerField(
                        default=0,
                        validators=[django.core.validators.MaxValueValidator(359)],
                    ),
                ),
                ("max_load_kg", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "power_capacity_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                ("utilities", models.JSONField(blank=True, default=dict)),
                ("is_accessible", models.BooleanField(default=False)),
                (
                    "clearance_width_mm",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
            ],
            options={
                "ordering": ("room", "row_index", "col_index"),
            },
        ),
        migrations.CreateModel(
            name="RoomStatusRecord",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("planned", "Planned"),
                            ("in_service", "In service"),
                            ("retired", "Retired"),
                        ],
                        max_length=255,
                    ),
                ),
            ],
            options={
                "ordering": ("-created", "-id"),
            },
        ),
        migrations.CreateModel(
            name="SampleCharacteristic",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="SampleCustomer",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="SpecificationDefinition",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("active", models.BooleanField(db_index=True, default=True)),
                ("name", models.CharField(max_length=120)),
                ("unit", models.CharField(blank=True, default="", max_length=20)),
                (
                    "value_type",
                    models.CharField(
                        choices=[
                            ("text", "Text"),
                            ("number", "Number"),
                            ("boolean", "Yes / No"),
                        ],
                        default="text",
                        max_length=10,
                    ),
                ),
            ],
            options={
                "ordering": ("category__name", "name"),
            },
        ),
        migrations.CreateModel(
            name="Station",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "deleted_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("sku", models.CharField(max_length=255)),
                (
                    "name",
                    models.CharField(blank=True, db_index=True, default="", max_length=255),
                ),
                ("remark", models.CharField(blank=True, default="", max_length=255)),
                (
                    "image",
                    models.ImageField(
                        blank=True,
                        null=True,
                        upload_to=core.infrastructure.storage.uploads.ResourceImageUploadPath(),
                    ),
                ),
                (
                    "label",
                    models.CharField(
                        blank=True,
                        help_text="Position within the parent location, e.g. R1C1 or U12.",
                        max_length=255,
                        null=True,
                    ),
                ),
                (
                    "position",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.FloatField(
                            validators=[
                                django.core.validators.MinValueValidator(-1000000.0),
                                django.core.validators.MaxValueValidator(1000000.0),
                            ]
                        ),
                        blank=True,
                        null=True,
                        size=3,
                    ),
                ),
                ("height_mm", models.PositiveIntegerField(blank=True, null=True)),
                ("width_mm", models.PositiveIntegerField(blank=True, null=True)),
                ("depth_mm", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "orientation_degrees",
                    models.PositiveSmallIntegerField(
                        default=0,
                        validators=[django.core.validators.MaxValueValidator(359)],
                    ),
                ),
                ("max_load_kg", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "bench_capacity",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                (
                    "rack_units",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        help_text="Usable rack height in units (U) for rack stations, e.g. 42. Empty for non-rack stations.",
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(60),
                        ],
                    ),
                ),
                (
                    "max_concurrent_users",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                (
                    "usable_surface_mm2",
                    models.PositiveBigIntegerField(blank=True, null=True),
                ),
                (
                    "power_capacity_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                ("power_reserved_w", models.PositiveIntegerField(default=0)),
                (
                    "cooling_capacity_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                (
                    "network_port_capacity",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                ("utilities", models.JSONField(blank=True, default=dict)),
                (
                    "lifecycle_status",
                    models.CharField(
                        choices=[
                            ("planned", "Planned"),
                            ("in_service", "In service"),
                            ("retired", "Retired"),
                        ],
                        db_index=True,
                        default="in_service",
                        help_text="Whether the lab runs it. Changed only by the change-lifecycle command; history is in status_records.",
                        max_length=32,
                    ),
                ),
                (
                    "access_policy",
                    models.CharField(
                        choices=[("open", "Open"), ("restricted", "Restricted")],
                        default="open",
                        help_text="Who may use it. Not a status: a restricted resource can be fully working.",
                        max_length=16,
                    ),
                ),
                (
                    "safety_classification",
                    models.CharField(blank=True, default="", max_length=64),
                ),
            ],
        ),
        migrations.CreateModel(
            name="StationSlot",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("position_index", models.PositiveSmallIntegerField()),
                ("slot_code", models.CharField(max_length=32)),
                ("label", models.CharField(blank=True, default="", max_length=100)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("in_service", "In service"),
                            ("out_of_service", "Out of service"),
                            ("retired", "Retired"),
                        ],
                        default="in_service",
                        max_length=32,
                    ),
                ),
                ("width_mm", models.PositiveIntegerField(blank=True, null=True)),
                ("depth_mm", models.PositiveIntegerField(blank=True, null=True)),
                ("height_mm", models.PositiveIntegerField(blank=True, null=True)),
                ("max_load_kg", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "power_capacity_w",
                    models.PositiveIntegerField(blank=True, null=True),
                ),
                (
                    "network_port_count",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                ("utilities", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "ordering": ("station", "position_index"),
            },
        ),
        migrations.CreateModel(
            name="StationStatusRecord",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("planned", "Planned"),
                            ("in_service", "In service"),
                            ("retired", "Retired"),
                        ],
                        max_length=255,
                    ),
                ),
            ],
            options={
                "ordering": ("-created", "-id"),
            },
        ),
        migrations.CreateModel(
            name="StationType",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("name", models.CharField(max_length=255, unique=True)),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="StorageQuotaMeasurement",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "measured_at",
                    models.DateTimeField(help_text="When storage capacity was measured."),
                ),
                ("account_identifier", models.CharField(max_length=255)),
                (
                    "account_display_name",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "computer_identifier",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Stable asset identifier supplied by the storage collector.",
                        max_length=255,
                    ),
                ),
                (
                    "used_gibibytes",
                    models.DecimalField(
                        decimal_places=3,
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0"))],
                    ),
                ),
                (
                    "quota_gibibytes",
                    models.DecimalField(
                        decimal_places=3,
                        max_digits=14,
                        validators=[django.core.validators.MinValueValidator(Decimal("0"))],
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="collector",
                        max_length=16,
                    ),
                ),
                (
                    "source_account_identifier",
                    models.CharField(blank=True, default="", max_length=255),
                ),
            ],
            options={
                "ordering": ("-measured_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="TechnicalUser",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("username", models.CharField(max_length=255, unique=True)),
            ],
        ),
        migrations.CreateModel(
            name="TelemetryLatest",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "sample_id",
                    models.UUIDField(help_text="The source poll cycle that produced this reading (idempotency)."),
                ),
                ("observed_at", models.DateTimeField()),
                ("received_at", models.DateTimeField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("ok", "OK"),
                            ("no_response", "No response"),
                            ("error", "Error"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "value",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TelemetryTarget",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "target_type",
                    models.CharField(
                        choices=[
                            ("room", "Room"),
                            ("station", "Station"),
                            ("bench", "Bench"),
                            ("equipment", "Equipment"),
                        ],
                        max_length=16,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="VisitorVolumeObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "distinct_visitor_count",
                    models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="VisualModelAsset",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("name", models.CharField(max_length=160)),
                ("file", models.FileField(upload_to="visual_models")),
                ("sha256", models.CharField(max_length=64, unique=True)),
                ("size", models.PositiveIntegerField()),
                ("source_url", models.URLField(blank=True)),
                ("license", models.CharField(blank=True, max_length=255)),
                ("rotation", models.FloatField(default=0)),
                ("surface", models.FloatField(default=1)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ("name", "id"),
            },
        ),
        migrations.CreateModel(
            name="ActiveLaboratoryObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "active_laboratory_count",
                    models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
                "constraints": [
                    models.UniqueConstraint(
                        fields=("period_start", "period_end", "granularity", "source"),
                        name="labs_active_lab_observation_period_source_uniq",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="ActiveUserObservation",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "period_start",
                    models.DateTimeField(help_text="Inclusive start of the interval represented by this observation."),
                ),
                (
                    "period_end",
                    models.DateTimeField(help_text="Exclusive end of the interval represented by this observation."),
                ),
                (
                    "granularity",
                    models.CharField(
                        choices=[
                            ("daily", "Daily"),
                            ("weekly", "Weekly"),
                            ("monthly", "Monthly"),
                            ("ad_hoc", "Ad hoc"),
                        ],
                        default="daily",
                        max_length=16,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("application", "Application"),
                            ("collector", "Collector"),
                            ("import", "Import"),
                            ("manual", "Manual"),
                        ],
                        default="application",
                        max_length=16,
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(help_text="When this measurement was produced or ingested."),
                ),
                (
                    "active_user_count",
                    models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(0)]),
                ),
            ],
            options={
                "ordering": ("-period_start", "-recorded_at"),
                "abstract": False,
                "constraints": [
                    models.UniqueConstraint(
                        fields=("period_start", "period_end", "granularity", "source"),
                        name="labs_active_user_observation_period_source_uniq",
                    )
                ],
            },
        ),
    ]
