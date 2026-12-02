"""Initial Labs schema, part 2 (ADR 010).

Hand-written (last): append-only and immutability triggers for requisition audit events, documents and goods
receipts; the four default requisition priorities; the v1 telemetry metrics.
"""

from decimal import Decimal

import django.contrib.postgres.constraints
import django.contrib.postgres.fields.ranges
import django.contrib.postgres.indexes
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.text
import django.db.models.manager
import django.utils.timezone
import model_utils.fields
from django.conf import settings
from django.db import migrations, models

import core.labs.models.booking.base
import core.labs.models.resource.equipment.assignment

REQUISITION_PRIORITIES = (("low", "Low", 10), ("normal", "Normal", 20), ("high", "High", 30), ("urgent", "Urgent", 40))

V1_METRICS = (
    {
        "key": "temperature_c",
        "name": "Temperature",
        "unit": "°C",
        "combine": "mean",
        "value_min": Decimal("-273.15"),
        "value_max": None,
        "kind": "gauge",
        "aggregation": "mean",
        "decimals": 2,
    },
    {
        "key": "humidity_percent",
        "name": "Relative humidity",
        "unit": "%",
        "combine": "mean",
        "value_min": Decimal("0"),
        "value_max": Decimal("100"),
        "kind": "gauge",
        "aggregation": "mean",
        "decimals": 1,
    },
    {
        "key": "power_w",
        "name": "Active power",
        "unit": "W",
        "combine": "sum",
        "value_min": Decimal("0"),
        "value_max": None,
        "kind": "gauge",
        "aggregation": "mean",
        "decimals": 1,
    },
)


def seed_requisition_priorities(apps, schema_editor):
    RequisitionPriority = apps.get_model("labs", "RequisitionPriority")
    manager = RequisitionPriority.objects.using(schema_editor.connection.alias)
    for code, name, rank in REQUISITION_PRIORITIES:
        manager.get_or_create(code=code, defaults={"name": name, "rank": rank, "is_active": True})


def unseed_requisition_priorities(apps, schema_editor):
    RequisitionPriority = apps.get_model("labs", "RequisitionPriority")
    RequisitionPriority.objects.using(schema_editor.connection.alias).filter(
        code__in=[code for code, _, _ in REQUISITION_PRIORITIES],
        requisition_items__isnull=True,
    ).delete()
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def seed_metrics(apps, schema_editor):
    metric_model = apps.get_model("labs", "MetricDefinition")
    for metric in V1_METRICS:
        values = {field: value for field, value in metric.items() if field != "key"}
        metric_model.objects.update_or_create(key=metric["key"], defaults=values)


def remove_metrics(apps, schema_editor):
    metric_model = apps.get_model("labs", "MetricDefinition")
    metric_model.objects.filter(key__in=[metric["key"] for metric in V1_METRICS]).delete()
    # Run deferred FK checks now: the schema changes that follow cannot alter a table with pending trigger events.
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


# Append-only enforcement in PostgreSQL (AGENTS.md rule 4): evidence and audit rows cannot be rewritten by any
# write path, including the Django admin, shell scripts or raw SQL from the application role.
APPEND_ONLY_SQL = r"""
CREATE OR REPLACE FUNCTION labs_requisition_audit_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'requisition audit events are append-only' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    -- The only permitted update clears the actor FK when a user account is removed (ON DELETE SET NULL).
    IF NEW.actor_id IS NOT NULL AND NEW.actor_id IS DISTINCT FROM OLD.actor_id
       OR (to_jsonb(NEW) - 'actor_id') IS DISTINCT FROM (to_jsonb(OLD) - 'actor_id') THEN
        RAISE EXCEPTION 'requisition audit events are append-only' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER labs_requisition_audit_append_only
    BEFORE UPDATE OR DELETE ON labs_requisitionauditevent
    FOR EACH ROW EXECUTE FUNCTION labs_requisition_audit_append_only();

CREATE OR REPLACE FUNCTION labs_requisition_evidence_immutable() RETURNS trigger AS $$
DECLARE
    mutable text[] := TG_ARGV;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '% rows are never deleted; void them instead', TG_TABLE_NAME
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.voided_at IS NOT NULL AND NEW.voided_at IS DISTINCT FROM OLD.voided_at THEN
        RAISE EXCEPTION 'a voided % row cannot be restored', TG_TABLE_NAME
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF (to_jsonb(OLD) ->> 'receipt_id') IS NOT NULL
       AND (to_jsonb(NEW) -> 'receipt_id') IS DISTINCT FROM (to_jsonb(OLD) -> 'receipt_id') THEN
        RAISE EXCEPTION 'a document linked to a goods receipt cannot be re-linked'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF (to_jsonb(NEW) - mutable) IS DISTINCT FROM (to_jsonb(OLD) - mutable) THEN
        RAISE EXCEPTION 'only void fields of % can change', TG_TABLE_NAME
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER labs_requisition_document_immutable
    BEFORE UPDATE OR DELETE ON labs_requisitiondocument
    FOR EACH ROW EXECUTE FUNCTION labs_requisition_evidence_immutable(
        'voided_at', 'voided_by_id', 'void_reason', 'uploaded_by_id', 'receipt_id'
    );

CREATE TRIGGER labs_goods_receipt_immutable
    BEFORE UPDATE OR DELETE ON labs_goodsreceipt
    FOR EACH ROW EXECUTE FUNCTION labs_requisition_evidence_immutable(
        'voided_at', 'voided_by_id', 'void_reason', 'recorded_by_id'
    );

CREATE OR REPLACE FUNCTION labs_goods_receipt_line_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'goods receipt lines are immutable; void the receipt instead'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER labs_goods_receipt_line_immutable
    BEFORE UPDATE OR DELETE ON labs_goodsreceiptline
    FOR EACH ROW EXECUTE FUNCTION labs_goods_receipt_line_immutable();
"""

APPEND_ONLY_REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS labs_goods_receipt_line_immutable ON labs_goodsreceiptline;
DROP TRIGGER IF EXISTS labs_goods_receipt_immutable ON labs_goodsreceipt;
DROP TRIGGER IF EXISTS labs_requisition_document_immutable ON labs_requisitiondocument;
DROP TRIGGER IF EXISTS labs_requisition_audit_append_only ON labs_requisitionauditevent;
DROP FUNCTION IF EXISTS labs_goods_receipt_line_immutable();
DROP FUNCTION IF EXISTS labs_requisition_evidence_immutable();
DROP FUNCTION IF EXISTS labs_requisition_audit_append_only();
"""


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        ("labs", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="bench",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_owned_resources",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchbooking",
            name="approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="approved_%(class)ss",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchbooking",
            name="bench",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bookings",
                to="labs.bench",
            ),
        ),
        migrations.AddField(
            model_name="benchbooking",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="benchbooking",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="benchbooking",
            name="requester",
            field=models.ForeignKey(
                blank=True,
                help_text="Who the booking is for. Defaults to the creator when empty (booking on behalf of someone else).",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="requested_%(class)ss",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchbookingdecisionreceipt",
            name="actor",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bench_booking_decision_receipts",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchbookingdecisionreceipt",
            name="booking",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="decision_receipts",
                to="labs.benchbooking",
            ),
        ),
        migrations.AddField(
            model_name="benchbookingwritereceipt",
            name="actor",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bench_booking_write_receipts",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchbookingwritereceipt",
            name="booking",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="write_receipts",
                to="labs.benchbooking",
            ),
        ),
        migrations.AddField(
            model_name="benchfavorite",
            name="bench",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="favorited_by",
                to="labs.bench",
            ),
        ),
        migrations.AddField(
            model_name="benchfavorite",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="bench_favorites",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchgroup",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="benchgroup",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="bench_group",
            field=models.ForeignKey(
                blank=True,
                help_text="Function of the bench (e.g. Radar, Video). The owning team is ResourceModel.group.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="benches",
                to="labs.benchgroup",
            ),
        ),
        migrations.AddField(
            model_name="benchslotnotification",
            name="booking",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="slot_watch_notifications",
                to="labs.benchbooking",
            ),
        ),
        migrations.AddField(
            model_name="benchslotnotification",
            name="recipient",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bench_slot_notifications",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchslotwatch",
            name="bench",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="slot_watches",
                to="labs.bench",
            ),
        ),
        migrations.AddField(
            model_name="benchslotwatch",
            name="target_booking",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="followers",
                to="labs.benchbooking",
            ),
        ),
        migrations.AddField(
            model_name="benchslotwatch",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bench_slot_watches",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="benchslotnotification",
            name="watch",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="notifications",
                to="labs.benchslotwatch",
            ),
        ),
        migrations.AddField(
            model_name="benchtype",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="benchtype",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="type",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="benches",
                to="labs.benchtype",
            ),
        ),
        migrations.AddField(
            model_name="bookingnotification",
            name="booking",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="notifications",
                to="labs.benchbooking",
            ),
        ),
        migrations.AddField(
            model_name="bookingnotification",
            name="recipient",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="booking_notifications",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddConstraint(
            model_name="bookingoutcomeobservation",
            constraint=models.UniqueConstraint(
                fields=(
                    "resource_kind",
                    "period_start",
                    "period_end",
                    "granularity",
                    "source",
                ),
                name="labs_booking_outcome_period_source_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="bookingvolumeobservation",
            constraint=models.UniqueConstraint(
                fields=("period_start", "period_end", "granularity", "source"),
                name="labs_booking_volume_observation_period_source_uniq",
            ),
        ),
        migrations.AddField(
            model_name="building",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="building",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="channeltargetbinding",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="channeltargetbinding",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="city",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="city",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="building",
            name="city",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="buildings",
                to="labs.city",
            ),
        ),
        migrations.CreateModel(
            name="ComputingProfile",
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
                    "equipment",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="computing_profile",
                        serialize=False,
                        to="labs.equipment",
                    ),
                ),
                (
                    "hostname",
                    models.CharField(
                        blank=True,
                        db_index=True,
                        default="",
                        help_text="DNS name used for remote access; falls back to the SKU when empty.",
                        max_length=255,
                    ),
                ),
                ("ip_address", models.GenericIPAddressField(blank=True, null=True)),
                ("os_name", models.CharField(blank=True, default="", max_length=255)),
                ("disk_usage", models.JSONField(blank=True, default=list)),
                ("system_info", models.JSONField(blank=True, default=dict)),
                (
                    "rdp_file",
                    models.FileField(blank=True, null=True, upload_to="rdp_file/"),
                ),
            ],
        ),
        migrations.AddField(
            model_name="equipment",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_owned_resources",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="computingactivity",
            name="computing",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="activity",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="country",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="country",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="city",
            name="country",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="cities",
                to="labs.country",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="department",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_department_resources",
                to="labs.department",
            ),
        ),
        migrations.AddField(
            model_name="department",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="department",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="department",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_department_resources",
                to="labs.department",
            ),
        ),
        migrations.AddField(
            model_name="deviceconnection",
            name="computing",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="device_connections",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="deviceconnection",
            name="equipment",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="observed_connections",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="deviceobservationbatch",
            name="computing",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="deviceobservationbatch_set",
                related_query_name="deviceobservationbatch",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="deviceobservationcursor",
            name="computing",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="deviceobservationcursor_set",
                related_query_name="deviceobservationcursor",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="deviceprofile",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="deviceprofile",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="resolution",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment",
                to="labs.displayresolution",
            ),
        ),
        migrations.AddField(
            model_name="displayresolution",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="displayresolution",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="size",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment",
                to="labs.displaysize",
            ),
        ),
        migrations.AddField(
            model_name="displaysize",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="displaysize",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentassignment",
            name="bench",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_assignments",
                to="labs.bench",
            ),
        ),
        migrations.AddField(
            model_name="equipmentassignment",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentassignment",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bench_assignments",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="equipmentassignment",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.CreateModel(
            name="EquipmentPlacement",
            fields=[],
            options={
                "proxy": True,
                "default_manager_name": "objects",
                "indexes": [],
                "constraints": [],
            },
            bases=("labs.equipmentassignment",),
            managers=[
                ("objects", django.db.models.manager.Manager()),
                ("all_placements", django.db.models.manager.Manager()),
            ],
        ),
        migrations.AddField(
            model_name="equipmentbooking",
            name="approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="approved_%(class)ss",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="equipmentbooking",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentbooking",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bookings",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="equipmentbooking",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentbooking",
            name="requester",
            field=models.ForeignKey(
                blank=True,
                help_text="Who the booking is for. Defaults to the creator when empty (booking on behalf of someone else).",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="requested_%(class)ss",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="bookingnotification",
            name="equipment_booking",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="notifications",
                to="labs.equipmentbooking",
            ),
        ),
        migrations.AddField(
            model_name="equipmentcategory",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentcategory",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentevent",
            name="actor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="equipment_events",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="equipmentevent",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="events",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="equipmenthardwareid",
            name="computing",
            field=models.ForeignKey(
                blank=True,
                help_text="Only for IDs valid on one computer (port-bound PnP IDs): that computing unit.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="scoped_hardware_ids",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="equipmenthardwareid",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmenthardwareid",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="hardware_ids",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="equipmenthardwareid",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentinterface",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentinterface",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="interfaces",
            field=models.ManyToManyField(blank=True, related_name="equipment", to="labs.equipmentinterface"),
        ),
        migrations.AddField(
            model_name="deviceconnection",
            name="interface",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="deviceconnection_set",
                related_query_name="deviceconnection",
                to="labs.equipmentinterface",
            ),
        ),
        migrations.AddField(
            model_name="equipmentkind",
            name="category",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="kinds",
                to="labs.equipmentcategory",
            ),
        ),
        migrations.AddField(
            model_name="equipmentkind",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentkind",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="kind",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment",
                to="labs.equipmentkind",
            ),
        ),
        migrations.AddField(
            model_name="equipmentloan",
            name="booking",
            field=models.OneToOneField(
                blank=True,
                help_text="The booking this loan fulfils; empty for custody that is not a booking.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="loan",
                to="labs.equipmentbooking",
            ),
        ),
        migrations.AddField(
            model_name="equipmentloan",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="loans",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="equipmentloan",
            name="handed_over_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_loans_handed_over",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="equipmentloan",
            name="received_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_loans_received",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="equipmentloanbatch",
            name="borrower",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_loan_batches",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="equipmentloanbatch",
            name="created_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_loan_batches_created",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="equipmentloan",
            name="batch",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="loans",
                to="labs.equipmentloanbatch",
            ),
        ),
        migrations.AddField(
            model_name="equipmentbooking",
            name="batch",
            field=models.ForeignKey(
                blank=True,
                help_text="The loan slip this reservation belongs to (borrower, purpose).",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="reservations",
                to="labs.equipmentloanbatch",
            ),
        ),
        migrations.AddField(
            model_name="equipmentloanreminder",
            name="batch",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="reminders",
                to="labs.equipmentloanbatch",
            ),
        ),
        migrations.AddField(
            model_name="equipmentmanufacturer",
            name="categories",
            field=models.ManyToManyField(blank=True, related_name="manufacturers", to="labs.equipmentcategory"),
        ),
        migrations.AddField(
            model_name="equipmentmanufacturer",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentmanufacturer",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="manufacturer",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_equipment",
                to="labs.equipmentmanufacturer",
            ),
        ),
        migrations.AddField(
            model_name="equipmentproductmodel",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentproductmodel",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentproductmodel",
            name="manufacturer",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="product_models",
                to="labs.equipmentmanufacturer",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="product_model",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_equipment",
                to="labs.equipmentproductmodel",
            ),
        ),
        migrations.AddField(
            model_name="equipmenttype",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="equipmenttype",
            name="kind",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="types",
                to="labs.equipmentkind",
            ),
        ),
        migrations.AddField(
            model_name="equipmenttype",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipmentproductmodel",
            name="equipment_type",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="product_models",
                to="labs.equipmenttype",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="type",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_equipment",
                to="labs.equipmenttype",
            ),
        ),
        migrations.AddField(
            model_name="expecteddevice",
            name="computing",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="expected_devices",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="expecteddevice",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="expecteddevice",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="expected_on",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="expecteddevice",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="expense",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="expense",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="expense",
            name="resource_type",
            field=models.ForeignKey(
                limit_choices_to=models.Q(
                    ("app_label__in", {"labs"}),
                    ("model__in", {"bench", "equipment", "license", "room", "station"}),
                ),
                on_delete=django.db.models.deletion.PROTECT,
                related_name="expenses",
                to="contenttypes.contenttype",
            ),
        ),
        migrations.AddField(
            model_name="expensepayment",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="expensepayment",
            name="expense",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="payments",
                to="labs.expense",
            ),
        ),
        migrations.AddField(
            model_name="expensepayment",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="gatewayscopebinding",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="gatewayscopebinding",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="goodsreceipt",
            name="recorded_by",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="goods_receipts_recorded",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="goodsreceipt",
            name="voided_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="goods_receipts_voided",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="goodsreceiptline",
            name="receipt",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="lines",
                to="labs.goodsreceipt",
            ),
        ),
        migrations.AddField(
            model_name="group",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="group",
            name="department",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="groups",
                to="labs.department",
            ),
        ),
        migrations.AddField(
            model_name="group",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="group",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning team; must belong to the selected department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_resources",
                to="labs.group",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="group",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning team; must belong to the selected department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_resources",
                to="labs.group",
            ),
        ),
        migrations.AddIndex(
            model_name="laboratoryavailabilityobservation",
            index=models.Index(
                fields=["laboratory_identifier", "period_start"],
                name="lab_availability_lab_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="laboratoryavailabilityobservation",
            constraint=models.UniqueConstraint(
                fields=(
                    "laboratory_identifier",
                    "period_start",
                    "period_end",
                    "granularity",
                    "source",
                ),
                name="labs_lab_availability_period_source_uniq",
            ),
        ),
        migrations.AddField(
            model_name="laboratoryvisitevent",
            name="visitor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="laboratory_visit_events",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="labproject",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="labproject",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="labproject",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="owned_lab_projects",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="equipmentbooking",
            name="project",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(class)ss",
                to="labs.labproject",
            ),
        ),
        migrations.AddField(
            model_name="benchbooking",
            name="project",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(class)ss",
                to="labs.labproject",
            ),
        ),
        migrations.AddField(
            model_name="labsessionlog",
            name="bench",
            field=models.ForeignKey(
                blank=True,
                help_text="The bench the computer was placed on at login time.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="session_logs",
                to="labs.bench",
            ),
        ),
        migrations.AddField(
            model_name="labsessionlog",
            name="booking",
            field=models.ForeignKey(
                blank=True,
                help_text="The verified booking; set only when the access type is booked.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="session_logs",
                to="labs.benchbooking",
            ),
        ),
        migrations.AddField(
            model_name="labsessionlog",
            name="computing_equipment",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="session_logs",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="labsessionlog",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="labsessionlog",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="labsessionlog",
            name="user",
            field=models.ForeignKey(
                blank=True,
                help_text="The app user whose username matches the remote login name.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="lab_session_logs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="department",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_department_resources",
                to="labs.department",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="group",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning team; must belong to the selected department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_resources",
                to="labs.group",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_owned_resources",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="licensealert",
            name="license",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="alerts",
                to="labs.license",
            ),
        ),
        migrations.AddField(
            model_name="licenseassignment",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licenseassignment",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="license_assignments",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="licenseassignment",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="licenseassignment",
            name="license",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_assignments",
                to="labs.license",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="licenses",
            field=models.ManyToManyField(
                blank=True,
                related_name="equipment",
                through="labs.LicenseAssignment",
                to="labs.license",
            ),
        ),
        migrations.AddField(
            model_name="licensecategory",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licensecategory",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="category",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="licenses",
                to="labs.licensecategory",
            ),
        ),
        migrations.AddField(
            model_name="licensecheck",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licensecheck",
            name="expected_licenses",
            field=models.ManyToManyField(
                blank=True,
                help_text="Licenses this check should find; one no run reports is flagged missing.",
                related_name="expecting_checks",
                to="labs.license",
            ),
        ),
        migrations.AddField(
            model_name="licensecheck",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="licensecheckrun",
            name="computing",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="license_check_runs",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="licensecheckrun",
            name="license_check",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="runs",
                to="labs.licensecheck",
            ),
        ),
        migrations.AddField(
            model_name="licensechecktarget",
            name="bench",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="labs.bench",
            ),
        ),
        migrations.AddField(
            model_name="licensechecktarget",
            name="category",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="labs.equipmentcategory",
            ),
        ),
        migrations.AddField(
            model_name="licensechecktarget",
            name="equipment",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="licensechecktarget",
            name="license_check",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="targets",
                to="labs.licensecheck",
            ),
        ),
        migrations.AddField(
            model_name="licenseobservation",
            name="carrier_equipment",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="carried_license_observations",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="licenseobservation",
            name="computing",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="license_observations",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="licenseobservation",
            name="last_run",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="labs.licensecheckrun",
            ),
        ),
        migrations.AddField(
            model_name="licenseobservation",
            name="license",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="observations",
                to="labs.license",
            ),
        ),
        migrations.AddField(
            model_name="licenseobservation",
            name="license_check",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="observations",
                to="labs.licensecheck",
            ),
        ),
        migrations.AddField(
            model_name="licenseproduct",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licenseproduct",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="product",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="licenses",
                to="labs.licenseproduct",
            ),
        ),
        migrations.AddField(
            model_name="licenserestriction",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licenserestriction",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="restriction",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="licenses",
                to="labs.licenserestriction",
            ),
        ),
        migrations.AddField(
            model_name="licensestatusrecord",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licensestatusrecord",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="licensestatusrecord",
            name="license",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="status_records",
                to="labs.license",
            ),
        ),
        migrations.AddField(
            model_name="licensetype",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licensetype",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="type",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="licenses",
                to="labs.licensetype",
            ),
        ),
        migrations.AddField(
            model_name="licensevendor",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="licensevendor",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="licenseproduct",
            name="vendor",
            field=models.ForeignKey(
                blank=True,
                help_text="Vendor of the product; licenses must use the same vendor.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="products",
                to="labs.licensevendor",
            ),
        ),
        migrations.AddField(
            model_name="license",
            name="vendor",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="licenses",
                to="labs.licensevendor",
            ),
        ),
        migrations.AddField(
            model_name="material",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="material",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="material",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment",
                to="labs.material",
            ),
        ),
        migrations.AddConstraint(
            model_name="metricdefinition",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("value_min__isnull", True),
                    ("value_max__isnull", True),
                    ("value_min__lte", models.F("value_max")),
                    _connector="OR",
                ),
                name="telemetry_metric_range_ordered",
            ),
        ),
        migrations.AddConstraint(
            model_name="metricdefinition",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("kind", "counter"), ("aggregation", "delta")),
                    models.Q(
                        ("kind", "gauge"),
                        models.Q(("aggregation", "delta"), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="telemetry_metric_counter_uses_delta",
            ),
        ),
        migrations.AddConstraint(
            model_name="metricdefinition",
            constraint=models.CheckConstraint(
                condition=models.Q(("decimals__lte", 6)),
                name="telemetry_metric_decimals_max",
            ),
        ),
        migrations.CreateModel(
            name="ModbusChannelSettings",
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
                    "channel",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="modbus_settings",
                        serialize=False,
                        to="labs.telemetrychannel",
                    ),
                ),
                (
                    "unit_id",
                    models.PositiveSmallIntegerField(help_text="Modbus unit ID = RS485 slave address (1-247)."),
                ),
            ],
        ),
        migrations.AddField(
            model_name="telemetrychannel",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="telemetrychannel",
            name="field_device_equipment",
            field=models.ForeignKey(
                blank=True,
                help_text="Optional: the physical sensor or meter as an inventory asset.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="telemetry_field_channels",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="telemetrychannel",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="telemetrychannel",
            name="metric",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="channels",
                to="labs.metricdefinition",
            ),
        ),
        migrations.AddField(
            model_name="channeltargetbinding",
            name="channel",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="target_bindings",
                to="labs.telemetrychannel",
            ),
        ),
        migrations.CreateModel(
            name="ModbusSourceSettings",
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
                    "device",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="modbus_settings",
                        serialize=False,
                        to="labs.telemetrydevice",
                    ),
                ),
                (
                    "network_host",
                    models.CharField(
                        help_text="IP address or host name on the gateway's network.",
                        max_length=253,
                    ),
                ),
                ("port", models.PositiveIntegerField(default=502)),
                (
                    "framing",
                    models.CharField(
                        choices=[
                            ("mbap", "Modbus TCP (MBAP header)"),
                            ("rtu_over_tcp", "Modbus RTU frames over a TCP socket"),
                        ],
                        default="mbap",
                        max_length=16,
                    ),
                ),
                (
                    "serial_interface",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("", "None (native network device)"),
                            ("rs485", "RS485"),
                            ("rs232", "RS232"),
                        ],
                        default="",
                        max_length=8,
                    ),
                ),
                ("baud_rate", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "parity",
                    models.CharField(
                        blank=True,
                        choices=[("N", "None"), ("E", "Even"), ("O", "Odd")],
                        default="",
                        max_length=1,
                    ),
                ),
                ("data_bits", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("stop_bits", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("request_timeout_ms", models.PositiveIntegerField(default=800)),
                (
                    "serialize_requests",
                    models.BooleanField(
                        default=True,
                        help_text="One request in flight at a time (a shared half-duplex bus is behind the source).",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="telemetrydevice",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="telemetrydevice",
            name="equipment",
            field=models.OneToOneField(
                blank=True,
                help_text="The physical asset; empty only while discovered.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="telemetry_device",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="telemetrydevice",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="telemetrydevice",
            name="reported_by",
            field=models.ForeignKey(
                blank=True,
                help_text="Gateway that last reported this device in discovery.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="reported_devices",
                to="labs.telemetrydevice",
            ),
        ),
        migrations.AddField(
            model_name="telemetrychannel",
            name="source",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="channels",
                to="labs.telemetrydevice",
            ),
        ),
        migrations.AddField(
            model_name="gatewayscopebinding",
            name="gateway",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="scope_bindings",
                to="labs.telemetrydevice",
            ),
        ),
        migrations.AddField(
            model_name="monitoringevent",
            name="computer",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="monitoring_events",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="networkingprotocol",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="networkingprotocol",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="protocol",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment",
                to="labs.networkingprotocol",
            ),
        ),
        migrations.AddField(
            model_name="productmodelspecification",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="productmodelspecification",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="productmodelspecification",
            name="product_model",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="specifications",
                to="labs.equipmentproductmodel",
            ),
        ),
        migrations.AddField(
            model_name="projectusageobservation",
            name="project",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="usage_observations",
                to="labs.labproject",
            ),
        ),
        migrations.AddField(
            model_name="requisition",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="requisition",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="goodsreceipt",
            name="requisition",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="receipts",
                to="labs.requisition",
            ),
        ),
        migrations.AddField(
            model_name="requisitionauditevent",
            name="actor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="requisition_audit_events",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="requisitionauditevent",
            name="requisition",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="audit_events",
                to="labs.requisition",
            ),
        ),
        migrations.AddField(
            model_name="requisitiondocument",
            name="receipt",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="documents",
                to="labs.goodsreceipt",
            ),
        ),
        migrations.AddField(
            model_name="requisitiondocument",
            name="requisition",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="documents",
                to="labs.requisition",
            ),
        ),
        migrations.AddField(
            model_name="requisitiondocument",
            name="uploaded_by",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="requisition_documents_uploaded",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="requisitiondocument",
            name="voided_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="requisition_documents_voided",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddIndex(
            model_name="requisitionidempotencyrecord",
            index=models.Index(fields=["expires_at"], name="rqn_idempotency_exp_idx"),
        ),
        migrations.AddConstraint(
            model_name="requisitionidempotencyrecord",
            constraint=models.UniqueConstraint(
                fields=("credential_ref", "key"),
                name="requisition_idempotency_cred_key_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionidempotencyrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("response_body__isnull", True),
                        ("state", "in_progress"),
                        ("status_code__isnull", True),
                    ),
                    models.Q(
                        ("response_body__isnull", False),
                        ("state", "completed"),
                        ("status_code__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="requisition_idempotency_state_result",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitem",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitem",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitem",
            name="requisition",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="items",
                to="labs.requisition",
            ),
        ),
        migrations.AddField(
            model_name="goodsreceiptline",
            name="requisition_item",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="receipt_lines",
                to="labs.requisitionitem",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitemresource",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitemresource",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitemresource",
            name="requisition_item",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resource_allocations",
                to="labs.requisitionitem",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitemresource",
            name="resource_type",
            field=models.ForeignKey(
                limit_choices_to=models.Q(
                    ("app_label__in", {"labs"}),
                    ("model__in", {"bench", "equipment", "license", "station"}),
                ),
                on_delete=django.db.models.deletion.PROTECT,
                related_name="requisition_item_resources",
                to="contenttypes.contenttype",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionpriority",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="requisitionpriority_name_ci_uniq",
            ),
        ),
        migrations.AddField(
            model_name="requisitionitem",
            name="priority",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="requisition_items",
                to="labs.requisitionpriority",
            ),
        ),
        migrations.AddField(
            model_name="requisitiontransaction",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="requisitiontransaction",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="requisitiontransaction",
            name="requisition",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="transactions",
                to="labs.requisition",
            ),
        ),
        migrations.AddField(
            model_name="resourceaudit",
            name="auditor",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resource_audits",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="resourceaudit",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="resourceaudit",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="resourceaudit",
            name="resource_content_type",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resource_audits",
                to="contenttypes.contenttype",
            ),
        ),
        migrations.AddField(
            model_name="resourcechangelog",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="resourcechangelog",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="resourcechangelog",
            name="resource_content_type",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resource_change_logs",
                to="contenttypes.contenttype",
            ),
        ),
        migrations.AddField(
            model_name="resourcedowntime",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="resourcedowntime",
            name="ended_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="ended_resource_downtimes",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="resourcedowntime",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="resourcedowntime",
            name="resource_content_type",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resource_downtimes",
                to="contenttypes.contenttype",
            ),
        ),
        migrations.AddField(
            model_name="resourceservicerecord",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="resourceservicerecord",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="resourceservicerecord",
            name="performed_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="performed_service_records",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="resourceservicerecord",
            name="resource_content_type",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="resource_service_records",
                to="contenttypes.contenttype",
            ),
        ),
        migrations.AddIndex(
            model_name="resourceutilizationobservation",
            index=models.Index(
                fields=["resource_identifier", "period_start"],
                name="utilization_identifier_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="resourceutilizationobservation",
            index=models.Index(fields=["resource_kind", "period_start"], name="utilization_kind_idx"),
        ),
        migrations.AddConstraint(
            model_name="resourceutilizationobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(("booked_seconds__lte", models.F("available_seconds"))),
                name="labs_resource_utilization_booked_within_available",
            ),
        ),
        migrations.AddConstraint(
            model_name="resourceutilizationobservation",
            constraint=models.UniqueConstraint(
                fields=(
                    "resource_identifier",
                    "resource_kind",
                    "period_start",
                    "period_end",
                    "granularity",
                    "source",
                ),
                name="labs_resource_utilization_period_source_uniq",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="building",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="rooms",
                to="labs.building",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="city",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="rooms",
                to="labs.city",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="country",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="rooms",
                to="labs.country",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="department",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_department_resources",
                to="labs.department",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="group",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning team; must belong to the selected department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_resources",
                to="labs.group",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="room",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_owned_resources",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="licensechecktarget",
            name="room",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="labs.room",
            ),
        ),
        migrations.AddField(
            model_name="equipmentassignment",
            name="room",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_placements",
                to="labs.room",
            ),
        ),
        migrations.AddField(
            model_name="roomobservation",
            name="room",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="observations",
                to="labs.room",
            ),
        ),
        migrations.AddField(
            model_name="roomslot",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="roomslot",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="roomslot",
            name="room",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="slots",
                to="labs.room",
            ),
        ),
        migrations.AddField(
            model_name="roomstatusrecord",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="roomstatusrecord",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="roomstatusrecord",
            name="room",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="status_records",
                to="labs.room",
            ),
        ),
        migrations.AddField(
            model_name="samplecharacteristic",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="samplecharacteristic",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="characteristics",
            field=models.ManyToManyField(blank=True, related_name="equipment", to="labs.samplecharacteristic"),
        ),
        migrations.AddField(
            model_name="samplecustomer",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="samplecustomer",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="customer",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment",
                to="labs.samplecustomer",
            ),
        ),
        migrations.AddField(
            model_name="specificationdefinition",
            name="category",
            field=models.ForeignKey(
                blank=True,
                help_text="Category it mostly applies to; empty = any.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="specification_definitions",
                to="labs.equipmentcategory",
            ),
        ),
        migrations.AddField(
            model_name="specificationdefinition",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="specificationdefinition",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="productmodelspecification",
            name="definition",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="values",
                to="labs.specificationdefinition",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="department",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_department_resources",
                to="labs.department",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="group",
            field=models.ForeignKey(
                blank=True,
                help_text="Owning team; must belong to the selected department.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_resources",
                to="labs.group",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_owned_resources",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="room",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="stations",
                to="labs.room",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="slot",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="stations",
                to="labs.roomslot",
            ),
        ),
        migrations.AddField(
            model_name="licensechecktarget",
            name="station",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="labs.station",
            ),
        ),
        migrations.AddField(
            model_name="equipmentassignment",
            name="station",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_placements",
                to="labs.station",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="setup_location",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="configured_benches",
                to="labs.station",
            ),
        ),
        migrations.AddField(
            model_name="stationslot",
            name="compatible_bench_types",
            field=models.ManyToManyField(blank=True, related_name="compatible_station_slots", to="labs.benchtype"),
        ),
        migrations.AddField(
            model_name="stationslot",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="stationslot",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="stationslot",
            name="station",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="bench_slots",
                to="labs.station",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="station_slot",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bench",
                to="labs.stationslot",
            ),
        ),
        migrations.AddField(
            model_name="stationstatusrecord",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="stationstatusrecord",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="stationstatusrecord",
            name="station",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="status_records",
                to="labs.station",
            ),
        ),
        migrations.AddField(
            model_name="stationtype",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="stationtype",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="type",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="stations",
                to="labs.stationtype",
            ),
        ),
        migrations.AddIndex(
            model_name="storagequotameasurement",
            index=models.Index(
                fields=["computer_identifier", "measured_at"],
                name="storage_computer_at_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="storagequotameasurement",
            index=models.Index(
                fields=["account_identifier", "measured_at"],
                name="storage_account_at_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="storagequotameasurement",
            constraint=models.CheckConstraint(
                condition=models.Q(("used_gibibytes__gte", 0)),
                name="labs_storage_measurement_used_nonnegative",
            ),
        ),
        migrations.AddConstraint(
            model_name="storagequotameasurement",
            constraint=models.CheckConstraint(
                condition=models.Q(("quota_gibibytes__gte", 0)),
                name="labs_storage_measurement_quota_nonnegative",
            ),
        ),
        migrations.AddConstraint(
            model_name="storagequotameasurement",
            constraint=models.UniqueConstraint(
                fields=(
                    "computer_identifier",
                    "account_identifier",
                    "measured_at",
                    "source",
                ),
                name="labs_storage_measurement_identity_uniq",
            ),
        ),
        migrations.AddField(
            model_name="technicaluser",
            name="creator",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_creator",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Created by",
            ),
        ),
        migrations.AddField(
            model_name="technicaluser",
            name="last_modified_by",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="%(app_label)s_%(class)s_last_modified_by",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Last modified by",
            ),
        ),
        migrations.AddField(
            model_name="telemetrylatest",
            name="channel",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="latest",
                to="labs.telemetrychannel",
            ),
        ),
        migrations.AddField(
            model_name="telemetrylatest",
            name="gateway",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="latest_ingested",
                to="labs.telemetrydevice",
            ),
        ),
        migrations.AddField(
            model_name="telemetrylatest",
            name="metric",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="latest_readings",
                to="labs.metricdefinition",
            ),
        ),
        migrations.AddField(
            model_name="telemetrytarget",
            name="bench",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="telemetry_targets",
                to="labs.bench",
            ),
        ),
        migrations.AddField(
            model_name="telemetrytarget",
            name="equipment",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="telemetry_targets",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="telemetrytarget",
            name="room",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="telemetry_targets",
                to="labs.room",
            ),
        ),
        migrations.AddField(
            model_name="telemetrytarget",
            name="station",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="telemetry_targets",
                to="labs.station",
            ),
        ),
        migrations.AddField(
            model_name="telemetrylatest",
            name="target",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="latest_readings",
                to="labs.telemetrytarget",
            ),
        ),
        migrations.AddField(
            model_name="telemetrydevice",
            name="installed_at",
            field=models.ForeignKey(
                blank=True,
                help_text="Sources only: where the device physically is.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="installed_devices",
                to="labs.telemetrytarget",
            ),
        ),
        migrations.AddField(
            model_name="gatewayscopebinding",
            name="target",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="gateway_scope_bindings",
                to="labs.telemetrytarget",
            ),
        ),
        migrations.AddField(
            model_name="channeltargetbinding",
            name="target",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="channel_bindings",
                to="labs.telemetrytarget",
            ),
        ),
        migrations.AddConstraint(
            model_name="visitorvolumeobservation",
            constraint=models.UniqueConstraint(
                fields=("period_start", "period_end", "granularity", "source"),
                name="labs_visitor_volume_observation_period_source_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="visualmodelasset",
            constraint=models.CheckConstraint(
                condition=models.Q(("sha256__regex", "^[0-9a-f]{64}$")),
                name="visual_model_asset_sha256_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="visualmodelasset",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("rotation__gte", -360),
                    ("rotation__lte", 360),
                    ("surface__gte", 0),
                    ("surface__lte", 1),
                ),
                name="visual_model_asset_placement_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="visualmodelasset",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)),
                name="visual_model_asset_version_positive",
            ),
        ),
        migrations.AddField(
            model_name="stationtype",
            name="visual_model",
            field=models.ForeignKey(
                blank=True,
                help_text="3D model from the shared library shown on the 3D dashboard.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="station_types",
                to="labs.visualmodelasset",
            ),
        ),
        migrations.AddField(
            model_name="station",
            name="visual_model",
            field=models.ForeignKey(
                blank=True,
                help_text="3D model from the shared library shown on the 3D dashboard.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="stations",
                to="labs.visualmodelasset",
            ),
        ),
        migrations.AddField(
            model_name="equipmentproductmodel",
            name="visual_model",
            field=models.ForeignKey(
                blank=True,
                help_text="3D model from the shared library shown on the 3D dashboard.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="product_models",
                to="labs.visualmodelasset",
            ),
        ),
        migrations.AddField(
            model_name="equipmentcategory",
            name="visual_model",
            field=models.ForeignKey(
                blank=True,
                help_text="3D model from the shared library shown on the 3D dashboard.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_categories",
                to="labs.visualmodelasset",
            ),
        ),
        migrations.AddField(
            model_name="equipment",
            name="visual_model",
            field=models.ForeignKey(
                blank=True,
                help_text="3D model from the shared library shown on the 3D dashboard.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="equipment_items",
                to="labs.visualmodelasset",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="visual_model",
            field=models.ForeignKey(
                blank=True,
                help_text="3D model from the shared library shown on the 3D dashboard.",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="benches",
                to="labs.visualmodelasset",
            ),
        ),
        migrations.AddIndex(
            model_name="benchbookingdecisionreceipt",
            index=models.Index(fields=["expires_at"], name="bench_decision_receipt_exp_idx"),
        ),
        migrations.AddConstraint(
            model_name="benchbookingdecisionreceipt",
            constraint=models.UniqueConstraint(
                fields=("actor", "operation", "booking", "key"),
                name="bench_decision_actor_op_book_key_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingdecisionreceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("status_code__gte", 200), ("status_code__lt", 300)),
                name="bench_decision_receipt_success_only",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingdecisionreceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("expires_at__gt", models.F("created_at"))),
                name="bench_decision_receipt_expiry_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="benchbookingwritereceipt",
            index=models.Index(fields=["expires_at"], name="bench_write_receipt_exp_idx"),
        ),
        migrations.AddConstraint(
            model_name="benchbookingwritereceipt",
            constraint=models.UniqueConstraint(fields=("actor", "key"), name="bench_write_receipt_actor_key_uniq"),
        ),
        migrations.AddConstraint(
            model_name="benchbookingwritereceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("operation__in", ["create", "update", "cancel"])),
                name="bench_write_receipt_valid_operation",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingwritereceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("status_code__gte", 200), ("status_code__lt", 300)),
                name="bench_write_receipt_success_only",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingwritereceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("expires_at__gt", models.F("created_at"))),
                name="bench_write_receipt_expiry_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchfavorite",
            constraint=models.UniqueConstraint(fields=("user", "bench"), name="bench_favorite_user_bench_uniq"),
        ),
        migrations.AddConstraint(
            model_name="benchgroup",
            constraint=models.CheckConstraint(
                condition=models.Q(("name", ""), _negated=True),
                name="bench_group_name_not_empty",
            ),
        ),
        migrations.AddIndex(
            model_name="benchslotwatch",
            index=models.Index(fields=["status", "range_end"], name="slot_watch_active_idx"),
        ),
        migrations.AddIndex(
            model_name="benchslotwatch",
            index=models.Index(fields=["user", "status"], name="slot_watch_user_idx"),
        ),
        migrations.AddConstraint(
            model_name="benchslotwatch",
            constraint=models.CheckConstraint(
                condition=models.Q(("range_end__gt", models.F("range_start"))),
                name="slot_watch_range_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchslotwatch",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["active", "cancelled", "expired", "fulfilled"])),
                name="slot_watch_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchslotwatch",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "active"), ("target_booking__isnull", True)),
                fields=("user", "bench", "range_start", "range_end"),
                name="slot_watch_active_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchslotwatch",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "active"), ("target_booking__isnull", False)),
                fields=("user", "target_booking"),
                name="slot_watch_follow_unique",
            ),
        ),
        migrations.AddIndex(
            model_name="benchslotnotification",
            index=models.Index(fields=["state", "available_at"], name="slot_notice_ready_idx"),
        ),
        migrations.AddConstraint(
            model_name="benchslotnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "state__in",
                        ("pending", "leased", "sent", "failed", "skipped", "expired"),
                    )
                ),
                name="labs_benchslotnotification_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchslotnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("lease_token__isnull", False),
                        ("lease_until__isnull", False),
                        ("state", "leased"),
                    ),
                    models.Q(
                        models.Q(("state", "leased"), _negated=True),
                        ("lease_token__isnull", True),
                        ("lease_until__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="labs_benchslotnotification_lease",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchslotnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(("channel__in", ["email", "teams", "in_app"])),
                name="slot_notice_channel",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchslotnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        [
                            "slot_ending_soon",
                            "slot_freed",
                            "booking_ending_soon",
                            "booking_released",
                        ],
                    )
                ),
                name="slot_notice_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchtype",
            constraint=models.CheckConstraint(
                condition=models.Q(("name", ""), _negated=True),
                name="bench_type_name_not_empty",
            ),
        ),
        migrations.AddIndex(
            model_name="building",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="building_name_trgm_idx",
                opclasses=["gin_trgm_ops"],
            ),
        ),
        migrations.AddConstraint(
            model_name="building",
            constraint=models.UniqueConstraint(fields=("city", "name"), name="building_city_name_uniq"),
        ),
        migrations.AddConstraint(
            model_name="building",
            constraint=models.UniqueConstraint(
                condition=models.Q(("city__isnull", True)),
                fields=("name",),
                name="building_name_without_city_uniq",
            ),
        ),
        migrations.AddField(
            model_name="computingprofile",
            name="technical_user",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="computing_profiles",
                to="labs.technicaluser",
            ),
        ),
        migrations.AddConstraint(
            model_name="computingactivity",
            constraint=models.CheckConstraint(
                condition=models.Q(("status", "maintaining"), _negated=True),
                name="labs_comp_activity_not_maintaining",
            ),
        ),
        migrations.AddConstraint(
            model_name="computingactivity",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "offline"), _negated=True),
                    ("offline_at__isnull", False),
                    _connector="OR",
                ),
                name="labs_comp_activity_offline_at_required",
            ),
        ),
        migrations.AddConstraint(
            model_name="computingactivity",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "inactive"), _negated=True),
                    ("inactive_at__isnull", False),
                    _connector="OR",
                ),
                name="labs_comp_activity_inactive_at_required",
            ),
        ),
        migrations.AddIndex(
            model_name="city",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"], name="city_name_trgm_idx", opclasses=["gin_trgm_ops"]
            ),
        ),
        migrations.AddConstraint(
            model_name="city",
            constraint=models.UniqueConstraint(fields=("country", "name"), name="city_country_name_uniq"),
        ),
        migrations.AddConstraint(
            model_name="city",
            constraint=models.UniqueConstraint(
                condition=models.Q(("country__isnull", True)),
                fields=("name",),
                name="city_name_without_country_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="department",
            constraint=models.CheckConstraint(
                condition=models.Q(("name", ""), _negated=True),
                name="department_name_not_empty",
            ),
        ),
        migrations.AddIndex(
            model_name="deviceobservationbatch",
            index=models.Index(fields=["received_at"], name="device_batch_received_idx"),
        ),
        migrations.AddConstraint(
            model_name="deviceobservationbatch",
            constraint=models.UniqueConstraint(
                fields=("computing", "generation_key", "batch_key"),
                name="device_batch_replay_key",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceobservationbatch",
            constraint=models.UniqueConstraint(
                fields=("computing", "generation_key", "collector_key", "sequence"),
                name="device_batch_sequence",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceobservationbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)),
                name="device_batch_sequence_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceobservationcursor",
            constraint=models.UniqueConstraint(
                fields=("computing", "collector_key"),
                name="device_cursor_computing_collector",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceobservationcursor",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)),
                name="device_cursor_sequence_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceprofile",
            constraint=models.UniqueConstraint(fields=("key", "version"), name="telemetry_profile_key_version_uniq"),
        ),
        migrations.AddConstraint(
            model_name="deviceprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)),
                name="telemetry_profile_version_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(("status", "draft"), ("approved_at__isnull", False), _connector="OR"),
                name="telemetry_profile_approved_has_time",
            ),
        ),
        migrations.AddIndex(
            model_name="displayresolution",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["resolution"],
                name="display_resolution_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="displayresolution",
            constraint=models.UniqueConstraint(
                condition=models.Q(("height_px__isnull", False), ("width_px__isnull", False)),
                fields=("width_px", "height_px"),
                name="display_resolution_pixels_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="displaysize",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["size"], name="display_size_idx", opclasses=("gin_trgm_ops",)
            ),
        ),
        migrations.AddIndex(
            model_name="bookingnotification",
            index=models.Index(fields=["state", "available_at"], name="booking_notice_ready_idx"),
        ),
        migrations.AddConstraint(
            model_name="bookingnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("booking__isnull", False), ("equipment_booking__isnull", True)),
                    models.Q(("booking__isnull", True), ("equipment_booking__isnull", False)),
                    _connector="OR",
                ),
                name="booking_notice_one_booking",
            ),
        ),
        migrations.AddConstraint(
            model_name="bookingnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(("channel__in", ("email", "teams", "in_app"))),
                name="booking_notice_channel",
            ),
        ),
        migrations.AddConstraint(
            model_name="bookingnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ("created", "updated", "start", "inactive"))),
                name="booking_notice_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="bookingnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "state__in",
                        ("pending", "leased", "sent", "failed", "skipped", "expired"),
                    )
                ),
                name="booking_notice_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="bookingnotification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("lease_token__isnull", False),
                        ("lease_until__isnull", False),
                        ("state", "leased"),
                    ),
                    models.Q(
                        models.Q(("state", "leased"), _negated=True),
                        ("lease_token__isnull", True),
                        ("lease_until__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="booking_notice_lease",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentevent",
            index=models.Index(
                fields=["equipment", "occurred_at", "id"],
                name="equipment_event_history_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("from_value", models.F("to_value")), _negated=True),
                name="equipment_event_changes",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("axis", "lifecycle"),
                    (
                        "to_value__in",
                        ["planned", "in_service", "transferred_out", "retired", "lost"],
                    ),
                ),
                name="equipment_event_value_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmenthardwareid",
            index=models.Index(fields=["kind", "value"], name="equipment_hardware_id_lookup"),
        ),
        migrations.AddConstraint(
            model_name="equipmenthardwareid",
            constraint=models.UniqueConstraint(
                condition=models.Q(("computing__isnull", True)),
                fields=("kind", "value"),
                name="equipment_hardware_id_global_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmenthardwareid",
            constraint=models.UniqueConstraint(
                condition=models.Q(("computing__isnull", False)),
                fields=("kind", "value", "computing"),
                name="equipment_hardware_id_scoped_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmenthardwareid",
            constraint=models.CheckConstraint(
                condition=models.Q(("value", ""), _negated=True),
                name="equipment_hardware_id_value_not_empty",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmenthardwareid",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["pnp_id", "vector_device"])),
                name="equipment_hardware_id_valid_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmenthardwareid",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("kind", "pnp_id"),
                    ("value__regex", "\\\\[^\\\\]*&[^\\\\]*$"),
                    ("computing__isnull", True),
                    _negated=True,
                ),
                name="equipment_hardware_id_port_bound_scoped",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmenthardwareid",
            constraint=models.CheckConstraint(
                condition=models.Q(("computing", models.F("equipment")), _negated=True),
                name="equipment_hardware_id_not_self",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentinterface",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="equipment_interface_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddIndex(
            model_name="deviceconnection",
            index=models.Index(
                condition=models.Q(("state", "disconnected")),
                fields=["received_at"],
                name="device_connection_detached_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceconnection",
            constraint=models.UniqueConstraint(
                fields=("computing", "collector_key", "observation_key"),
                name="device_connection_observation",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceconnection",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)),
                name="device_connection_sequence_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceconnection",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["connected", "disconnected"])),
                name="device_connection_valid_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="deviceconnection",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "match_status__in",
                        ["matched", "unmatched", "ambiguous", "interface_mismatch"],
                    )
                ),
                name="device_connection_valid_match",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentkind",
            constraint=models.UniqueConstraint(
                models.F("category"),
                django.db.models.functions.text.Lower("name"),
                name="equipment_kind_category_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentloanbatch",
            index=models.Index(fields=["borrower", "-created"], name="equipment_loan_batch_borr_idx"),
        ),
        migrations.AddConstraint(
            model_name="equipmentloanbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("borrower__isnull", False),
                    models.Q(("borrower_name", ""), _negated=True),
                    _connector="OR",
                ),
                name="equipment_loan_batch_has_borrower",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloanbatch",
            constraint=models.UniqueConstraint(
                condition=models.Q(("idempotency_key", ""), _negated=True),
                fields=("created_by", "idempotency_key"),
                name="equipment_loan_batch_idempotency_uniq",
                nulls_distinct=False,
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentloan",
            index=models.Index(
                condition=models.Q(("returned_at__isnull", True)),
                fields=["due_at"],
                name="equipment_loan_open_due_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentloan",
            index=models.Index(
                condition=models.Q(("returned_at__isnull", True)),
                fields=["equipment", "due_at"],
                name="equipment_loan_active_due_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloan",
            constraint=models.UniqueConstraint(
                condition=models.Q(("returned_at__isnull", True)),
                fields=("equipment",),
                name="one_active_loan_per_equipment",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloan",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("close_reason__isnull", True), ("returned_at__isnull", True)),
                    models.Q(("close_reason__isnull", False), ("returned_at__isnull", False)),
                    _connector="OR",
                ),
                name="equipment_loan_closed_has_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloan",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("close_reason__isnull", True),
                    ("close_reason__in", ["returned", "lost"]),
                    _connector="OR",
                ),
                name="equipment_loan_close_reason_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloan",
            constraint=models.CheckConstraint(
                condition=models.Q(("due_at__gt", models.F("handed_over_at"))),
                name="equipment_loan_due_after_handover",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloan",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("returned_at__isnull", True),
                    ("returned_at__gte", models.F("handed_over_at")),
                    _connector="OR",
                ),
                name="equipment_loan_returned_after_handover",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentloanreminder",
            index=models.Index(fields=["state", "available_at"], name="equipment_reminder_ready_idx"),
        ),
        migrations.AddConstraint(
            model_name="equipmentloanreminder",
            constraint=models.UniqueConstraint(fields=("batch", "slot"), name="equipment_loan_reminder_once_per_slot"),
        ),
        migrations.AddConstraint(
            model_name="equipmentloanreminder",
            constraint=models.CheckConstraint(
                condition=models.Q(("slot__lte", 7)),
                name="equipment_loan_reminder_slot_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloanreminder",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "state__in",
                        ("pending", "leased", "sent", "failed", "skipped", "expired"),
                    )
                ),
                name="equipment_loan_reminder_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentloanreminder",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("lease_token__isnull", False),
                        ("lease_until__isnull", False),
                        ("state", "leased"),
                    ),
                    models.Q(
                        models.Q(("state", "leased"), _negated=True),
                        ("lease_token__isnull", True),
                        ("lease_until__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="equipment_loan_reminder_lease",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentmanufacturer",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="equipment_mfr_name_trgm_idx",
                opclasses=["gin_trgm_ops"],
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentmanufacturer",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="equipment_manufacturer_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmenttype",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="equipment_type_name_trgm_idx",
                opclasses=["gin_trgm_ops"],
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmenttype",
            constraint=models.UniqueConstraint(
                models.F("kind"),
                django.db.models.functions.text.Lower("name"),
                name="equipment_type_kind_name_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="expecteddevice",
            constraint=models.UniqueConstraint(fields=("computing", "equipment"), name="expected_device_unique"),
        ),
        migrations.AddConstraint(
            model_name="expecteddevice",
            constraint=models.CheckConstraint(
                condition=models.Q(("computing", models.F("equipment")), _negated=True),
                name="expected_device_not_self",
            ),
        ),
        migrations.AddIndex(
            model_name="expense",
            index=models.Index(fields=["resource_type", "resource_id"], name="expense_resource_idx"),
        ),
        migrations.AddIndex(
            model_name="expense",
            index=models.Index(fields=["resource_type", "expense_type"], name="expense_type_idx"),
        ),
        migrations.AddIndex(
            model_name="expense",
            index=models.Index(
                fields=["currency", "billing_period"],
                name="expense_currency_period_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="expense",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="expense_amount_positive"),
        ),
        migrations.AddConstraint(
            model_name="expense",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("valid_until__isnull", True),
                    ("valid_until__gte", models.F("valid_from")),
                    _connector="OR",
                ),
                name="expense_valid_dates",
            ),
        ),
        migrations.AddIndex(
            model_name="expensepayment",
            index=models.Index(fields=["expense", "paid_at"], name="expense_payment_date_idx"),
        ),
        migrations.AddIndex(
            model_name="expensepayment",
            index=models.Index(fields=["expense", "transaction_type"], name="expense_payment_type_idx"),
        ),
        migrations.AddConstraint(
            model_name="expensepayment",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount__gt", 0)),
                name="expense_payment_amount_positive",
            ),
        ),
        migrations.AddIndex(
            model_name="laboratoryvisitevent",
            index=models.Index(fields=["visitor", "occurred_at"], name="lab_visit_visitor_at_idx"),
        ),
        migrations.AddIndex(
            model_name="laboratoryvisitevent",
            index=models.Index(
                fields=["facility_identifier", "occurred_at"],
                name="lab_visit_facility_at_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="laboratoryvisitevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(("external_reference", ""), _negated=True),
                fields=("source", "external_reference"),
                name="labs_laboratoryvisitevent_source_reference_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="labproject",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["project_name"],
                name="lab_project_name_trgm_idx",
                opclasses=["gin_trgm_ops"],
            ),
        ),
        migrations.AddConstraint(
            model_name="labproject",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("project_name"),
                condition=models.Q(("project_name", ""), _negated=True),
                name="lab_project_name_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="labproject",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("starts_on__isnull", True),
                    ("ends_on__isnull", True),
                    ("ends_on__gte", models.F("starts_on")),
                    _connector="OR",
                ),
                name="lab_project_valid_dates",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentbooking",
            index=models.Index(
                fields=["equipment", "starts_at", "ends_at"],
                name="equipment_booking_schedule_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentbooking",
            index=models.Index(
                fields=["equipment", "status", "approval_status"],
                name="equipment_booking_state_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_at__gt", models.F("starts_at"))),
                name="labs_equipmentbooking_valid_booking_period",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("completed_at__isnull", False), ("status", "completed")),
                    models.Q(
                        models.Q(("status", "completed"), _negated=True),
                        ("completed_at__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="labs_equipmentbooking_completed_at_iff_completed",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approval_status", "rejected"), _negated=True),
                    models.Q(("rejection_reason__regex", "^\\s*$"), _negated=True),
                    _connector="OR",
                ),
                name="labs_equipmentbooking_rejection_has_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approval_status", "pending"), _negated=True),
                    ("approved_by__isnull", True),
                    _connector="OR",
                ),
                name="labs_equipmentbooking_pending_has_no_approver",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "cancelled"), _negated=True),
                    models.Q(("cancellation_reason__regex", "^\\s*$"), _negated=True),
                    _connector="OR",
                ),
                name="labs_equipmentbooking_cancellation_has_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentbooking",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(
                    ("approval_status__in", ["pending", "approved"]),
                    ("status__in", ["reserved", "in_progress"]),
                ),
                expressions=[
                    ("equipment", "="),
                    (
                        core.labs.models.booking.base.TsTzRange(
                            "starts_at",
                            "ends_at",
                            django.contrib.postgres.fields.ranges.RangeBoundary(),
                        ),
                        "&&",
                    ),
                ],
                name="equipment_booking_no_overlap",
            ),
        ),
        migrations.AddIndex(
            model_name="benchbooking",
            index=models.Index(
                fields=["bench", "starts_at", "ends_at"],
                name="bench_booking_schedule_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="benchbooking",
            index=models.Index(
                fields=["bench", "status", "approval_status"],
                name="bench_booking_state_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_at__gt", models.F("starts_at"))),
                name="labs_benchbooking_valid_booking_period",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("completed_at__isnull", False), ("status", "completed")),
                    models.Q(
                        models.Q(("status", "completed"), _negated=True),
                        ("completed_at__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="labs_benchbooking_completed_at_iff_completed",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approval_status", "rejected"), _negated=True),
                    models.Q(("rejection_reason__regex", "^\\s*$"), _negated=True),
                    _connector="OR",
                ),
                name="labs_benchbooking_rejection_has_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approval_status", "pending"), _negated=True),
                    ("approved_by__isnull", True),
                    _connector="OR",
                ),
                name="labs_benchbooking_pending_has_no_approver",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbooking",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "cancelled"), _negated=True),
                    models.Q(("cancellation_reason__regex", "^\\s*$"), _negated=True),
                    _connector="OR",
                ),
                name="labs_benchbooking_cancellation_has_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbooking",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(
                    ("approval_status__in", ["pending", "approved"]),
                    ("status__in", ["reserved", "in_progress"]),
                ),
                expressions=[
                    ("bench", "="),
                    (
                        core.labs.models.booking.base.TsTzRange(
                            "starts_at",
                            "ends_at",
                            django.contrib.postgres.fields.ranges.RangeBoundary(),
                        ),
                        "&&",
                    ),
                ],
                name="bench_booking_no_overlap",
            ),
        ),
        migrations.AddIndex(
            model_name="labsessionlog",
            index=models.Index(
                fields=["computing_equipment", "login_time"],
                name="session_equipment_login_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="labsessionlog",
            index=models.Index(
                fields=["remote_user", "login_time"],
                name="session_remote_user_login_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="labsessionlog",
            index=models.Index(fields=["booking_code"], name="session_booking_code_idx"),
        ),
        migrations.AddIndex(
            model_name="labsessionlog",
            index=models.Index(fields=["host_name", "login_time"], name="session_host_login_idx"),
        ),
        migrations.AddIndex(
            model_name="labsessionlog",
            index=models.Index(fields=["bench", "login_time"], name="session_bench_login_idx"),
        ),
        migrations.AddIndex(
            model_name="labsessionlog",
            index=models.Index(fields=["user", "login_time"], name="session_user_login_idx"),
        ),
        migrations.AddIndex(
            model_name="labsessionlog",
            index=models.Index(fields=["access_type", "login_time"], name="session_access_login_idx"),
        ),
        migrations.AddConstraint(
            model_name="labsessionlog",
            constraint=models.UniqueConstraint(
                fields=("computing_equipment", "agent_id", "event_id"),
                name="unique_session_report_per_agent",
            ),
        ),
        migrations.AddConstraint(
            model_name="labsessionlog",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("login_time__isnull", True),
                    ("logout_time__isnull", True),
                    ("logout_time__gt", models.F("login_time")),
                    _connector="OR",
                ),
                name="labsess_valid_period",
            ),
        ),
        migrations.AddConstraint(
            model_name="labsessionlog",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("active_duration_seconds__isnull", True),
                    ("active_duration_seconds__gte", 0),
                    _connector="OR",
                ),
                name="labsess_active_duration_nonnegative",
            ),
        ),
        migrations.AddConstraint(
            model_name="labsessionlog",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("access_type__isnull", True),
                    models.Q(("access_type", "ad_hoc"), ("booking_code__isnull", True)),
                    models.Q(
                        ("access_type__in", ("booked", "unverified_booking")),
                        ("booking_code__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="labsess_access_type_matches_code",
            ),
        ),
        migrations.AddConstraint(
            model_name="labsessionlog",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("booking__isnull", True),
                    models.Q(("access_type", "booked"), ("access_type__isnull", False)),
                    _connector="OR",
                ),
                name="labsess_booking_only_when_booked",
            ),
        ),
        migrations.AddConstraint(
            model_name="licensealert",
            constraint=models.UniqueConstraint(fields=("license", "kind", "key"), name="license_alert_once_uniq"),
        ),
        migrations.AddIndex(
            model_name="licenseassignment",
            index=models.Index(
                condition=models.Q(("unassigned_at__isnull", True)),
                fields=["license", "-assigned_at"],
                name="license_assign_license_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="licenseassignment",
            index=models.Index(
                condition=models.Q(("unassigned_at__isnull", True)),
                fields=["equipment", "-assigned_at"],
                name="license_assign_equipment_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="licenseassignment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("unassigned_at__isnull", True)),
                fields=("license", "equipment"),
                name="license_equipment_active_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="licenseassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("unassigned_at__isnull", True),
                    ("unassigned_at__gte", models.F("assigned_at")),
                    _connector="OR",
                ),
                name="license_assignment_end_after_start",
            ),
        ),
        migrations.AddIndex(
            model_name="licensecategory",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="license_category_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="licensecategory",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="license_category_name_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="licensecheck",
            constraint=models.CheckConstraint(
                condition=models.Q(("interval_minutes__gte", 15)),
                name="license_check_min_interval",
            ),
        ),
        migrations.AddConstraint(
            model_name="licensecheck",
            constraint=models.CheckConstraint(
                condition=models.Q(("revision__gte", 1)),
                name="license_check_revision_positive",
            ),
        ),
        migrations.AddIndex(
            model_name="licensecheckrun",
            index=models.Index(
                fields=["license_check", "computing", "-sequence"],
                name="license_check_run_latest_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="licensecheckrun",
            index=models.Index(fields=["received_at"], name="license_check_run_received_idx"),
        ),
        migrations.AddConstraint(
            model_name="licensecheckrun",
            constraint=models.UniqueConstraint(
                fields=("computing", "license_check", "idempotency_key"),
                name="license_check_run_idempotency_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="licenseobservation",
            index=models.Index(
                condition=models.Q(("removed_at__isnull", True)),
                fields=["status"],
                name="license_obs_status_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="licenseobservation",
            index=models.Index(fields=["license"], name="license_obs_license_idx"),
        ),
        migrations.AddConstraint(
            model_name="licenseobservation",
            constraint=models.UniqueConstraint(
                fields=("license_check", "computing", "observation_key"),
                name="license_observation_key_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="licenserestriction",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="license_restriction_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="licenserestriction",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="license_restriction_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="licensestatusrecord",
            index=models.Index(fields=["license", "-created", "-id"], name="license_status_latest_idx"),
        ),
        migrations.AddIndex(
            model_name="licensetype",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="license_type_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="licensetype",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="license_type_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="licensevendor",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="license_vendor_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="licensevendor",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="license_vendor_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="licenseproduct",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="license_product_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="licenseproduct",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="license_product_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="license",
            index=models.Index(fields=["product", "deleted_at"], name="license_product_deleted_idx"),
        ),
        migrations.AddIndex(
            model_name="license",
            index=models.Index(fields=["expiry_date"], name="license_expiry_idx"),
        ),
        migrations.AddIndex(
            model_name="license",
            index=models.Index(
                django.db.models.functions.text.Lower("serial_number"),
                name="license_serial_lower_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="license",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True)),
                fields=("sku",),
                name="labs_license_active_sku_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="license",
            constraint=models.UniqueConstraint(
                models.F("vendor"),
                django.db.models.functions.text.Lower("serial_number"),
                condition=models.Q(
                    ("deleted_at__isnull", True),
                    models.Q(("serial_number", ""), _negated=True),
                ),
                name="license_vendor_serial_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="material",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"], name="material_name_idx", opclasses=("gin_trgm_ops",)
            ),
        ),
        migrations.AddField(
            model_name="modbuschannelsettings",
            name="metric",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="modbus_channels",
                to="labs.metricdefinition",
            ),
        ),
        migrations.AddField(
            model_name="modbuschannelsettings",
            name="profile",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="modbus_channels",
                to="labs.deviceprofile",
            ),
        ),
        migrations.AddField(
            model_name="modbuschannelsettings",
            name="source",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="modbus_channels",
                to="labs.telemetrydevice",
            ),
        ),
        migrations.AddConstraint(
            model_name="modbussourcesettings",
            constraint=models.UniqueConstraint(fields=("network_host", "port"), name="telemetry_modbus_address_uniq"),
        ),
        migrations.AddConstraint(
            model_name="modbussourcesettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("network_host", ""), _negated=True),
                name="telemetry_modbus_host_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="modbussourcesettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("port__gte", 1), ("port__lte", 65535)),
                name="telemetry_modbus_port_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="modbussourcesettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("request_timeout_ms__gte", 50), ("request_timeout_ms__lte", 30000)),
                name="telemetry_modbus_timeout_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="modbussourcesettings",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("serial_interface", ""),
                        ("baud_rate__isnull", True),
                        ("parity", ""),
                        ("data_bits__isnull", True),
                        ("stop_bits__isnull", True),
                    ),
                    models.Q(
                        models.Q(("serial_interface", ""), _negated=True),
                        ("baud_rate__gte", 300),
                        models.Q(("parity", ""), _negated=True),
                        ("data_bits__in", (7, 8)),
                        ("stop_bits__in", (1, 2)),
                    ),
                    _connector="OR",
                ),
                name="telemetry_modbus_serial_all_or_none",
            ),
        ),
        migrations.AddIndex(
            model_name="monitoringevent",
            index=models.Index(fields=["computer", "-occurred_at"], name="monitor_computer_time_idx"),
        ),
        migrations.AddIndex(
            model_name="monitoringevent",
            index=models.Index(fields=["action", "-occurred_at"], name="monitor_action_time_idx"),
        ),
        migrations.AddIndex(
            model_name="monitoringevent",
            index=models.Index(
                fields=["subject_type", "subject_id", "-occurred_at"],
                name="monitor_subject_time_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="monitoringevent",
            constraint=models.UniqueConstraint(
                fields=("computer", "agent_id", "event_id"),
                name="unique_monitoring_event_per_agent",
            ),
        ),
        migrations.AddIndex(
            model_name="networkingprotocol",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="networking_protocol_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddIndex(
            model_name="projectusageobservation",
            index=models.Index(fields=["project", "period_start"], name="project_usage_project_idx"),
        ),
        migrations.AddIndex(
            model_name="projectusageobservation",
            index=models.Index(
                fields=["project_identifier", "period_start"],
                name="project_usage_identifier_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="projectusageobservation",
            constraint=models.UniqueConstraint(
                fields=(
                    "project",
                    "project_identifier",
                    "period_start",
                    "period_end",
                    "granularity",
                    "source",
                ),
                name="labs_project_usage_period_source_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="requisition",
            index=models.Index(fields=["request_date"], name="request_date_idx"),
        ),
        migrations.AddIndex(
            model_name="requisition",
            index=models.Index(fields=["status", "request_date"], name="requisition_status_date_idx"),
        ),
        migrations.AddConstraint(
            model_name="requisition",
            constraint=models.CheckConstraint(
                condition=models.Q(("total_amount__gte", 0)),
                name="requisition_total_nonnegative",
            ),
        ),
        migrations.AddIndex(
            model_name="goodsreceipt",
            index=models.Index(fields=["requisition", "received_at"], name="goods_receipt_time_idx"),
        ),
        migrations.AddConstraint(
            model_name="goodsreceipt",
            constraint=models.UniqueConstraint(fields=("requisition", "sequence"), name="goods_receipt_sequence_uniq"),
        ),
        migrations.AddConstraint(
            model_name="goodsreceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)),
                name="goods_receipt_sequence_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="goodsreceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("void_reason", ""),
                        ("voided_at__isnull", True),
                        ("voided_by__isnull", True),
                    ),
                    models.Q(
                        ("voided_at__isnull", False),
                        models.Q(("void_reason", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="goods_receipt_void_consistent",
            ),
        ),
        migrations.AddIndex(
            model_name="requisitionauditevent",
            index=models.Index(fields=["requisition", "occurred_at"], name="requisition_audit_time_idx"),
        ),
        migrations.AddConstraint(
            model_name="requisitionauditevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("event_hash__regex", "^[0-9a-f]{64}$")),
                name="rqn_audit_event_hashed",
            ),
        ),
        migrations.AddIndex(
            model_name="requisitiondocument",
            index=models.Index(
                fields=["requisition", "uploaded_at"],
                name="requisition_document_time_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="requisitiondocument",
            index=models.Index(fields=["receipt"], name="rqn_document_receipt_idx"),
        ),
        migrations.AddConstraint(
            model_name="requisitiondocument",
            constraint=models.UniqueConstraint(
                condition=models.Q(("voided_at__isnull", True)),
                fields=("requisition", "sha256"),
                name="requisition_document_active_sha_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitiondocument",
            constraint=models.CheckConstraint(
                condition=models.Q(("size__gt", 0)),
                name="requisition_document_size_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitiondocument",
            constraint=models.CheckConstraint(
                condition=models.Q(("sha256__regex", "^[0-9a-f]{64}$")),
                name="requisition_document_sha256_hex",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitiondocument",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("void_reason", ""),
                        ("voided_at__isnull", True),
                        ("voided_by__isnull", True),
                    ),
                    models.Q(
                        ("voided_at__isnull", False),
                        models.Q(("void_reason", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="requisition_document_void_consistent",
            ),
        ),
        migrations.AddIndex(
            model_name="goodsreceiptline",
            index=models.Index(fields=["requisition_item"], name="goods_receipt_line_item_idx"),
        ),
        migrations.AddConstraint(
            model_name="goodsreceiptline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("discrepancy", "none"),
                    models.Q(("received_description", ""), _negated=True),
                    models.Q(("condition_notes", ""), _negated=True),
                    _connector="OR",
                ),
                name="goods_receipt_line_deviation_described",
            ),
        ),
        migrations.AddConstraint(
            model_name="goodsreceiptline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("discrepancy__in", ["wrong_item", "over_delivery"]),
                        _negated=True,
                    ),
                    ("quantity_accepted", 0),
                    _connector="OR",
                ),
                name="goods_receipt_line_reject_only_deviation",
            ),
        ),
        migrations.AddConstraint(
            model_name="goodsreceiptline",
            constraint=models.UniqueConstraint(
                fields=("receipt", "requisition_item"),
                name="goods_receipt_line_item_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="goodsreceiptline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("quantity_accepted__gte", 1),
                    ("quantity_rejected__gte", 1),
                    _connector="OR",
                ),
                name="goods_receipt_line_nonempty",
            ),
        ),
        migrations.AddIndex(
            model_name="requisitionitemresource",
            index=models.Index(
                fields=["resource_type", "resource_id"],
                name="requisition_item_resource_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionitemresource",
            constraint=models.UniqueConstraint(
                fields=("resource_type", "resource_id"),
                name="requisition_resource_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionitemresource",
            constraint=models.CheckConstraint(
                condition=models.Q(("acquisition_price__gte", 0)),
                name="requisition_item_resource_price_nonnegative",
            ),
        ),
        migrations.AddIndex(
            model_name="requisitionitem",
            index=models.Index(fields=["requisition"], name="rqn_item_requisition_idx"),
        ),
        migrations.AddConstraint(
            model_name="requisitionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantity__gte", 1)),
                name="requisition_item_quantity_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("unit_price__gte", 0)),
                name="requisition_item_price_nonnegative",
            ),
        ),
        migrations.AddIndex(
            model_name="requisitiontransaction",
            index=models.Index(fields=["requisition", "settled_at"], name="rqn_txn_requisition_idx"),
        ),
        migrations.AddIndex(
            model_name="requisitiontransaction",
            index=models.Index(fields=["settled_at"], name="requisition_txn_settled_idx"),
        ),
        migrations.AddConstraint(
            model_name="requisitiontransaction",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount__gt", 0)),
                name="requisition_txn_amount_positive",
            ),
        ),
        migrations.AddIndex(
            model_name="resourceaudit",
            index=models.Index(
                fields=["resource_content_type", "resource_object_id", "-audited_at"],
                name="resource_audit_latest_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="resourceaudit",
            index=models.Index(fields=["result", "-audited_at"], name="resource_audit_result_idx"),
        ),
        migrations.AddConstraint(
            model_name="resourceaudit",
            constraint=models.UniqueConstraint(
                condition=models.Q(("idempotency_key__isnull", False)),
                fields=("auditor", "idempotency_key"),
                name="resource_audit_idempotency_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="resourcechangelog",
            index=models.Index(
                fields=["resource_content_type", "resource_object_id", "-created"],
                name="resource_change_latest_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="resourcechangelog",
            index=models.Index(fields=["action", "-created"], name="resource_change_action_idx"),
        ),
        migrations.AddIndex(
            model_name="resourcedowntime",
            index=models.Index(
                fields=["resource_content_type", "resource_object_id", "starts_at"],
                name="downtime_resource_start_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="resourcedowntime",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("ends_at__isnull", True),
                    ("ends_at__gt", models.F("starts_at")),
                    _connector="OR",
                ),
                name="downtime_ends_after_start",
            ),
        ),
        migrations.AddConstraint(
            model_name="resourcedowntime",
            constraint=models.CheckConstraint(
                condition=models.Q(("condition__in", ["in_maintenance", "out_of_service"])),
                name="downtime_condition_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="resourcedowntime",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["planned", "unplanned"])),
                name="downtime_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="resourcedowntime",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "reason__in",
                        [
                            "maintenance",
                            "fault",
                            "calibration",
                            "safety_hold",
                            "renovation",
                            "other",
                        ],
                    )
                ),
                name="downtime_reason_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="resourcedowntime",
            constraint=models.CheckConstraint(
                condition=models.Q(("booking_access__in", ["closed", "lab_operators"])),
                name="downtime_booking_access_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="resourcedowntime",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("cancelled_at__isnull", True)),
                expressions=[
                    ("resource_content_type", "="),
                    ("resource_object_id", "="),
                    (
                        core.labs.models.booking.base.TsTzRange(
                            "starts_at",
                            "ends_at",
                            django.contrib.postgres.fields.ranges.RangeBoundary(),
                        ),
                        "&&",
                    ),
                ],
                name="downtime_no_overlap",
            ),
        ),
        migrations.AddIndex(
            model_name="resourceservicerecord",
            index=models.Index(
                fields=[
                    "resource_content_type",
                    "resource_object_id",
                    "kind",
                    "-performed_at",
                ],
                name="service_record_latest_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="resourceservicerecord",
            index=models.Index(fields=["kind", "next_due_at"], name="service_record_due_idx"),
        ),
        migrations.AddConstraint(
            model_name="resourceservicerecord",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("next_due_at__isnull", True),
                    ("next_due_at__gt", models.F("performed_at")),
                    _connector="OR",
                ),
                name="service_record_due_after_service",
            ),
        ),
        migrations.AddConstraint(
            model_name="room",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True)),
                fields=("sku",),
                name="labs_room_active_sku_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="room",
            constraint=models.CheckConstraint(
                condition=models.Q(("lifecycle_status__in", ["planned", "in_service", "retired"])),
                name="room_lifecycle_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="room",
            constraint=models.CheckConstraint(
                condition=models.Q(("access_policy__in", ["open", "restricted"])),
                name="room_access_policy_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="room",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("layout_columns__isnull", True), ("layout_rows__isnull", True)),
                    models.Q(
                        ("layout_columns__gt", 0),
                        ("layout_columns__isnull", False),
                        ("layout_rows__gt", 0),
                        ("layout_rows__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="room_layout_positive_pair",
            ),
        ),
        migrations.AddConstraint(
            model_name="room",
            constraint=models.CheckConstraint(
                condition=models.Q(("length_m__isnull", True), ("length_m__gt", 0), _connector="OR"),
                name="room_length_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="room",
            constraint=models.CheckConstraint(
                condition=models.Q(("width_m__isnull", True), ("width_m__gt", 0), _connector="OR"),
                name="room_width_positive",
            ),
        ),
        migrations.AddIndex(
            model_name="roomobservation",
            index=models.Index(fields=["room", "-observed_at"], name="room_observation_time_idx"),
        ),
        migrations.AddConstraint(
            model_name="roomobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("temperature_c__isnull", False),
                    ("humidity_percent__isnull", False),
                    ("power_usage_w__isnull", False),
                    _connector="OR",
                ),
                name="room_observation_has_value",
            ),
        ),
        migrations.AddConstraint(
            model_name="roomobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("temperature_c__isnull", True),
                    ("temperature_c__gte", Decimal("-273.15")),
                    _connector="OR",
                ),
                name="room_temperature_physical_min",
            ),
        ),
        migrations.AddConstraint(
            model_name="roomobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("humidity_percent__isnull", True),
                    models.Q(("humidity_percent__gte", 0), ("humidity_percent__lte", 100)),
                    _connector="OR",
                ),
                name="room_humidity_valid_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="roomslot",
            constraint=models.UniqueConstraint(fields=("room", "row_index", "col_index"), name="uniq_room_row_col"),
        ),
        migrations.AddConstraint(
            model_name="roomslot",
            constraint=models.UniqueConstraint(fields=("room", "slot_code"), name="uniq_room_slot_code"),
        ),
        migrations.AddConstraint(
            model_name="roomslot",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ("usable", "blocked", "retired"))),
                name="room_slot_status_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="roomstatusrecord",
            index=models.Index(fields=["room", "-created", "-id"], name="room_status_latest_idx"),
        ),
        migrations.AddIndex(
            model_name="samplecharacteristic",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="sample_characteristic_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddIndex(
            model_name="samplecustomer",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="sample_customer_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="specificationdefinition",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="specification_definition_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="productmodelspecification",
            index=models.Index(
                fields=["definition", "value_number"],
                name="product_model_spec_number_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="productmodelspecification",
            constraint=models.UniqueConstraint(
                fields=("product_model", "definition"),
                name="product_model_specification_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="licensechecktarget",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("bench__isnull", True),
                        ("category__isnull", True),
                        ("equipment__isnull", True),
                        ("room__isnull", False),
                        ("station__isnull", True),
                    ),
                    models.Q(
                        ("bench__isnull", True),
                        ("category__isnull", True),
                        ("equipment__isnull", True),
                        ("room__isnull", True),
                        ("station__isnull", False),
                    ),
                    models.Q(
                        ("bench__isnull", False),
                        ("category__isnull", True),
                        ("equipment__isnull", True),
                        ("room__isnull", True),
                        ("station__isnull", True),
                    ),
                    models.Q(
                        ("bench__isnull", True),
                        ("category__isnull", False),
                        ("equipment__isnull", True),
                        ("room__isnull", True),
                        ("station__isnull", True),
                    ),
                    models.Q(
                        ("bench__isnull", True),
                        ("category__isnull", True),
                        ("equipment__isnull", False),
                        ("room__isnull", True),
                        ("station__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="license_check_target_exactly_one",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentassignment",
            index=models.Index(
                condition=models.Q(("unassigned_at__isnull", True)),
                fields=["bench", "position"],
                name="equipment_assign_bench_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("unassigned_at__isnull", True)),
                fields=("equipment",),
                name="one_active_bench_per_equipment",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("unassigned_at__isnull", True),
                    ("unassigned_at__gte", models.F("assigned_at")),
                    _connector="OR",
                ),
                name="assignment_end_after_start",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("bench__isnull", False),
                        ("room__isnull", True),
                        ("station__isnull", True),
                    ),
                    models.Q(
                        ("bench__isnull", True),
                        ("room__isnull", True),
                        ("station__isnull", False),
                    ),
                    models.Q(
                        ("bench__isnull", True),
                        ("room__isnull", False),
                        ("station__isnull", True),
                    ),
                    models.Q(
                        ("bench__isnull", True),
                        ("room__isnull", True),
                        ("station__isnull", True),
                        models.Q(("location_note", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="equipment_placement_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("bench__isnull", False),
                    models.Q(("monitor", False), ("position", 0), ("role", "default")),
                    _connector="OR",
                ),
                name="equipment_placement_bench_fields",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("rack_face", ""),
                        ("rack_unit__isnull", True),
                        ("rack_unit_height__isnull", True),
                    ),
                    models.Q(
                        ("rack_face__in", ["front", "rear"]),
                        ("rack_unit__gte", 1),
                        ("rack_unit_height__gte", 1),
                        ("rack_unit_height__lte", 60),
                        ("station__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="equipment_placement_rack_position",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("rack_unit__isnull", False), ("unassigned_at__isnull", True)),
                expressions=[
                    ("station", "="),
                    (
                        core.labs.models.resource.equipment.assignment.Int4Range(
                            "rack_unit",
                            django.db.models.expressions.CombinedExpression(
                                models.F("rack_unit"), "+", models.F("rack_unit_height")
                            ),
                        ),
                        "&&",
                    ),
                ],
                name="equipment_placement_rack_no_overlap",
            ),
        ),
        migrations.AddConstraint(
            model_name="stationslot",
            constraint=models.UniqueConstraint(
                fields=("station", "position_index"), name="uniq_station_slot_position"
            ),
        ),
        migrations.AddConstraint(
            model_name="stationslot",
            constraint=models.UniqueConstraint(fields=("station", "slot_code"), name="uniq_station_slot_code"),
        ),
        migrations.AddConstraint(
            model_name="stationslot",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["in_service", "out_of_service", "retired"])),
                name="station_slot_status_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="stationstatusrecord",
            index=models.Index(fields=["station", "-created", "-id"], name="station_status_latest_idx"),
        ),
        migrations.AddIndex(
            model_name="technicaluser",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["username"],
                name="technical_user_username_idx",
                opclasses=["gin_trgm_ops"],
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrytarget",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("target_type", "room"),
                        ("room__isnull", False),
                        ("station__isnull", True),
                        ("bench__isnull", True),
                        ("equipment__isnull", True),
                    ),
                    models.Q(
                        ("target_type", "station"),
                        ("room__isnull", True),
                        ("station__isnull", False),
                        ("bench__isnull", True),
                        ("equipment__isnull", True),
                    ),
                    models.Q(
                        ("target_type", "bench"),
                        ("room__isnull", True),
                        ("station__isnull", True),
                        ("bench__isnull", False),
                        ("equipment__isnull", True),
                    ),
                    models.Q(
                        ("target_type", "equipment"),
                        ("room__isnull", True),
                        ("station__isnull", True),
                        ("bench__isnull", True),
                        ("equipment__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="telemetry_target_type_matches_resource",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrytarget",
            constraint=models.UniqueConstraint(fields=("room",), name="telemetry_target_room_uniq"),
        ),
        migrations.AddConstraint(
            model_name="telemetrytarget",
            constraint=models.UniqueConstraint(fields=("station",), name="telemetry_target_station_uniq"),
        ),
        migrations.AddConstraint(
            model_name="telemetrytarget",
            constraint=models.UniqueConstraint(fields=("bench",), name="telemetry_target_bench_uniq"),
        ),
        migrations.AddConstraint(
            model_name="telemetrytarget",
            constraint=models.UniqueConstraint(fields=("equipment",), name="telemetry_target_equipment_uniq"),
        ),
        migrations.AddIndex(
            model_name="telemetrylatest",
            index=models.Index(fields=["metric", "observed_at"], name="telemetry_latest_metric_idx"),
        ),
        migrations.AddConstraint(
            model_name="telemetrylatest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "ok"), ("value__isnull", False)),
                    models.Q(
                        models.Q(("status", "ok"), _negated=True),
                        ("value__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="telemetry_latest_value_matches_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrylatest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("metric_id", "humidity_percent"), _negated=True),
                    ("value__isnull", True),
                    models.Q(("value__gte", 0), ("value__lte", 100)),
                    _connector="OR",
                ),
                name="telemetry_latest_humidity_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrylatest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("metric_id", "temperature_c"), _negated=True),
                    ("value__isnull", True),
                    ("value__gte", -273.15),
                    _connector="OR",
                ),
                name="telemetry_latest_temperature_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrylatest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("metric_id", "power_w"), _negated=True),
                    ("value__isnull", True),
                    ("value__gte", 0),
                    _connector="OR",
                ),
                name="telemetry_latest_power_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrydevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("role", "gateway"),
                        ("kind__in", ("room_host", "station_pc", "equipment_agent")),
                    ),
                    models.Q(("role", "source"), ("kind__in", ("modbus_tcp",))),
                    _connector="OR",
                ),
                name="telemetry_device_kind_matches_role",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrydevice",
            constraint=models.CheckConstraint(
                condition=models.Q(("device_uid", ""), _negated=True),
                name="telemetry_device_uid_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrydevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("state", "discovered"),
                    ("equipment__isnull", False),
                    _connector="OR",
                ),
                name="telemetry_device_claimed_has_equipment",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrydevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("role", "gateway"),
                    ("state", "discovered"),
                    ("installed_at__isnull", False),
                    _connector="OR",
                ),
                name="telemetry_source_claimed_installed",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrydevice",
            constraint=models.CheckConstraint(
                condition=models.Q(("role", "source"), ("installed_at__isnull", True), _connector="OR"),
                name="telemetry_gateway_not_installed",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrydevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("config_version_applied__isnull", True),
                    ("config_version_applied__lte", models.F("config_version")),
                    _connector="OR",
                ),
                name="telemetry_device_applied_version_known",
            ),
        ),
        migrations.AddConstraint(
            model_name="gatewayscopebinding",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("valid_to__isnull", True),
                    ("valid_to__gt", models.F("valid_from")),
                    _connector="OR",
                ),
                name="telemetry_scope_valid_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="gatewayscopebinding",
            constraint=models.CheckConstraint(
                condition=models.Q(("gateway_kind__in", ("room_host", "station_pc", "equipment_agent"))),
                name="telemetry_scope_gateway_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="gatewayscopebinding",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                expressions=[
                    ("gateway", "="),
                    (
                        core.labs.models.booking.base.TsTzRange(
                            "valid_from",
                            "valid_to",
                            django.contrib.postgres.fields.ranges.RangeBoundary(),
                        ),
                        "&&",
                    ),
                ],
                name="telemetry_scope_one_per_gateway",
            ),
        ),
        migrations.AddConstraint(
            model_name="gatewayscopebinding",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("gateway_kind", "room_host")),
                expressions=[
                    ("target", "="),
                    (
                        core.labs.models.booking.base.TsTzRange(
                            "valid_from",
                            "valid_to",
                            django.contrib.postgres.fields.ranges.RangeBoundary(),
                        ),
                        "&&",
                    ),
                ],
                name="telemetry_scope_one_room_host",
            ),
        ),
        migrations.AddIndex(
            model_name="channeltargetbinding",
            index=models.Index(
                condition=models.Q(("valid_to__isnull", True)),
                fields=["target"],
                name="telemetry_bind_target_open_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="channeltargetbinding",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("valid_to__isnull", True),
                    ("valid_to__gt", models.F("valid_from")),
                    _connector="OR",
                ),
                name="telemetry_channel_bind_valid_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="channeltargetbinding",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                expressions=[
                    ("channel", "="),
                    (
                        core.labs.models.booking.base.TsTzRange(
                            "valid_from",
                            "valid_to",
                            django.contrib.postgres.fields.ranges.RangeBoundary(),
                        ),
                        "&&",
                    ),
                ],
                name="telemetry_channel_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="station",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True)),
                fields=("sku",),
                name="labs_station_active_sku_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="station",
            constraint=models.CheckConstraint(
                condition=models.Q(("lifecycle_status__in", ["planned", "in_service", "retired"])),
                name="station_lifecycle_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="station",
            constraint=models.CheckConstraint(
                condition=models.Q(("access_policy__in", ["open", "restricted"])),
                name="station_access_policy_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="station",
            constraint=models.UniqueConstraint(
                condition=models.Q(("slot__isnull", False)),
                fields=("slot",),
                name="station_slot_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentproductmodel",
            index=models.Index(
                fields=["equipment_type", "manufacturer"],
                name="labs_equipm_equipme_496c23_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="equipmentproductmodel",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="equipment_model_name_trgm_idx",
                opclasses=["gin_trgm_ops"],
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentproductmodel",
            constraint=models.UniqueConstraint(
                models.F("manufacturer"),
                django.db.models.functions.text.Lower("name"),
                name="equipment_product_model_mfr_name_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentcategory",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="equipment_category_name_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="equipment",
            index=models.Index(fields=["serial_number"], name="equipment_serial_number_idx"),
        ),
        migrations.AddIndex(
            model_name="equipment",
            index=models.Index(fields=["kind", "deleted_at"], name="equipment_kind_deleted_idx"),
        ),
        migrations.AddIndex(
            model_name="equipment",
            index=models.Index(fields=["kind", "name"], name="equipment_kind_name_idx"),
        ),
        migrations.AddIndex(
            model_name="equipment",
            index=models.Index(
                condition=models.Q(("deleted_at__isnull", True)),
                fields=["kind", "name", "id"],
                name="equipment_active_kind_name_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True)),
                fields=("sku",),
                name="equipment_active_sku_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "lifecycle_state__in",
                        ["planned", "in_service", "transferred_out", "retired", "lost"],
                    )
                ),
                name="equipment_lifecycle_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="bench",
            index=models.Index(
                fields=["setup_location", "deleted_at"],
                name="bench_location_deleted_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="bench",
            index=models.Index(fields=["bench_group", "deleted_at"], name="bench_group_deleted_idx"),
        ),
        migrations.AddIndex(
            model_name="bench",
            index=models.Index(fields=["type", "deleted_at"], name="bench_type_deleted_idx"),
        ),
        migrations.AddConstraint(
            model_name="bench",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True)),
                fields=("sku",),
                name="labs_bench_active_sku_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="bench",
            constraint=models.CheckConstraint(
                condition=models.Q(("lifecycle_status__in", ["planned", "in_service", "retired"])),
                name="bench_lifecycle_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="computingprofile",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["os_name"],
                name="computing_os_name_idx",
                opclasses=("gin_trgm_ops",),
            ),
        ),
        migrations.AddConstraint(
            model_name="modbuschannelsettings",
            constraint=models.UniqueConstraint(
                fields=("source", "unit_id", "metric"),
                name="telemetry_modbus_channel_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="modbuschannelsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("unit_id__gte", 1), ("unit_id__lte", 247)),
                name="telemetry_modbus_unit_range",
            ),
        ),
        migrations.RunSQL(APPEND_ONLY_SQL, reverse_sql=APPEND_ONLY_REVERSE_SQL),
        migrations.RunPython(seed_requisition_priorities, unseed_requisition_priorities),
        migrations.RunPython(seed_metrics, remove_metrics),
    ]
