"""Initial Labs schema (ADR 005: one initial migration per app; ADR 010).

Regenerated 2026-12-18 with `makemigrations labs` on a blank database (none is deployed), replacing the folded
history of earlier 0001/0002/0003 files. Everything below is generated except these hand-written parts, kept
unchanged from the previous file:

- First: the pg_trgm and btree_gist extensions (reverse is a no-op because extensions are database-wide). The
  trigram indexes and the exclusion constraints (bookings, key bookings, rack positions) need them.
- Last, in this order: append-only and immutability triggers for requisition audit events, documents and goods
  receipts; the four default requisition priorities; the v1 telemetry metrics; the range-partitioned
  `labs_telemetryreading` table (the model is `managed = False`; partitions for the last 2 days and the next 7, a
  default partition, no foreign keys: an append-only snapshot written only by ingest,
  docs/proposals/environment-telemetry.md); the default telemetry thresholds and the `energy_wh` metric; the
  seeded currency list with its default (core/labs/features/currencies/docs/architecture.md); the default 5S
  checklist (core/labs/features/five_s_audit/docs/architecture.md).

The un-seed steps run deferred FK checks immediately so `migrate labs zero` can alter the tables afterwards.

Written plan (AGENTS.md rule 6), 2026-12-18: verified by migrating two blank databases, one with the previous
file and one with this one, and comparing `pg_dump --schema-only` (columns compared per table, since generated
order differs) and the seeded rows; `makemigrations --check` is clean; `migrate labs zero` and back succeeds.
A local database that applied the previous 0001 has the same schema and needs nothing. Rollback: restore the
previous file from git history and recreate the database.

2026-12-22: the 5S audit tables (generated, before the hand-written operations) and the default 5S checklist (last)
were added here instead of in new files, on the owner's request, since no database is deployed (ADR 005). A database
that applied an earlier version of this file must be dropped and recreated.

2026-12-26: `EquipmentConnection`, `BenchSetupTemplateConnection` and `Bench.setup_template` (generated, before the
hand-written operations) were added the same way; core/labs/features/equipment/docs/connections.md. The same applies: drop
and recreate a database that applied an earlier version of this file.
"""

import datetime
import uuid
from decimal import Decimal

import django.contrib.postgres.constraints
import django.contrib.postgres.fields
import django.contrib.postgres.fields.ranges
import django.contrib.postgres.indexes
import django.core.serializers.json
import django.core.validators
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.comparison
import django.db.models.functions.text
import django.db.models.manager
import django.utils.timezone
import model_utils.fields
from django.conf import settings
from django.db import migrations, models

import core.infrastructure.storage.uploads
import core.labs.models.auditing.five_s
import core.labs.models.booking.base
import core.labs.models.finance.billing
import core.labs.models.resource.equipment.assignment
import core.labs.models.resource.location.room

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


# --- Telemetry history (previously 0002_telemetry_history) ---

READING_SQL = """
CREATE TABLE labs_telemetryreading (
    id bigint GENERATED BY DEFAULT AS IDENTITY,
    observed_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    channel_id bigint NOT NULL,
    target_id bigint NOT NULL,
    metric_id varchar(64) NOT NULL,
    value numeric(14, 4) NOT NULL,
    room_id bigint NOT NULL,
    station_id bigint NULL,
    source_id bigint NOT NULL,
    gateway_id bigint NOT NULL,
    sample_id uuid NOT NULL,
    profile_version varchar(64) NOT NULL DEFAULT '',
    quality varchar(16) NOT NULL DEFAULT 'ok',
    PRIMARY KEY (observed_at, id),
    CONSTRAINT telemetry_reading_sample_uniq UNIQUE (channel_id, sample_id, observed_at),
    CONSTRAINT telemetry_reading_quality_valid CHECK (quality IN ('ok', 'suspect')),
    CONSTRAINT telemetry_reading_humidity_range CHECK (metric_id <> 'humidity_percent' OR value BETWEEN 0 AND 100),
    CONSTRAINT telemetry_reading_temperature_range CHECK (metric_id <> 'temperature_c' OR value >= -273.15),
    CONSTRAINT telemetry_reading_power_range CHECK (metric_id <> 'power_w' OR value >= 0)
) PARTITION BY RANGE (observed_at);
CREATE INDEX telemetry_reading_target_idx ON labs_telemetryreading (target_id, metric_id, observed_at DESC);
CREATE INDEX telemetry_reading_received_idx ON labs_telemetryreading (received_at);
CREATE INDEX telemetry_reading_room_idx ON labs_telemetryreading (room_id, observed_at DESC);
CREATE INDEX telemetry_reading_station_idx ON labs_telemetryreading (station_id, observed_at DESC)
    WHERE station_id IS NOT NULL;
CREATE TABLE labs_telemetryreading_default PARTITION OF labs_telemetryreading DEFAULT;
DO $$
DECLARE day date;
BEGIN
    FOR day IN SELECT generate_series((now() AT TIME ZONE 'UTC')::date - 2, (now() AT TIME ZONE 'UTC')::date + 7, '1 day')::date
    LOOP
        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS %I PARTITION OF labs_telemetryreading FOR VALUES FROM (%L) TO (%L)',
            'labs_telemetryreading_p' || to_char(day, 'YYYYMMDD'),
            day::timestamp AT TIME ZONE 'UTC',
            (day + 1)::timestamp AT TIME ZONE 'UTC'
        );
    END LOOP;
END $$;
"""

DEFAULT_THRESHOLDS = (
    # metric, relative_to, warning_high, critical_high: today's frontend values (config/rackThresholds.ts).
    ("temperature_c", "", "30", "50"),
    ("humidity_percent", "", "65", "75"),
    ("power_w", "power_capacity", "80", "95"),
)


def seed_thresholds(apps, schema_editor):
    MetricDefinition = apps.get_model("labs", "MetricDefinition")
    TelemetryThreshold = apps.get_model("labs", "TelemetryThreshold")
    for metric, relative_to, warning_high, critical_high in DEFAULT_THRESHOLDS:
        if MetricDefinition.objects.filter(pk=metric).exists():
            TelemetryThreshold.objects.get_or_create(
                metric_id=metric,
                target=None,
                defaults={"relative_to": relative_to, "warning_high": warning_high, "critical_high": critical_high},
            )


def unseed_thresholds(apps, schema_editor):
    apps.get_model("labs", "TelemetryThreshold").objects.filter(target=None).delete()
    # As in remove_metrics: run deferred FK checks before the schema changes that follow.
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


ENERGY_METRIC = {
    "name": "Active energy",
    "unit": "Wh",
    "combine": "sum",
    "value_min": Decimal("0"),
    "value_max": None,
    "kind": "counter",
    "aggregation": "delta",
    "decimals": 1,
    "is_active": True,
}


def seed_energy_metric(apps, schema_editor):
    apps.get_model("labs", "MetricDefinition").objects.update_or_create(key="energy_wh", defaults=ENERGY_METRIC)


def unseed_energy_metric(apps, schema_editor):
    if not apps.get_model("labs", "TelemetryChannel").objects.filter(metric_id="energy_wh").exists():
        apps.get_model("labs", "MetricDefinition").objects.filter(key="energy_wh").delete()
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


# The currencies the forms offered before the list existed, plus Vietnamese dong.
# (code, name, symbol, minor units shown)
CURRENCIES = (
    ("EUR", "Euro", "€", 2),
    ("USD", "US Dollar", "$", 2),
    ("GBP", "Pound Sterling", "£", 2),
    ("JPY", "Japanese Yen", "¥", 0),
    ("CHF", "Swiss Franc", "Fr", 2),
    ("VND", "Vietnamese Dong", "₫", 0),
)


def seed_currencies(apps, schema_editor):
    """Seed the currency list and mark the configured default (``LABS_DEFAULT_CURRENCY``, else EUR) with rate 1."""
    Currency = apps.get_model("labs", "Currency")
    manager = Currency.objects.using(schema_editor.connection.alias)
    for code, name, symbol, minor_units in CURRENCIES:
        manager.get_or_create(code=code, defaults={"name": name, "symbol": symbol, "minor_units": minor_units})
    default_code = getattr(settings, "LABS_DEFAULT_CURRENCY", "EUR")
    manager.get_or_create(code=default_code, defaults={"name": default_code})
    manager.filter(code=default_code).update(
        is_default=True, is_active=True, exchange_rate=1, rate_updated_at=django.utils.timezone.now()
    )


def unseed_currencies(apps, schema_editor):
    """Nothing to undo: the table is dropped by the reverse of CreateModel."""


# The default 5S checklist, "Embedded lab 5S" version 1, published: a starting point, in English and
# Vietnamese, that managers edit in the app.
# Each check: pillar, prompt, weight, is_critical, photo_rule, auto_source, guidance. Critical marks a safety check:
# one problem there rules out the band "good" and needs a photo; photos are optional everywhere else.
FIVE_S_TEMPLATE_CODE = "embedded-lab"
FIVE_S_CHECKS = (
    (
        "sort",
        "No unused equipment or cables on the benches / Không để thiết bị, dây cáp dư trên bàn",
        2,
        False,
        "never",
        "none",
        "Count each item that is not connected to anything.\nMỗi món không cắm vào đâu tính 1 lỗi.",
    ),
    (
        "sort",
        "Broken equipment is kept in its own area / Thiết bị hỏng để riêng một chỗ",
        2,
        False,
        "never",
        "none",
        "Count each broken device outside that area.\nMỗi thiết bị hỏng để lẫn chỗ khác tính 1 lỗi.",
    ),
    (
        "sort",
        "No rubbish, food or personal items on the benches / Không để rác, đồ ăn, đồ cá nhân trên bàn",
        1,
        False,
        "never",
        "none",
        "Count each item.\nMỗi món tính 1 lỗi.",
    ),
    (
        "set_in_order",
        "Equipment, boards and drawers have a label / Thiết bị, board, ngăn kéo đều có nhãn",
        2,
        False,
        "never",
        "none",
        "Count each missing or unreadable label, QR labels included.\nMỗi nhãn thiếu hoặc mờ, kể cả mã QR, tính 1 lỗi.",
    ),
    (
        "set_in_order",
        "Tools are put back after use / Dùng xong cất dụng cụ về chỗ cũ",
        1,
        False,
        "never",
        "none",
        "Count each tool left lying around.\nMỗi dụng cụ để bừa tính 1 lỗi.",
    ),
    (
        "set_in_order",
        "Cables are tidy and labelled / Dây cáp gọn gàng, có nhãn",
        1,
        False,
        "never",
        "none",
        "Count each loose or unlabelled cable.\nMỗi dây rối hoặc thiếu nhãn tính 1 lỗi.",
    ),
    (
        "set_in_order",
        "Keys and borrowed equipment are returned / Trả chìa khóa và đồ mượn đúng chỗ",
        1,
        False,
        "never",
        "none",
        "Count each one not returned after use.\nMỗi món dùng xong chưa trả tính 1 lỗi.",
    ),
    (
        "shine",
        "Benches, equipment and floor are clean / Bàn, thiết bị, sàn nhà sạch sẽ",
        2,
        False,
        "never",
        "none",
        "Count each dirty area.\nMỗi chỗ bẩn tính 1 lỗi.",
    ),
    (
        "shine",
        "Electronic waste and batteries are in the right bin / Bỏ pin và rác điện tử đúng thùng",
        3,
        True,
        "on_low",
        "none",
        "Count each item in the wrong bin.\nMỗi món bỏ sai thùng tính 1 lỗi.",
    ),
    (
        "shine",
        "The cleaning plan is signed / Lịch trực vệ sinh được ký đầy đủ",
        1,
        False,
        "never",
        "none",
        "Count each missing signature.\nMỗi lần chưa ký tính 1 lỗi.",
    ),
    (
        "standardize",
        "Walkways, exits, extinguishers and emergency stops are clear / Lối đi, lối thoát hiểm, bình chữa cháy, nút dừng khẩn cấp không bị che chắn",
        3,
        True,
        "on_low",
        "none",
        "Count each one that is blocked.\nMỗi chỗ bị che chắn tính 1 lỗi.",
    ),
    (
        "standardize",
        "Power cables, power strips, power supplies and batteries are safe / Dây điện, ổ cắm, bộ nguồn, pin an toàn",
        3,
        True,
        "on_low",
        "none",
        "Count each one that is damaged, overloaded or set wrongly.\nMỗi món bị hư, quá tải hoặc cài sai tính 1 lỗi.",
    ),
    (
        "standardize",
        "The soldering place is safe / Khu vực hàn an toàn",
        3,
        True,
        "on_low",
        "none",
        "Count each iron left on or out of its stand, and each fume fan that does not work. N/A if there is no soldering here.\nMỗi mỏ hàn quên tắt hoặc không gác lên giá, mỗi quạt hút khói bị hỏng tính 1 lỗi. Không có khu hàn thì chọn N/A.",
    ),
    (
        "standardize",
        "Boards are protected from static (ESD) / Board được bảo vệ chống tĩnh điện (ESD)",
        2,
        False,
        "never",
        "none",
        "Count each open board without an ESD mat or bag.\nMỗi board để trần, không có thảm hoặc túi ESD, tính 1 lỗi.",
    ),
    (
        "standardize",
        "Measuring equipment is inside its calibration date / Thiết bị đo còn hạn hiệu chuẩn",
        2,
        False,
        "never",
        "calibration",
        "Count each missing or expired sticker. N/A if there is none here.\nMỗi thiết bị hết hạn hoặc mất tem tính 1 lỗi. Không có thiết bị đo thì chọn N/A.",
    ),
    (
        "standardize",
        "Screens are locked and documents put away when people leave / Rời bàn thì khóa màn hình, cất tài liệu",
        2,
        False,
        "never",
        "none",
        "Count each unlocked screen and each document left out with nobody there.\nMỗi màn hình chưa khóa hoặc tài liệu bỏ quên tính 1 lỗi.",
    ),
    (
        "standardize",
        "Cabinets with a lock are locked / Tủ có khóa phải được khóa",
        2,
        False,
        "never",
        "none",
        "Count each one left unlocked with nobody there, or with the key in it.\nMỗi tủ không khóa khi không có ai, hoặc còn cắm chìa, tính 1 lỗi.",
    ),
    (
        "sustain",
        "Problems from the last audit are fixed / Lỗi lần trước đã khắc phục xong",
        2,
        False,
        "never",
        "previous_fixes",
        "Count each one that is still open or is back. N/A at the first audit.\nMỗi lỗi chưa sửa hoặc bị lại tính 1 lỗi. Lần đầu thì chọn N/A.",
    ),
    (
        "sustain",
        "Benches are tidy after use / Làm xong dọn bàn gọn gàng",
        2,
        False,
        "never",
        "none",
        "Count each untidy bench with nobody working there.\nMỗi bàn bừa bộn mà không có ai làm tính 1 lỗi.",
    ),
    (
        "sustain",
        "People know the lab rules / Mọi người nắm nội quy lab",
        1,
        False,
        "never",
        "none",
        "Ask five people. Count each one who does not know them.\nHỏi 5 người, mỗi người không nắm tính 1 lỗi.",
    ),
)


def seed_five_s_template(apps, schema_editor):
    FiveSTemplate = apps.get_model("labs", "FiveSTemplate")
    FiveSTemplateVersion = apps.get_model("labs", "FiveSTemplateVersion")
    FiveSCheck = apps.get_model("labs", "FiveSCheck")
    if FiveSTemplate.objects.filter(code=FIVE_S_TEMPLATE_CODE).exists():
        return
    template = FiveSTemplate.objects.create(
        code=FIVE_S_TEMPLATE_CODE,
        name="Embedded lab 5S",
        description="Starting checklist for an embedded lab, for on-site and remote work. Edit it to fit your lab.",
        target_kinds=["room", "station", "bench"],
        is_active=True,
    )
    version = FiveSTemplateVersion.objects.create(
        template=template,
        version=1,
        status="published",
        good_from=80,
        poor_below=60,
        photo_threshold=4,
        require_overview_photo=False,
        published_at=django.utils.timezone.now(),
    )
    positions: dict[str, int] = {}
    rows = []
    for pillar, prompt, weight, is_critical, photo_rule, auto_source, guidance in FIVE_S_CHECKS:
        positions[pillar] = positions.get(pillar, 0) + 1
        rows.append(
            FiveSCheck(
                version=version,
                pillar=pillar,
                position=positions[pillar],
                prompt=prompt,
                guidance=guidance,
                weight=weight,
                photo_rule=photo_rule,
                is_critical=is_critical,
                auto_source=auto_source,
            )
        )
    FiveSCheck.objects.bulk_create(rows)


def remove_five_s_template(apps, schema_editor):
    FiveSTemplate = apps.get_model("labs", "FiveSTemplate")
    FiveSAudit = apps.get_model("labs", "FiveSAudit")
    template = FiveSTemplate.objects.filter(code=FIVE_S_TEMPLATE_CODE).first()
    if template is None or FiveSAudit.objects.filter(template_version__template=template).exists():
        return
    for version in template.versions.all():
        version.checks.all().delete()
        version.delete()
    template.delete()
    # As in remove_metrics: run deferred FK checks before the schema changes that follow.
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("contenttypes", "0002_remove_content_type_name"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunSQL("CREATE EXTENSION IF NOT EXISTS pg_trgm;", reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL("CREATE EXTENSION IF NOT EXISTS btree_gist;", reverse_sql=migrations.RunSQL.noop),
        migrations.CreateModel(
            name="TelemetryReading",
            fields=[
                (
                    "pk",
                    models.CompositePrimaryKey(
                        "observed_at",
                        "id",
                        blank=True,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("id", models.BigIntegerField()),
                ("observed_at", models.DateTimeField()),
                ("received_at", models.DateTimeField()),
                ("value", models.DecimalField(decimal_places=4, max_digits=14)),
                ("sample_id", models.UUIDField()),
                (
                    "profile_version",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "quality",
                    models.CharField(
                        choices=[("ok", "OK"), ("suspect", "Suspect")],
                        default="ok",
                        max_length=16,
                    ),
                ),
            ],
            options={
                "db_table": "labs_telemetryreading",
                "managed": False,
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
                        verbose_name="LOG label",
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
                    "calibration_interval_months",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        help_text="How often the unit is calibrated; proposes the next due date when a calibration is recorded. Empty: calibrated when needed. Only set while calibration is required.",
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(120),
                        ],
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_owned_resources",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "equipment",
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("size",),
            },
        ),
        migrations.CreateModel(
            name="KeyLocker",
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
                ("name", models.CharField(max_length=100, unique=True)),
                ("location", models.CharField(blank=True, default="", max_length=120)),
            ],
            options={
                "ordering": ("name", "id"),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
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
                (
                    "poll_interval_s",
                    models.PositiveIntegerField(
                        default=10,
                        help_text="Gateways: how often it polls its sources (seconds); sent in its configuration.",
                    ),
                ),
                (
                    "push_interval_s",
                    models.PositiveIntegerField(
                        default=10,
                        help_text="Gateways: how often it sends readings (seconds); sent in its configuration.",
                    ),
                ),
                (
                    "connectivity",
                    models.CharField(
                        choices=[
                            ("online", "Online"),
                            ("stale", "Stale"),
                            ("offline", "Offline"),
                            ("unknown", "Unknown"),
                        ],
                        default="unknown",
                        help_text="Last connectivity published (health sweep); the live value is derived on read.",
                        max_length=16,
                    ),
                ),
                (
                    "connectivity_changed_at",
                    models.DateTimeField(blank=True, null=True),
                ),
                (
                    "scan_requested_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Sources: staff asked its gateway to probe it; cleared when a probe arrives.",
                        null=True,
                    ),
                ),
                (
                    "last_probe",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Sources: kind-specific probe findings (Modbus: unit IDs that answered).",
                    ),
                ),
                ("last_probe_at", models.DateTimeField(blank=True, null=True)),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
            ],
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
                (
                    "surface_width_mm",
                    models.IntegerField(
                        blank=True,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(10000),
                        ],
                    ),
                ),
                (
                    "surface_depth_mm",
                    models.IntegerField(
                        blank=True,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(10000),
                        ],
                    ),
                ),
                (
                    "shelf_count",
                    models.PositiveSmallIntegerField(
                        db_default=0,
                        default=0,
                        validators=[django.core.validators.MaxValueValidator(4)],
                    ),
                ),
                (
                    "layout_version",
                    models.PositiveIntegerField(db_default=0, default=0, editable=False),
                ),
                (
                    "rack_unit",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(60),
                        ],
                    ),
                ),
                (
                    "rack_unit_height",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(60),
                        ],
                    ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_owned_resources",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "benches",
                "ordering": ("sku",),
            },
        ),
        migrations.CreateModel(
            name="BenchBookingSeries",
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
                ("reason", models.TextField(blank=True, default="")),
                (
                    "weekdays",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.PositiveSmallIntegerField(),
                        help_text="ISO weekdays the series repeats on: 1 = Monday ... 7 = Sunday.",
                        size=None,
                    ),
                ),
                (
                    "interval_weeks",
                    models.PositiveSmallIntegerField(default=1, help_text="1 = every week, 2 = every other week."),
                ),
                (
                    "starts_on",
                    models.DateField(help_text="First date the rule may produce, in time_zone."),
                ),
                (
                    "ends_on",
                    models.DateField(help_text="Last date the rule may produce, in time_zone (inclusive)."),
                ),
                ("start_time", models.TimeField()),
                ("end_time", models.TimeField()),
                ("time_zone", models.CharField(max_length=64)),
                ("idempotency_key", models.UUIDField(blank=True, null=True)),
                (
                    "request_hash",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "bench",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="booking_series",
                        to="labs.bench",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("-created",),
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
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="approved_%(class)ss",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "bench",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bookings",
                        to="labs.bench",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "requester",
                    models.ForeignKey(
                        blank=True,
                        help_text="Who the booking is for. Defaults to the creator when empty (booking on behalf of someone else).",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="requested_%(class)ss",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "series",
                    models.ForeignKey(
                        blank=True,
                        help_text="The recurring series this booking was created from, if any.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bookings",
                        to="labs.benchbookingseries",
                    ),
                ),
            ],
            options={
                "ordering": ("-starts_at", "-created"),
                "abstract": False,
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
                (
                    "bench",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slot_watches",
                        to="labs.bench",
                    ),
                ),
                (
                    "target_booking",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="followers",
                        to="labs.benchbooking",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bench_slot_watches",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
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
                (
                    "booking",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slot_watch_notifications",
                        to="labs.benchbooking",
                    ),
                ),
                (
                    "recipient",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bench_slot_notifications",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "watch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="notifications",
                        to="labs.benchslotwatch",
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.CreateModel(
            name="BenchSetupTemplate",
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
                ("is_active", models.BooleanField(db_index=True, default=True)),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "bench_type",
                    models.ForeignKey(
                        blank=True,
                        help_text="The kind of bench this set-up is for; optional.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="setup_templates",
                        to="labs.benchtype",
                    ),
                ),
            ],
            options={
                "ordering": ("name", "pk"),
            },
        ),
        migrations.CreateModel(
            name="BenchBookingLimit",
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
                    "max_horizon_days",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        help_text="How many days ahead a booking may start.",
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "max_active_bookings",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        help_text="Upcoming or running bookings one person may hold on benches this rule covers.",
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "max_hours_per_week",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        help_text="Booked hours one person may hold per calendar week (Monday to Sunday, local time).",
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "bench_type",
                    models.OneToOneField(
                        blank=True,
                        help_text="Empty: the default for benches whose type has no row of its own.",
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="booking_limit",
                        to="labs.benchtype",
                    ),
                ),
            ],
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
        migrations.CreateModel(
            name="BookingCalendarFeed",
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
                ("token_hash", models.CharField(max_length=64, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="booking_calendar_feed",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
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
                "constraints": [
                    models.UniqueConstraint(
                        fields=(
                            "resource_kind",
                            "period_start",
                            "period_end",
                            "granularity",
                            "source",
                        ),
                        name="labs_booking_outcome_period_source_uniq",
                    )
                ],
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
                "constraints": [
                    models.UniqueConstraint(
                        fields=("period_start", "period_end", "granularity", "source"),
                        name="labs_booking_volume_observation_period_source_uniq",
                    )
                ],
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "Cities",
                "ordering": ("country__code", "name"),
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
                (
                    "latitude",
                    models.DecimalField(
                        blank=True,
                        decimal_places=6,
                        help_text="WGS 84 latitude, -90 to 90. Set together with the longitude; empty = not on the site map.",
                        max_digits=8,
                        null=True,
                    ),
                ),
                (
                    "longitude",
                    models.DecimalField(
                        blank=True,
                        decimal_places=6,
                        help_text="WGS 84 longitude, -180 to 180. Set together with the latitude.",
                        max_digits=9,
                        null=True,
                    ),
                ),
                (
                    "timezone",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="IANA name of the local time zone, e.g. Asia/Ho_Chi_Minh. Empty = not recorded.",
                        max_length=64,
                        validators=[core.labs.models.resource.location.room.validate_timezone],
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "city",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="buildings",
                        to="labs.city",
                    ),
                ),
            ],
            options={
                "ordering": ("city__name", "name"),
            },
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
                (
                    "computing",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="activity",
                        to="labs.equipment",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "computing activities",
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "Countries",
            },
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
        migrations.CreateModel(
            name="Currency",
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
                    "code",
                    models.CharField(
                        help_text="ISO 4217 code, e.g. EUR, USD, VND.",
                        max_length=3,
                        unique=True,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{3}$",
                                "Use a three-letter upper-case ISO 4217 code, e.g. EUR.",
                            )
                        ],
                    ),
                ),
                (
                    "name",
                    models.CharField(help_text="Display name, e.g. Euro.", max_length=64),
                ),
                (
                    "symbol",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Display symbol, e.g. €.",
                        max_length=8,
                    ),
                ),
                (
                    "minor_units",
                    models.PositiveSmallIntegerField(
                        default=2,
                        help_text="Decimal places shown for amounts (ISO 4217 minor units): 2 for EUR, 0 for JPY and VND.",
                        validators=[django.core.validators.MaxValueValidator(2)],
                    ),
                ),
                (
                    "exchange_rate",
                    models.DecimalField(
                        blank=True,
                        decimal_places=8,
                        help_text="Units of this currency per 1 unit of the default currency (e.g. 27500 for VND when EUR is default). Display conversion only; leave empty to never convert this currency.",
                        max_digits=20,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("1E-8"))],
                    ),
                ),
                (
                    "rate_source",
                    models.CharField(
                        choices=[
                            ("feed", "Daily feed"),
                            (
                                "manual",
                                "Entered by an administrator (the feed leaves it alone)",
                            ),
                        ],
                        default="feed",
                        help_text="Daily feed: updated from the exchange-rate API each day. Manual: keeps the rate typed here.",
                        max_length=8,
                    ),
                ),
                (
                    "rate_updated_at",
                    models.DateTimeField(blank=True, editable=False, null=True),
                ),
                (
                    "is_active",
                    models.BooleanField(
                        default=True,
                        help_text="Offered for new requisitions and expenses.",
                    ),
                ),
                (
                    "is_default",
                    models.BooleanField(
                        default=False,
                        help_text="Used when a record is created without a currency.",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name_plural": "currencies",
                "ordering": ("-is_default", "code"),
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("code__regex", "^[A-Z]{3}$")),
                        name="currency_code_iso_format",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("minor_units__lte", 2)),
                        name="currency_minor_units_lte_2",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("is_default", True)),
                        fields=("is_default",),
                        name="currency_single_default",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("is_default", False), ("is_active", True), _connector="OR"),
                        name="currency_default_is_active",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("exchange_rate__isnull", True),
                            ("exchange_rate__gt", 0),
                            _connector="OR",
                        ),
                        name="currency_exchange_rate_positive",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("is_default", False), ("exchange_rate", 1), _connector="OR"),
                        name="currency_default_rate_is_one",
                    ),
                ],
            },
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
                (
                    "computing",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="deviceobservationbatch_set",
                        related_query_name="deviceobservationbatch",
                        to="labs.equipment",
                    ),
                ),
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
                (
                    "computing",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="deviceobservationcursor_set",
                        related_query_name="deviceobservationcursor",
                        to="labs.equipment",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("key", "-version"),
            },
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
                (
                    "storage_compartment",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Compartment ID (drawer, shelf, locker, tray) within a storage station.",
                        max_length=64,
                    ),
                ),
                ("layout_x_mm", models.IntegerField(blank=True, null=True)),
                ("layout_y_mm", models.IntegerField(blank=True, null=True)),
                ("layout_level", models.SmallIntegerField(blank=True, null=True)),
                (
                    "layout_rotation_deg",
                    models.SmallIntegerField(db_default=0, default=0),
                ),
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
                (
                    "rack_mount_type",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("rails", "Rails"),
                            ("shelf", "Shelf"),
                            ("ears", "Ears"),
                            ("zero_u", "0U side channel"),
                        ],
                        default="",
                        max_length=8,
                    ),
                ),
                (
                    "rack_zero_u_side",
                    models.CharField(
                        blank=True,
                        choices=[("left", "Left"), ("right", "Right")],
                        default="",
                        max_length=8,
                    ),
                ),
                (
                    "rack_depth_mm",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                (
                    "rack_shelf_offset_mm",
                    models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                ("assigned_at", models.DateTimeField()),
                ("unassigned_at", models.DateTimeField(blank=True, null=True)),
                (
                    "bench",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="equipment_assignments",
                        to="labs.bench",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bench_assignments",
                        to="labs.equipment",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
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
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="approved_%(class)ss",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bookings",
                        to="labs.equipment",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "requester",
                    models.ForeignKey(
                        blank=True,
                        help_text="Who the booking is for. Defaults to the creator when empty (booking on behalf of someone else).",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="requested_%(class)ss",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-starts_at", "-created"),
                "abstract": False,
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
                (
                    "booking",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="notifications",
                        to="labs.benchbooking",
                    ),
                ),
                (
                    "recipient",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="booking_notifications",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "equipment_booking",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="notifications",
                        to="labs.equipmentbooking",
                    ),
                ),
            ],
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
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
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="equipment_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events",
                        to="labs.equipment",
                    ),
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
                (
                    "computing",
                    models.ForeignKey(
                        blank=True,
                        help_text="Only for IDs valid on one computer (port-bound PnP IDs): that computing unit.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scoped_hardware_ids",
                        to="labs.equipment",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="hardware_ids",
                        to="labs.equipment",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.AddField(
            model_name="equipment",
            name="interfaces",
            field=models.ManyToManyField(blank=True, related_name="equipment", to="labs.equipmentinterface"),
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
                (
                    "computing",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="device_connections",
                        to="labs.equipment",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="observed_connections",
                        to="labs.equipment",
                    ),
                ),
                (
                    "interface",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="deviceconnection_set",
                        related_query_name="deviceconnection",
                        to="labs.equipmentinterface",
                    ),
                ),
            ],
            options={
                "ordering": ("collector_key", "observation_key", "pk"),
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
                (
                    "category",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="kinds",
                        to="labs.equipmentcategory",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("category__name", "name"),
            },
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
                (
                    "borrower",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="equipment_loan_batches",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="equipment_loan_batches_created",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-created", "-id"),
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
                (
                    "booking",
                    models.OneToOneField(
                        blank=True,
                        help_text="The booking this loan fulfils; empty for custody that is not a booking.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="loan",
                        to="labs.equipmentbooking",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="loans",
                        to="labs.equipment",
                    ),
                ),
                (
                    "handed_over_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="equipment_loans_handed_over",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "received_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="equipment_loans_received",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="loans",
                        to="labs.equipmentloanbatch",
                    ),
                ),
            ],
            options={
                "ordering": ("-handed_over_at", "-id"),
            },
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
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reminders",
                        to="labs.equipmentloanbatch",
                    ),
                ),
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
                (
                    "categories",
                    models.ManyToManyField(
                        blank=True,
                        related_name="manufacturers",
                        to="labs.equipmentcategory",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
                (
                    "width_mm",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Published width, side to side (mm).",
                        null=True,
                    ),
                ),
                (
                    "depth_mm",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Published depth, front to back (mm).",
                        null=True,
                    ),
                ),
                (
                    "height_mm",
                    models.PositiveIntegerField(blank=True, help_text="Published height (mm).", null=True),
                ),
                (
                    "size_reference",
                    models.URLField(
                        blank=True,
                        default="",
                        help_text="Datasheet or manufacturer page the size comes from.",
                        max_length=500,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "manufacturer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="product_models",
                        to="labs.equipmentmanufacturer",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "kind",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="types",
                        to="labs.equipmentkind",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("kind__category__name", "kind__name", "name"),
            },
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
        migrations.CreateModel(
            name="BenchSetupTemplateItem",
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
                ("position", models.PositiveSmallIntegerField(default=0)),
                (
                    "label",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Shown instead of the criteria.",
                        max_length=255,
                    ),
                ),
                ("quantity", models.PositiveSmallIntegerField(default=1)),
                ("is_optional", models.BooleanField(default=False)),
                (
                    "template",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="items",
                        to="labs.benchsetuptemplate",
                    ),
                ),
                (
                    "category",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.equipmentcategory",
                    ),
                ),
                (
                    "kind",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.equipmentkind",
                    ),
                ),
                (
                    "manufacturer",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.equipmentmanufacturer",
                    ),
                ),
                (
                    "product_model",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.equipmentproductmodel",
                    ),
                ),
                (
                    "equipment_type",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.equipmenttype",
                    ),
                ),
            ],
            options={
                "ordering": ("template_id", "position", "pk"),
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
                (
                    "computing",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="expected_devices",
                        to="labs.equipment",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="expected_on",
                        to="labs.equipment",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "resource_type",
                    models.ForeignKey(
                        limit_choices_to=models.Q(
                            ("app_label__in", {"labs"}),
                            (
                                "model__in",
                                {"bench", "equipment", "license", "room", "station"},
                            ),
                        ),
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="expenses",
                        to="contenttypes.contenttype",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "expense",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="payments",
                        to="labs.expense",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("-paid_at", "-id"),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "department",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="groups",
                        to="labs.department",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
        migrations.CreateModel(
            name="KeyBooking",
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
                ("starts_at", models.DateTimeField()),
                ("ends_at", models.DateTimeField()),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                (
                    "owner",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="key_bookings",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("starts_at", "id"),
            },
        ),
        migrations.CreateModel(
            name="KeyLoan",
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
                ("holder_name", models.CharField(max_length=150)),
                ("checked_out_at", models.DateTimeField()),
                ("due_at", models.DateTimeField()),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "close_reason",
                    models.CharField(
                        blank=True,
                        choices=[("returned", "Returned"), ("lost", "Lost")],
                        default="",
                        max_length=8,
                    ),
                ),
                (
                    "booking",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="loan",
                        to="labs.keybooking",
                    ),
                ),
                (
                    "holder",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="key_loans",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-checked_out_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="KeyLockerDevice",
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
                    "vendor",
                    models.CharField(
                        choices=[("simulator", "Simulator"), ("cykeo", "Cykeo")],
                        max_length=20,
                    ),
                ),
                ("external_id", models.CharField(max_length=100)),
                (
                    "mode",
                    models.CharField(
                        choices=[
                            ("disabled", "Disabled: reports are refused"),
                            (
                                "observe",
                                "Observe: reports are stored and evaluated, custody is not changed",
                            ),
                            (
                                "apply",
                                "Apply: matching reports open and close checkouts",
                            ),
                        ],
                        default="observe",
                        max_length=10,
                    ),
                ),
                (
                    "poll_cursor",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Vendor cursor after the last stored event (polling).",
                        max_length=200,
                    ),
                ),
                ("last_sequence", models.BigIntegerField(blank=True, null=True)),
                (
                    "last_event_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Device time of the latest report.",
                        null=True,
                    ),
                ),
                (
                    "last_received_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Server time of the latest report.",
                        null=True,
                    ),
                ),
                (
                    "locker",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="device",
                        to="labs.keylocker",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="KeyDeviceObservation",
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
                ("external_event_id", models.CharField(max_length=100)),
                ("sequence", models.BigIntegerField(blank=True, null=True)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("key_removed", "Key removed"),
                            ("key_returned", "Key returned"),
                            ("door_opened", "Door opened"),
                            ("door_closed", "Door closed"),
                            ("access_denied", "Access denied"),
                            ("online", "Device online"),
                            ("offline", "Device offline"),
                            ("other", "Other"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "external_slot",
                    models.CharField(blank=True, default="", max_length=50),
                ),
                ("tag", models.CharField(blank=True, default="", max_length=100)),
                (
                    "external_person",
                    models.CharField(blank=True, default="", max_length=100),
                ),
                ("occurred_at", models.DateTimeField(help_text="Device clock.")),
                (
                    "received_at",
                    models.DateTimeField(help_text="Server clock when stored."),
                ),
                ("payload_hash", models.CharField(max_length=64)),
                (
                    "payload",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        encoder=django.core.serializers.json.DjangoJSONEncoder,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("applied", "Applied"),
                            ("observed", "Observed only"),
                            ("ignored", "No custody change"),
                            ("needs_review", "Needs review"),
                            ("resolved", "Resolved by an operator"),
                        ],
                        default="pending",
                        max_length=15,
                    ),
                ),
                ("outcome", models.CharField(blank=True, default="", max_length=40)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "resolution_note",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                (
                    "resolved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="resolved_key_observations",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "loan",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="observations",
                        to="labs.keyloan",
                    ),
                ),
                (
                    "device",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="observations",
                        to="labs.keylockerdevice",
                    ),
                ),
            ],
            options={
                "ordering": ("occurred_at", "sequence", "id"),
            },
        ),
        migrations.CreateModel(
            name="KeyPersonBinding",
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
                    "vendor",
                    models.CharField(
                        choices=[("simulator", "Simulator"), ("cykeo", "Cykeo")],
                        max_length=20,
                    ),
                ),
                ("external_person", models.CharField(max_length=100)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="key_person_bindings",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="KeySlot",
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
                    "number",
                    models.PositiveSmallIntegerField(help_text="Position printed on the locker, starting at 1."),
                ),
                (
                    "locker",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slots",
                        to="labs.keylocker",
                    ),
                ),
            ],
            options={
                "ordering": ("locker", "number"),
            },
        ),
        migrations.CreateModel(
            name="KeyEvent",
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
                ("actor_name", models.CharField(max_length=150)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("locker_created", "Locker created"),
                            ("key_assigned", "Key assigned"),
                            ("key_updated", "Key updated"),
                            ("booked", "Booked"),
                            ("cancelled", "Booking cancelled"),
                            ("checked_out", "Checked out"),
                            ("returned", "Returned"),
                            ("lost", "Reported lost"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "holder_name",
                    models.CharField(blank=True, default="", max_length=150),
                ),
                (
                    "details",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        encoder=django.core.serializers.json.DjangoJSONEncoder,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "actor",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="key_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "locker",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events",
                        to="labs.keylocker",
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events",
                        to="labs.keyslot",
                    ),
                ),
            ],
            options={
                "ordering": ("-created_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="KeySlotBinding",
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
                ("external_slot", models.CharField(max_length=50)),
                (
                    "device",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="slot_bindings",
                        to="labs.keylockerdevice",
                    ),
                ),
                (
                    "slot",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="device_binding",
                        to="labs.keyslot",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="KeyWriteReceipt",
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
                ("key", models.CharField(max_length=36)),
                ("operation", models.CharField(max_length=40)),
                ("request_hash", models.CharField(max_length=64)),
                ("status_code", models.PositiveSmallIntegerField()),
                ("response_body", models.JSONField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField()),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="key_write_receipts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="LabKey",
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
                ("code", models.CharField(max_length=50, unique=True)),
                ("name", models.CharField(max_length=100)),
                ("category", models.CharField(blank=True, default="", max_length=40)),
                ("is_enabled", models.BooleanField(default=True)),
                (
                    "slot",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="key",
                        to="labs.keyslot",
                    ),
                ),
            ],
            options={
                "ordering": ("code",),
            },
        ),
        migrations.CreateModel(
            name="KeyTagBinding",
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
                    "vendor",
                    models.CharField(
                        choices=[("simulator", "Simulator"), ("cykeo", "Cykeo")],
                        max_length=20,
                    ),
                ),
                ("tag", models.CharField(max_length=100)),
                (
                    "key",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tag_binding",
                        to="labs.labkey",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="keyloan",
            name="key",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="loans",
                to="labs.labkey",
            ),
        ),
        migrations.AddField(
            model_name="keybooking",
            name="key",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="bookings",
                to="labs.labkey",
            ),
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
                "indexes": [
                    models.Index(
                        fields=["laboratory_identifier", "period_start"],
                        name="lab_availability_lab_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=(
                            "laboratory_identifier",
                            "period_start",
                            "period_end",
                            "granularity",
                            "source",
                        ),
                        name="labs_lab_availability_period_source_uniq",
                    )
                ],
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
                (
                    "visitor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="laboratory_visit_events",
                        to=settings.AUTH_USER_MODEL,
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="owned_lab_projects",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("project_name",),
            },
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
            model_name="benchbookingseries",
            name="project",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="bench_booking_series",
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
                (
                    "bench",
                    models.ForeignKey(
                        blank=True,
                        help_text="The bench the computer was placed on at login time.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="session_logs",
                        to="labs.bench",
                    ),
                ),
                (
                    "booking",
                    models.ForeignKey(
                        blank=True,
                        help_text="The verified booking; set only when the access type is booked.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="session_logs",
                        to="labs.benchbooking",
                    ),
                ),
                (
                    "computing_equipment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="session_logs",
                        to="labs.equipment",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        blank=True,
                        help_text="The app user whose username matches the remote login name.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="lab_session_logs",
                        to=settings.AUTH_USER_MODEL,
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "department",
                    models.ForeignKey(
                        blank=True,
                        help_text="Owning department.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_department_resources",
                        to="labs.department",
                    ),
                ),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        help_text="Owning team; must belong to the selected department.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_resources",
                        to="labs.group",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_owned_resources",
                        to=settings.AUTH_USER_MODEL,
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
                (
                    "license",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="alerts",
                        to="labs.license",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="license_assignments",
                        to="labs.equipment",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "license",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="equipment_assignments",
                        to="labs.license",
                    ),
                ),
            ],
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "verbose_name_plural": "License categories",
                "ordering": ("name",),
                "abstract": False,
            },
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
        migrations.CreateModel(
            name="AuditSession",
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
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("title", models.CharField(max_length=160)),
                ("notes", models.TextField(blank=True, default="")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("in_progress", "In progress"),
                            ("completed", "Completed"),
                            ("cancelled", "Cancelled"),
                        ],
                        db_index=True,
                        default="in_progress",
                        max_length=16,
                    ),
                ),
                (
                    "scope_kind",
                    models.CharField(
                        choices=[
                            ("container", "Space / setup"),
                            ("filter", "Category / group"),
                            ("custom", "Selected resources"),
                            ("all", "All inventory"),
                        ],
                        db_index=True,
                        max_length=16,
                    ),
                ),
                (
                    "include_descendants",
                    models.BooleanField(
                        default=True,
                        help_text="Expand container roots (or selected container resources) to include nested children.",
                    ),
                ),
                (
                    "include_licenses",
                    models.BooleanField(
                        default=True,
                        help_text="Include licenses actively assigned to equipment in the audited subtree.",
                    ),
                ),
                (
                    "resource_types",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(
                            choices=[
                                ("equipment", "Equipment"),
                                ("bench", "Bench"),
                                ("station", "Station"),
                                ("room", "Room"),
                                ("license", "License"),
                            ],
                            max_length=16,
                        ),
                        blank=True,
                        default=list,
                        size=None,
                    ),
                ),
                (
                    "include_inactive",
                    models.BooleanField(
                        default=False,
                        help_text="Include retired, lost, planned, or transferred-out resources in expected scope.",
                    ),
                ),
                ("started_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "idempotency_key",
                    models.CharField(blank=True, editable=False, max_length=128, null=True),
                ),
                (
                    "request_hash",
                    models.CharField(blank=True, default="", editable=False, max_length=64),
                ),
                (
                    "completed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="completed_audit_sessions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="owned_audit_sessions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "source_session",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="followup_sessions",
                        to="labs.auditsession",
                    ),
                ),
                (
                    "started_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="started_audit_sessions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "root_bench",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.bench",
                    ),
                ),
                (
                    "bench_group",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.benchgroup",
                    ),
                ),
                (
                    "root_building",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.building",
                    ),
                ),
                (
                    "department",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.department",
                    ),
                ),
                (
                    "equipment_category",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.equipmentcategory",
                    ),
                ),
                (
                    "equipment_kind",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.equipmentkind",
                    ),
                ),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.group",
                    ),
                ),
                (
                    "license_category",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_sessions",
                        to="labs.licensecategory",
                    ),
                ),
            ],
            options={
                "ordering": ("-started_at", "-id"),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "expected_licenses",
                    models.ManyToManyField(
                        blank=True,
                        help_text="Licenses this check should find; one no run reports is flagged missing.",
                        related_name="expecting_checks",
                        to="labs.license",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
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
                (
                    "computing",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="license_check_runs",
                        to="labs.equipment",
                    ),
                ),
                (
                    "license_check",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="runs",
                        to="labs.licensecheck",
                    ),
                ),
            ],
            options={
                "ordering": ("-received_at", "-pk"),
            },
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
                (
                    "carrier_equipment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="carried_license_observations",
                        to="labs.equipment",
                    ),
                ),
                (
                    "computing",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="license_observations",
                        to="labs.equipment",
                    ),
                ),
                (
                    "last_run",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.licensecheckrun",
                    ),
                ),
                (
                    "license",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="observations",
                        to="labs.license",
                    ),
                ),
                (
                    "license_check",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="observations",
                        to="labs.licensecheck",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "license",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="status_records",
                        to="labs.license",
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
                "abstract": False,
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("value_min__isnull", True),
                            ("value_max__isnull", True),
                            ("value_min__lte", models.F("value_max")),
                            _connector="OR",
                        ),
                        name="telemetry_metric_range_ordered",
                    ),
                    models.CheckConstraint(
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
                    models.CheckConstraint(
                        condition=models.Q(("decimals__lte", 6)),
                        name="telemetry_metric_decimals_max",
                    ),
                ],
            },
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
                (
                    "computer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="monitoring_events",
                        to="labs.equipment",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
                (
                    "project",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="usage_observations",
                        to="labs.labproject",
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
                    "source_name",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Internal transfer: a team or person outside Lab Mango the goods come from (typed in).",
                        max_length=255,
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
                            ("returned", "Returned to lender"),
                        ],
                        default="draft",
                        max_length=20,
                    ),
                ),
                ("notes", models.TextField(blank=True, default="")),
                ("version", models.PositiveIntegerField(default=1)),
                (
                    "amendment_number",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="How many times the order was amended after it was committed (0: never).",
                    ),
                ),
                (
                    "returned_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Loan channel: when the equipment was handed back to the lender.",
                        null=True,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "source_department",
                    models.ForeignKey(
                        blank=True,
                        help_text="Internal transfer: the department the goods come from (required before the transfer is approved).",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.department",
                    ),
                ),
                (
                    "source_group",
                    models.ForeignKey(
                        blank=True,
                        help_text="Internal transfer: the group of the source department the goods come from (optional).",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="labs.group",
                    ),
                ),
                (
                    "source_user",
                    models.ForeignKey(
                        blank=True,
                        help_text="Internal transfer: the Lab Mango user the goods come from.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-request_date", "-id"),
            },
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
                (
                    "recorded_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="goods_receipts_recorded",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "voided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="goods_receipts_voided",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requisition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="receipts",
                        to="labs.requisition",
                    ),
                ),
            ],
            options={
                "ordering": ("requisition", "sequence"),
            },
        ),
        migrations.CreateModel(
            name="RequisitionApproval",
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
                    "version",
                    models.PositiveIntegerField(help_text="Requisition version the request was made for."),
                ),
                ("requested_at", models.DateTimeField(auto_now_add=True)),
                ("note", models.TextField(blank=True, default="")),
                (
                    "decision",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                            ("withdrawn", "Withdrawn"),
                        ],
                        default="",
                        max_length=10,
                    ),
                ),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("reason", models.TextField(blank=True, default="")),
                (
                    "approvers",
                    models.ManyToManyField(
                        blank=True,
                        help_text="People the requester asked; only they may decide.",
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requisition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="approvals",
                        to="labs.requisition",
                    ),
                ),
            ],
            options={
                "ordering": ("id",),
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
                            ("access", "Collaborator access changed"),
                            ("close", "Outstanding quantity closed"),
                            ("release", "Resource allocation removed"),
                            ("approval", "Approval requested or decided"),
                            ("loan_return", "Returned to lender"),
                            ("amend", "Order amended"),
                            ("replace", "Line replaced"),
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
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="requisition_audit_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requisition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_events",
                        to="labs.requisition",
                    ),
                ),
            ],
            options={
                "ordering": ("occurred_at", "id"),
            },
        ),
        migrations.CreateModel(
            name="RequisitionCollaborator",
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
                    "role",
                    models.CharField(
                        choices=[("editor", "Editor"), ("viewer", "Viewer")],
                        max_length=8,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "invited_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requisition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="collaborators",
                        to="labs.requisition",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("id",),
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
                            ("purchase_order", "Purchase order"),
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
                            ("order_amendment", "Order amendment / change order"),
                            (
                                "supplier_notice",
                                "Supplier / company notice (out of stock, discontinued, no vendor)",
                            ),
                            ("return_record", "Return / handback record"),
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
                (
                    "receipt",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="documents",
                        to="labs.goodsreceipt",
                    ),
                ),
                (
                    "requisition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="documents",
                        to="labs.requisition",
                    ),
                ),
                (
                    "uploaded_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="requisition_documents_uploaded",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "voided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="requisition_documents_voided",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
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
            options={
                "indexes": [models.Index(fields=["expires_at"], name="rqn_idempotency_exp_idx")],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("credential_ref", "key"),
                        name="requisition_idempotency_cred_key_uniq",
                    ),
                    models.CheckConstraint(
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
                ],
            },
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
                (
                    "quantity_closed",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Units that will not be delivered (closed short with a reason); they no longer count as outstanding.",
                    ),
                ),
                (
                    "close_reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("out_of_stock", "Out of stock"),
                            ("no_vendor", "No vendor can supply it"),
                            ("discontinued", "Discontinued"),
                            ("short_delivery", "Short delivery accepted"),
                            (
                                "supplier_cancelled",
                                "Cancelled by the supplier or company",
                            ),
                            ("not_needed", "No longer needed"),
                            ("other", "Other"),
                        ],
                        default="",
                        help_text="Why the closed units will not arrive (the latest closure); empty while nothing is closed.",
                        max_length=32,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "replaces",
                    models.ForeignKey(
                        blank=True,
                        help_text="The line of the same requisition this line replaces (out of stock, no vendor, discontinued).",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="replacements",
                        to="labs.requisitionitem",
                    ),
                ),
                (
                    "requisition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="items",
                        to="labs.requisition",
                    ),
                ),
            ],
            options={
                "ordering": ("id",),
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
                (
                    "receipt",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="lines",
                        to="labs.goodsreceipt",
                    ),
                ),
                (
                    "requisition_item",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="receipt_lines",
                        to="labs.requisitionitem",
                    ),
                ),
            ],
            options={
                "ordering": ("receipt", "id"),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "requisition_item",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_allocations",
                        to="labs.requisitionitem",
                    ),
                ),
                (
                    "resource_type",
                    models.ForeignKey(
                        limit_choices_to=models.Q(
                            ("app_label__in", {"labs"}),
                            ("model__in", {"bench", "equipment", "license", "station"}),
                        ),
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="requisition_item_resources",
                        to="contenttypes.contenttype",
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
                "constraints": [
                    models.UniqueConstraint(
                        django.db.models.functions.text.Lower("name"),
                        name="requisitionpriority_name_ci_uniq",
                    )
                ],
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "requisition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="transactions",
                        to="labs.requisition",
                    ),
                ),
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
                ("resource_object_id", models.PositiveBigIntegerField()),
                ("resource_uid", models.UUIDField(db_index=True)),
                ("audited_at", models.DateTimeField()),
                (
                    "result",
                    models.CharField(
                        choices=[
                            ("PASS", "Pass"),
                            ("FAIL", "Fail"),
                            ("MISSING", "Missing"),
                            ("NOT_ASSESSED", "Not assessed"),
                        ],
                        max_length=16,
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
                (
                    "auditor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_audits",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "resource_content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_audits",
                        to="contenttypes.contenttype",
                    ),
                ),
                (
                    "session",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="audits",
                        to="labs.auditsession",
                    ),
                ),
            ],
            options={
                "ordering": ("-audited_at", "-id"),
            },
        ),
        migrations.CreateModel(
            name="AuditSessionItem",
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
                ("resource_object_id", models.PositiveBigIntegerField()),
                ("resource_uid", models.UUIDField(db_index=True)),
                (
                    "resource_type",
                    models.CharField(
                        choices=[
                            ("equipment", "Equipment"),
                            ("bench", "Bench"),
                            ("station", "Station"),
                            ("room", "Room"),
                            ("license", "License"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "membership",
                    models.CharField(
                        choices=[
                            ("expected", "Expected"),
                            ("unexpected", "Unexpected"),
                        ],
                        default="expected",
                        max_length=16,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("pass", "Pass"),
                            ("fail", "Fail"),
                            ("missing", "Missing"),
                            ("not_assessed", "Not assessed"),
                        ],
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("expected_parent_uid", models.UUIDField(blank=True, null=True)),
                (
                    "expected_sku",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "expected_name",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "expected_serial_number",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                (
                    "expected_location_path",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "expected_category",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                (
                    "expected_department",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                (
                    "expected_group",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                ("scanned_at", models.DateTimeField(blank=True, null=True)),
                ("remarks", models.CharField(blank=True, default="", max_length=255)),
                (
                    "resource_content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_session_items",
                        to="contenttypes.contenttype",
                    ),
                ),
                (
                    "scanned_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scanned_audit_session_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "session",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="items",
                        to="labs.auditsession",
                    ),
                ),
                (
                    "latest_audit",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="session_items",
                        to="labs.resourceaudit",
                    ),
                ),
            ],
            options={
                "ordering": ("id",),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "resource_content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_change_logs",
                        to="contenttypes.contenttype",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "ended_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="ended_resource_downtimes",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "resource_content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_downtimes",
                        to="contenttypes.contenttype",
                    ),
                ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "performed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="performed_service_records",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "resource_content_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_service_records",
                        to="contenttypes.contenttype",
                    ),
                ),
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
                "indexes": [
                    models.Index(
                        fields=["resource_identifier", "period_start"],
                        name="utilization_identifier_idx",
                    ),
                    models.Index(
                        fields=["resource_kind", "period_start"],
                        name="utilization_kind_idx",
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("booked_seconds__lte", models.F("available_seconds"))),
                        name="labs_resource_utilization_booked_within_available",
                    ),
                    models.UniqueConstraint(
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
                ],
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
                    "floor_load_kn_m2",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        help_text="Rated distributed floor load in kN/m².",
                        max_digits=6,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                (
                    "geometry",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Walls with door and window openings, and columns, in mm (see rooms/geometry.py). {} = not recorded.",
                        validators=[core.labs.models.resource.location.room._validate_geometry],
                    ),
                ),
                (
                    "floor_tiles",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Raised-floor tiles that are not plain solid tiles (see rooms/geometry.py). {} = not recorded.",
                        validators=[core.labs.models.resource.location.room._validate_floor_tiles],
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
                (
                    "building",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rooms",
                        to="labs.building",
                    ),
                ),
                (
                    "city",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rooms",
                        to="labs.city",
                    ),
                ),
                (
                    "country",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rooms",
                        to="labs.country",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "department",
                    models.ForeignKey(
                        blank=True,
                        help_text="Owning department.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_department_resources",
                        to="labs.department",
                    ),
                ),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        help_text="Owning team; must belong to the selected department.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_resources",
                        to="labs.group",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_owned_resources",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("sku",),
            },
        ),
        migrations.AddField(
            model_name="keylocker",
            name="room",
            field=models.ForeignKey(
                blank=True,
                help_text="Lab room the locker is installed in. Unset when the room is removed.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="key_lockers",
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
        migrations.CreateModel(
            name="DcimInfrastructureNode",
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
                    "code",
                    models.CharField(
                        help_text="Short unique facility identifier inside the room, e.g. PDU-A1 or CRAC-01.",
                        max_length=32,
                    ),
                ),
                ("name", models.CharField(max_length=120)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("ups", "UPS"),
                            ("pdu", "Floor PDU"),
                            ("busway", "Overhead busway"),
                            ("crac", "CRAC cooling unit"),
                            ("crah", "CRAH cooling unit"),
                            ("cable_tray", "Overhead cable tray"),
                            ("patch_panel", "Core switch / patch panel"),
                            ("in_row_cooler", "In-row cooler"),
                            ("rear_door_hx", "Rear-door heat exchanger"),
                            ("fire_panel", "Fire alarm / suppression panel"),
                            ("leak_sensor", "Leak detection sensor"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "power_feed",
                    models.CharField(
                        choices=[
                            ("none", "Unassigned"),
                            ("feed_a", "Feed A"),
                            ("feed_b", "Feed B"),
                            ("dual", "Dual (A + B)"),
                        ],
                        default="none",
                        max_length=16,
                    ),
                ),
                (
                    "position_x_mm",
                    models.IntegerField(
                        help_text="Node centre from the room back-left corner across room width (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "position_y_mm",
                    models.IntegerField(
                        help_text="Node centre from the room back-left corner along room length (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "elevation_mm",
                    models.IntegerField(
                        default=0,
                        help_text="Vertical base elevation from finished floor (mm). Negative = underfloor plenum; >2000 = overhead.",
                        validators=[
                            django.core.validators.MinValueValidator(-2000),
                            django.core.validators.MaxValueValidator(10000),
                        ],
                    ),
                ),
                (
                    "width_mm",
                    models.PositiveIntegerField(
                        default=800,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(20000),
                        ],
                    ),
                ),
                (
                    "depth_mm",
                    models.PositiveIntegerField(
                        default=800,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(20000),
                        ],
                    ),
                ),
                (
                    "height_mm",
                    models.PositiveIntegerField(
                        default=2000,
                        validators=[
                            django.core.validators.MinValueValidator(50),
                            django.core.validators.MaxValueValidator(6000),
                        ],
                    ),
                ),
                (
                    "orientation_degrees",
                    models.PositiveSmallIntegerField(
                        default=0,
                        validators=[django.core.validators.MaxValueValidator(359)],
                    ),
                ),
                (
                    "rated_power_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Rated electrical distribution capacity in watts (UPS, PDU, busway).",
                        null=True,
                    ),
                ),
                (
                    "rated_cooling_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Rated sensible cooling capacity in watts (CRAC, CRAH).",
                        null=True,
                    ),
                ),
                (
                    "supply_air_temp_c",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        help_text="Supply air temperature setpoint in degrees Celsius (CRAC, CRAH).",
                        max_digits=5,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("5.00")),
                            django.core.validators.MaxValueValidator(Decimal("40.00")),
                        ],
                    ),
                ),
                (
                    "airflow_cfm",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Design airflow volume in cubic feet per minute (CRAC, CRAH).",
                        null=True,
                    ),
                ),
                (
                    "is_redundant",
                    models.BooleanField(
                        default=False,
                        help_text="Whether this unit participates in N+1 or 2N redundancy.",
                    ),
                ),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_nodes",
                        to="labs.room",
                    ),
                ),
            ],
            options={
                "ordering": ("room", "kind", "code", "id"),
            },
        ),
        migrations.CreateModel(
            name="DcimContainmentZone",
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
                ("code", models.CharField(max_length=32)),
                ("name", models.CharField(max_length=120)),
                (
                    "zone_type",
                    models.CharField(
                        choices=[
                            ("cold_aisle", "Cold aisle containment"),
                            ("hot_aisle", "Hot aisle containment"),
                            ("ambient", "Ambient room zone"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "ashrae_class",
                    models.CharField(
                        choices=[
                            ("recommended", "ASHRAE Recommended (18–27 °C)"),
                            ("a1", "Class A1 (15–32 °C)"),
                            ("a2", "Class A2 (10–35 °C)"),
                            ("a3", "Class A3 (5–40 °C)"),
                            ("a4", "Class A4 (5–45 °C)"),
                            ("h1", "Class H1 High-Density (18–22 °C)"),
                        ],
                        default="recommended",
                        max_length=16,
                    ),
                ),
                (
                    "x_mm",
                    models.IntegerField(
                        help_text="Zone centre from the room back-left corner across room width (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "y_mm",
                    models.IntegerField(
                        help_text="Zone centre from the room back-left corner along room length (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "width_mm",
                    models.PositiveIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(200),
                            django.core.validators.MaxValueValidator(50000),
                        ]
                    ),
                ),
                (
                    "depth_mm",
                    models.PositiveIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(200),
                            django.core.validators.MaxValueValidator(50000),
                        ]
                    ),
                ),
                (
                    "height_mm",
                    models.PositiveIntegerField(
                        default=2400,
                        validators=[
                            django.core.validators.MinValueValidator(500),
                            django.core.validators.MaxValueValidator(6000),
                        ],
                    ),
                ),
                (
                    "target_temp_min_c",
                    models.DecimalField(
                        decimal_places=2,
                        default=Decimal("18.00"),
                        max_digits=5,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("0.00")),
                            django.core.validators.MaxValueValidator(Decimal("60.00")),
                        ],
                    ),
                ),
                (
                    "target_temp_max_c",
                    models.DecimalField(
                        decimal_places=2,
                        default=Decimal("27.00"),
                        max_digits=5,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("0.00")),
                            django.core.validators.MaxValueValidator(Decimal("65.00")),
                        ],
                    ),
                ),
                (
                    "is_enclosed",
                    models.BooleanField(
                        default=True,
                        help_text="Whether physical containment doors and roof panels enclose this aisle.",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_containment_zones",
                        to="labs.room",
                    ),
                ),
            ],
            options={
                "ordering": ("room", "zone_type", "code", "id"),
            },
        ),
        migrations.AddField(
            model_name="auditsession",
            name="root_room",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="audit_sessions",
                to="labs.room",
            ),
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
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="observations",
                        to="labs.room",
                    ),
                ),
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
                (
                    "reserved_for",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                ("reserved_until_date", models.DateField(blank=True, null=True)),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="slots",
                        to="labs.room",
                    ),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="status_records",
                        to="labs.room",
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
        ),
        migrations.AddField(
            model_name="equipment",
            name="characteristics",
            field=models.ManyToManyField(blank=True, related_name="equipment", to="labs.samplecharacteristic"),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
                (
                    "category",
                    models.ForeignKey(
                        blank=True,
                        help_text="Category it mostly applies to; empty = any.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="specification_definitions",
                        to="labs.equipmentcategory",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("category__name", "name"),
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "product_model",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="specifications",
                        to="labs.equipmentproductmodel",
                    ),
                ),
                (
                    "definition",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="values",
                        to="labs.specificationdefinition",
                    ),
                ),
            ],
            options={
                "ordering": ("product_model", "definition__name"),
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
                (
                    "storage_layout_version",
                    models.PositiveIntegerField(db_default=0, default=0, editable=False),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "department",
                    models.ForeignKey(
                        blank=True,
                        help_text="Owning department.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_department_resources",
                        to="labs.department",
                    ),
                ),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        help_text="Owning team; must belong to the selected department.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_resources",
                        to="labs.group",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_owned_resources",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="stations",
                        to="labs.room",
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="stations",
                        to="labs.roomslot",
                    ),
                ),
            ],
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
                (
                    "bench",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="labs.bench",
                    ),
                ),
                (
                    "category",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="labs.equipmentcategory",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="labs.equipment",
                    ),
                ),
                (
                    "license_check",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="targets",
                        to="labs.licensecheck",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="labs.room",
                    ),
                ),
                (
                    "station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="labs.station",
                    ),
                ),
            ],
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
        migrations.CreateModel(
            name="DcimTopologyLink",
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
                ("label", models.CharField(blank=True, default="", max_length=64)),
                (
                    "link_type",
                    models.CharField(
                        choices=[
                            ("power", "Power circuit"),
                            ("fiber", "Fiber optic trunk"),
                            ("copper", "Copper patch"),
                            ("cooling", "Chilled water / airflow loop"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "power_feed",
                    models.CharField(
                        choices=[
                            ("none", "Unassigned"),
                            ("feed_a", "Feed A"),
                            ("feed_b", "Feed B"),
                            ("dual", "Dual (A + B)"),
                        ],
                        default="none",
                        max_length=16,
                    ),
                ),
                (
                    "pathway",
                    models.CharField(
                        choices=[
                            ("overhead", "Overhead ladder tray"),
                            ("underfloor", "Raised-floor plenum"),
                            ("direct", "Direct run"),
                        ],
                        default="overhead",
                        max_length=16,
                    ),
                ),
                (
                    "rated_capacity_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Circuit breaker or whip rating in watts for power links.",
                        null=True,
                    ),
                ),
                (
                    "bandwidth_gbps",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        help_text="Nominal link speed in Gbps for fiber or copper trunks.",
                        max_digits=8,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                (
                    "source_port",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "target_port",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "waypoints_mm",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text="Optional list of intermediate [x_mm, y_mm, elevation_mm] routing waypoints.",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "source_node",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="outgoing_links",
                        to="labs.dciminfrastructurenode",
                    ),
                ),
                (
                    "target_node",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="incoming_links",
                        to="labs.dciminfrastructurenode",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_links",
                        to="labs.room",
                    ),
                ),
                (
                    "source_station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_outgoing_links",
                        to="labs.station",
                    ),
                ),
                (
                    "target_station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_incoming_links",
                        to="labs.station",
                    ),
                ),
            ],
            options={
                "ordering": ("room", "link_type", "id"),
            },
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
            model_name="auditsession",
            name="root_station",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="audit_sessions",
                to="labs.station",
            ),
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
                (
                    "compatible_bench_types",
                    models.ManyToManyField(
                        blank=True,
                        related_name="compatible_station_slots",
                        to="labs.benchtype",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "station",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="bench_slots",
                        to="labs.station",
                    ),
                ),
            ],
            options={
                "ordering": ("station", "position_index"),
            },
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "station",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="status_records",
                        to="labs.station",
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
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("rack", "Rack"),
                            ("table", "Table / workbench"),
                            ("cabinet", "Cabinet"),
                            ("shelf", "Shelving"),
                            ("generic", "Other / unspecified"),
                        ],
                        db_default="generic",
                        default="generic",
                        help_text="Physical kind of stations of this type. Only rack-kind stations get rack units.",
                        max_length=16,
                    ),
                ),
                (
                    "default_rack_units",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        help_text="Rack height in units (U) copied to a new station of this type when it has none.",
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(60),
                        ],
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name",),
            },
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
                "indexes": [
                    models.Index(
                        fields=["computer_identifier", "measured_at"],
                        name="storage_computer_at_idx",
                    ),
                    models.Index(
                        fields=["account_identifier", "measured_at"],
                        name="storage_account_at_idx",
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("used_gibibytes__gte", 0)),
                        name="labs_storage_measurement_used_nonnegative",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("quota_gibibytes__gte", 0)),
                        name="labs_storage_measurement_quota_nonnegative",
                    ),
                    models.UniqueConstraint(
                        fields=(
                            "computer_identifier",
                            "account_identifier",
                            "measured_at",
                            "source",
                        ),
                        name="labs_storage_measurement_identity_uniq",
                    ),
                ],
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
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
                (
                    "bench",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="telemetry_targets",
                        to="labs.bench",
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="telemetry_targets",
                        to="labs.equipment",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="telemetry_targets",
                        to="labs.room",
                    ),
                ),
                (
                    "station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="telemetry_targets",
                        to="labs.station",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TelemetryRollup",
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
                    "resolution",
                    models.CharField(choices=[("1m", "1 minute"), ("1h", "1 hour")], max_length=4),
                ),
                ("bucket_start", models.DateTimeField()),
                ("min", models.DecimalField(decimal_places=4, max_digits=14)),
                ("max", models.DecimalField(decimal_places=4, max_digits=14)),
                ("avg", models.DecimalField(decimal_places=4, max_digits=14)),
                ("last", models.DecimalField(decimal_places=4, max_digits=14)),
                (
                    "delta",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
                ("count", models.PositiveIntegerField()),
                (
                    "channel",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="rollups",
                        to="labs.telemetrychannel",
                    ),
                ),
                (
                    "metric",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rollups",
                        to="labs.metricdefinition",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rollups",
                        to="labs.telemetrytarget",
                    ),
                ),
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
                (
                    "channel",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="latest",
                        to="labs.telemetrychannel",
                    ),
                ),
                (
                    "gateway",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="latest_ingested",
                        to="labs.telemetrydevice",
                    ),
                ),
                (
                    "metric",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="latest_readings",
                        to="labs.metricdefinition",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="latest_readings",
                        to="labs.telemetrytarget",
                    ),
                ),
            ],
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "gateway",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scope_bindings",
                        to="labs.telemetrydevice",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="gateway_scope_bindings",
                        to="labs.telemetrytarget",
                    ),
                ),
            ],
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
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "channel",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="target_bindings",
                        to="labs.telemetrychannel",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="channel_bindings",
                        to="labs.telemetrytarget",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TelemetryTargetLevel",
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
                    "level",
                    models.CharField(
                        choices=[
                            ("ok", "OK"),
                            ("warning", "Warning"),
                            ("critical", "Critical"),
                            ("unknown", "Unknown"),
                        ],
                        default="unknown",
                        max_length=16,
                    ),
                ),
                ("changed_at", models.DateTimeField()),
                ("evaluated_at", models.DateTimeField()),
                (
                    "target",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="level_state",
                        to="labs.telemetrytarget",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="TelemetryThreshold",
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
                    "relative_to",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("", "Absolute (metric unit)"),
                            (
                                "power_capacity",
                                "Percent of the target's power capacity",
                            ),
                        ],
                        default="",
                        max_length=16,
                    ),
                ),
                (
                    "critical_low",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
                (
                    "warning_low",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
                (
                    "warning_high",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
                (
                    "critical_high",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "metric",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="thresholds",
                        to="labs.metricdefinition",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="thresholds",
                        to="labs.telemetrytarget",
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
                "constraints": [
                    models.UniqueConstraint(
                        fields=("period_start", "period_end", "granularity", "source"),
                        name="labs_visitor_volume_observation_period_source_uniq",
                    )
                ],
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
                (
                    "reference_key",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Stable key for built-in reference models so re-seeding upgrades assets in place.",
                        max_length=80,
                    ),
                ),
                ("size", models.PositiveIntegerField()),
                (
                    "detail_file",
                    models.FileField(blank=True, upload_to="visual_models"),
                ),
                (
                    "detail_sha256",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                ("detail_size", models.PositiveIntegerField(default=0)),
                ("source_url", models.URLField(blank=True)),
                ("license", models.CharField(blank=True, max_length=255)),
                ("rotation", models.FloatField(default=0)),
                ("surface", models.FloatField(default=1)),
                (
                    "storage_spec",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Interactive compartment and actuator metadata for 3D cabinets and shelves (v1 schema).",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ("name", "id"),
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("sha256__regex", "^[0-9a-f]{64}$")),
                        name="visual_model_asset_sha256_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("detail_sha256__regex", "^([0-9a-f]{64})?$")),
                        name="visual_model_asset_detail_sha256_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("rotation__gte", -360),
                            ("rotation__lte", 360),
                            ("surface__gte", 0),
                            ("surface__lte", 1),
                        ),
                        name="visual_model_asset_placement_bounds",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("version__gte", 1)),
                        name="visual_model_asset_version_positive",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("reference_key", ""), _negated=True),
                        fields=("reference_key",),
                        name="visual_model_asset_reference_key_uniq",
                    ),
                ],
            },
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
            model_name="dciminfrastructurenode",
            name="visual_model",
            field=models.ForeignKey(
                blank=True,
                help_text="3D model drawn for this node; without one the room draws a box in the kind's colour.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="dcim_nodes",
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
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bench_booking_decision_receipts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "booking",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="decision_receipts",
                        to="labs.benchbooking",
                    ),
                ),
            ],
            options={
                "indexes": [models.Index(fields=["expires_at"], name="bench_decision_receipt_exp_idx")],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("actor", "operation", "booking", "key"),
                        name="bench_decision_actor_op_book_key_uniq",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("status_code__gte", 200), ("status_code__lt", 300)),
                        name="bench_decision_receipt_success_only",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("expires_at__gt", models.F("created_at"))),
                        name="bench_decision_receipt_expiry_valid",
                    ),
                ],
            },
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
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="bench_booking_write_receipts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "booking",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="write_receipts",
                        to="labs.benchbooking",
                    ),
                ),
            ],
            options={
                "indexes": [models.Index(fields=["expires_at"], name="bench_write_receipt_exp_idx")],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("actor", "key"),
                        name="bench_write_receipt_actor_key_uniq",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("operation__in", ["create", "update", "cancel"])),
                        name="bench_write_receipt_valid_operation",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("status_code__gte", 200), ("status_code__lt", 300)),
                        name="bench_write_receipt_success_only",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("expires_at__gt", models.F("created_at"))),
                        name="bench_write_receipt_expiry_valid",
                    ),
                ],
            },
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
                (
                    "bench",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="favorited_by",
                        to="labs.bench",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="bench_favorites",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Bench Favorite",
                "verbose_name_plural": "Bench Favorites",
                "ordering": ("-created", "-pk"),
                "constraints": [
                    models.UniqueConstraint(fields=("user", "bench"), name="bench_favorite_user_bench_uniq")
                ],
            },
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
        migrations.AddConstraint(
            model_name="benchsetuptemplate",
            constraint=models.CheckConstraint(
                condition=models.Q(("name", ""), _negated=True),
                name="bench_setup_tpl_name_not_empty",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookinglimit",
            constraint=models.UniqueConstraint(
                fields=("bench_type",),
                name="bench_booking_limit_one_default",
                nulls_distinct=False,
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookinglimit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("max_horizon_days__isnull", True),
                        ("max_horizon_days__gte", 1),
                        _connector="OR",
                    ),
                    models.Q(
                        ("max_active_bookings__isnull", True),
                        ("max_active_bookings__gte", 1),
                        _connector="OR",
                    ),
                    models.Q(
                        ("max_hours_per_week__isnull", True),
                        ("max_hours_per_week__gte", 1),
                        _connector="OR",
                    ),
                ),
                name="bench_booking_limit_positive",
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
        migrations.AddConstraint(
            model_name="building",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("latitude__isnull", True), ("longitude__isnull", True)),
                    models.Q(
                        ("latitude__isnull", False),
                        ("latitude__range", (-90, 90)),
                        ("longitude__isnull", False),
                        ("longitude__range", (-180, 180)),
                    ),
                    _connector="OR",
                ),
                name="building_coordinates_valid",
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
            model_name="benchsetuptemplateitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantity__gte", 1), ("quantity__lte", 50)),
                name="bench_setup_item_quantity_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchsetuptemplateitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("category__isnull", False),
                    ("kind__isnull", False),
                    ("equipment_type__isnull", False),
                    ("manufacturer__isnull", False),
                    ("product_model__isnull", False),
                    _connector="OR",
                ),
                name="bench_setup_item_has_criterion",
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
        migrations.AddConstraint(
            model_name="keylockerdevice",
            constraint=models.UniqueConstraint(
                fields=("vendor", "external_id"), name="key_device_vendor_external_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="keylockerdevice",
            constraint=models.CheckConstraint(
                condition=models.Q(("vendor__in", ["simulator", "cykeo"])),
                name="key_device_valid_vendor",
            ),
        ),
        migrations.AddConstraint(
            model_name="keylockerdevice",
            constraint=models.CheckConstraint(
                condition=models.Q(("mode__in", ["disabled", "observe", "apply"])),
                name="key_device_valid_mode",
            ),
        ),
        migrations.AddIndex(
            model_name="keydeviceobservation",
            index=models.Index(
                fields=["device", "status", "occurred_at"],
                name="key_observation_queue_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="keydeviceobservation",
            constraint=models.UniqueConstraint(
                fields=("device", "external_event_id"),
                name="key_observation_event_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="keydeviceobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        [
                            "key_removed",
                            "key_returned",
                            "door_opened",
                            "door_closed",
                            "access_denied",
                            "online",
                            "offline",
                            "other",
                        ],
                    )
                ),
                name="key_observation_valid_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="keydeviceobservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "status__in",
                        [
                            "pending",
                            "applied",
                            "observed",
                            "ignored",
                            "needs_review",
                            "resolved",
                        ],
                    )
                ),
                name="key_observation_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="keypersonbinding",
            constraint=models.UniqueConstraint(fields=("vendor", "external_person"), name="key_person_binding_uniq"),
        ),
        migrations.AddConstraint(
            model_name="keyslot",
            constraint=models.UniqueConstraint(fields=("locker", "number"), name="key_slot_locker_number_uniq"),
        ),
        migrations.AddConstraint(
            model_name="keyslot",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__gte", 1), ("number__lte", 500)),
                name="key_slot_number_range",
            ),
        ),
        migrations.AddIndex(
            model_name="keyevent",
            index=models.Index(fields=["-created_at", "-id"], name="key_event_recent_idx"),
        ),
        migrations.AddConstraint(
            model_name="keyevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "action__in",
                        [
                            "locker_created",
                            "key_assigned",
                            "key_updated",
                            "booked",
                            "cancelled",
                            "checked_out",
                            "returned",
                            "lost",
                        ],
                    )
                ),
                name="key_event_valid_action",
            ),
        ),
        migrations.AddConstraint(
            model_name="keyslotbinding",
            constraint=models.UniqueConstraint(fields=("device", "external_slot"), name="key_slot_binding_uniq"),
        ),
        migrations.AddIndex(
            model_name="keywritereceipt",
            index=models.Index(fields=["expires_at"], name="key_write_receipt_exp_idx"),
        ),
        migrations.AddConstraint(
            model_name="keywritereceipt",
            constraint=models.UniqueConstraint(fields=("actor", "key"), name="key_write_receipt_actor_key_uniq"),
        ),
        migrations.AddConstraint(
            model_name="keywritereceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("status_code__gte", 200), ("status_code__lt", 300)),
                name="key_write_receipt_success_only",
            ),
        ),
        migrations.AddConstraint(
            model_name="keywritereceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(("expires_at__gt", models.F("created_at"))),
                name="key_write_receipt_expiry",
            ),
        ),
        migrations.AddConstraint(
            model_name="labkey",
            constraint=models.CheckConstraint(
                condition=models.Q(("code", ""), _negated=True),
                name="lab_key_code_not_blank",
            ),
        ),
        migrations.AddConstraint(
            model_name="keytagbinding",
            constraint=models.UniqueConstraint(fields=("vendor", "tag"), name="key_tag_binding_uniq"),
        ),
        migrations.AddConstraint(
            model_name="keyloan",
            constraint=models.UniqueConstraint(
                condition=models.Q(("closed_at__isnull", True)),
                fields=("key",),
                name="key_loan_one_open",
            ),
        ),
        migrations.AddConstraint(
            model_name="keyloan",
            constraint=models.CheckConstraint(
                condition=models.Q(("due_at__gt", models.F("checked_out_at"))),
                name="key_loan_due_after_checkout",
            ),
        ),
        migrations.AddConstraint(
            model_name="keyloan",
            constraint=models.CheckConstraint(
                condition=models.Q(("holder_name", ""), _negated=True),
                name="key_loan_has_holder",
            ),
        ),
        migrations.AddConstraint(
            model_name="keyloan",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("closed_at__isnull", True), ("close_reason", "")),
                    models.Q(
                        ("closed_at__isnull", False),
                        ("close_reason__in", ["returned", "lost"]),
                    ),
                    _connector="OR",
                ),
                name="key_loan_close_consistent",
            ),
        ),
        migrations.AddIndex(
            model_name="keybooking",
            index=models.Index(
                condition=models.Q(("cancelled_at__isnull", True)),
                fields=["owner", "ends_at"],
                name="key_booking_owner_end_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="keybooking",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_at__gt", models.F("starts_at"))),
                name="key_booking_positive_interval",
            ),
        ),
        migrations.AddConstraint(
            model_name="keybooking",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("cancelled_at__isnull", True)),
                expressions=[
                    ("key", "="),
                    (
                        models.Func(
                            "starts_at",
                            "ends_at",
                            function="TSTZRANGE",
                            output_field=django.contrib.postgres.fields.ranges.DateTimeRangeField(),
                        ),
                        "&&",
                    ),
                ],
                name="key_booking_no_overlap",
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
        migrations.AddConstraint(
            model_name="benchbookingseries",
            constraint=models.CheckConstraint(
                condition=models.Q(("end_time__gt", models.F("start_time"))),
                name="bench_series_valid_times",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingseries",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_on__gte", models.F("starts_on"))),
                name="bench_series_valid_dates",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingseries",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "ends_on__lte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("starts_on"),
                            "+",
                            models.Value(datetime.timedelta(days=183)),
                        ),
                    )
                ),
                name="bench_series_max_span",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingseries",
            constraint=models.CheckConstraint(
                condition=models.Q(("interval_weeks__gte", 1), ("interval_weeks__lte", 4)),
                name="bench_series_valid_interval",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingseries",
            constraint=models.CheckConstraint(
                condition=models.Q(("weekdays", []), _negated=True),
                name="bench_series_has_weekdays",
            ),
        ),
        migrations.AddConstraint(
            model_name="benchbookingseries",
            constraint=models.UniqueConstraint(
                condition=models.Q(("idempotency_key__isnull", False)),
                fields=("creator", "idempotency_key"),
                name="bench_series_creator_key_uniq",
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
        migrations.AddConstraint(
            model_name="requisition",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("sourcing_channel", "internal_transfer"),
                    models.Q(
                        ("source_department__isnull", True),
                        ("source_group__isnull", True),
                        ("source_user__isnull", True),
                        ("source_name", ""),
                    ),
                    _connector="OR",
                ),
                name="requisition_source_only_for_transfers",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisition",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("source_department__isnull", True),
                        ("source_user__isnull", True),
                    ),
                    models.Q(("source_department__isnull", True), ("source_name", "")),
                    models.Q(("source_user__isnull", True), ("source_name", "")),
                    _connector="OR",
                ),
                name="requisition_source_single_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisition",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("source_group__isnull", True),
                    ("source_department__isnull", False),
                    _connector="OR",
                ),
                name="requisition_source_group_has_department",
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
        migrations.AddConstraint(
            model_name="requisitionapproval",
            constraint=models.UniqueConstraint(
                condition=models.Q(("decision", "")),
                fields=("requisition",),
                name="rqn_approval_one_pending",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("decided_at__isnull", True), ("decision", "")),
                    models.Q(
                        ("decision__in", ["approved", "rejected", "withdrawn"]),
                        ("decided_at__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="rqn_approval_decision_consistent",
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
            model_name="requisitioncollaborator",
            index=models.Index(fields=["user", "-updated_at"], name="rqn_collaborator_user_idx"),
        ),
        migrations.AddConstraint(
            model_name="requisitioncollaborator",
            constraint=models.UniqueConstraint(fields=("requisition", "user"), name="rqn_collaborator_unique"),
        ),
        migrations.AddConstraint(
            model_name="requisitioncollaborator",
            constraint=models.CheckConstraint(
                condition=models.Q(("role__in", ["editor", "viewer"])),
                name="rqn_collaborator_role_valid",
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
        migrations.AddConstraint(
            model_name="requisitionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantity_closed__lte", models.F("quantity"))),
                name="requisition_item_closed_within_quantity",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("quantity_closed", 0),
                    models.Q(("close_reason", ""), _negated=True),
                    _connector="OR",
                ),
                name="requisition_item_closed_has_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="requisitionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("replaces", models.F("id")), _negated=True),
                name="requisition_item_not_self_replacing",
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
            index=models.Index(
                fields=["resource_uid", "-audited_at", "-id"],
                name="resource_audit_uid_latest_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="resourceaudit",
            index=models.Index(fields=["session", "-audited_at"], name="resource_audit_session_idx"),
        ),
        migrations.AddIndex(
            model_name="resourceaudit",
            index=models.Index(fields=["result", "-audited_at"], name="resource_audit_result_idx"),
        ),
        migrations.AddConstraint(
            model_name="resourceaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(("result__in", ["PASS", "FAIL", "MISSING", "NOT_ASSESSED"])),
                name="resource_audit_result_valid",
            ),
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
            model_name="auditsessionitem",
            index=models.Index(
                fields=["session", "membership", "status"],
                name="audit_session_item_summary_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="auditsessionitem",
            index=models.Index(
                fields=[
                    "session",
                    "expected_parent_uid",
                    "resource_type",
                    "expected_sku",
                ],
                name="audit_session_item_tree_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsessionitem",
            constraint=models.UniqueConstraint(
                fields=("session", "resource_uid"),
                name="audit_session_item_resource_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsessionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("membership__in", ["expected", "unexpected"])),
                name="audit_session_item_membership_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsessionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "status__in",
                        ["pending", "pass", "fail", "missing", "not_assessed"],
                    )
                ),
                name="audit_session_item_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsessionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "resource_type__in",
                        ["equipment", "bench", "station", "room", "license"],
                    )
                ),
                name="audit_session_item_resource_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsessionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("membership", "unexpected"), _negated=True),
                    models.Q(("status__in", ("pending", "missing")), _negated=True),
                    _connector="OR",
                ),
                name="audit_session_item_unexpected_not_pending",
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
            model_name="resourceservicerecord",
            constraint=models.UniqueConstraint(
                fields=(
                    "resource_content_type",
                    "resource_object_id",
                    "kind",
                    "performed_at",
                ),
                name="service_record_unique_event",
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
            model_name="dcimcontainmentzone",
            index=models.Index(fields=["room", "zone_type"], name="dcim_zone_room_type_idx"),
        ),
        migrations.AddConstraint(
            model_name="dcimcontainmentzone",
            constraint=models.UniqueConstraint(fields=("room", "code"), name="dcim_zone_room_code_uniq"),
        ),
        migrations.AddConstraint(
            model_name="dcimcontainmentzone",
            constraint=models.CheckConstraint(
                condition=models.Q(("zone_type__in", ["cold_aisle", "hot_aisle", "ambient"])),
                name="dcim_zone_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimcontainmentzone",
            constraint=models.CheckConstraint(
                condition=models.Q(("ashrae_class__in", ["recommended", "a1", "a2", "a3", "a4", "h1"])),
                name="dcim_zone_ashrae_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimcontainmentzone",
            constraint=models.CheckConstraint(
                condition=models.Q(("target_temp_max_c__gt", models.F("target_temp_min_c"))),
                name="dcim_zone_temp_range_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimcontainmentzone",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("depth_mm__range", (200, 50000)),
                    ("height_mm__range", (500, 6000)),
                    ("width_mm__range", (200, 50000)),
                ),
                name="dcim_zone_dims_valid",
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
        migrations.AddIndex(
            model_name="equipmentassignment",
            index=models.Index(
                condition=models.Q(("station__isnull", False), ("unassigned_at__isnull", True)),
                fields=["station", "storage_compartment"],
                name="equipment_assign_station_idx",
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
                    ("storage_compartment", ""),
                    models.Q(("rack_unit__isnull", True), ("station__isnull", False)),
                    _connector="OR",
                ),
                name="equipment_placement_storage_not_rack",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("layout_x_mm__isnull", True),
                    models.Q(("bench__isnull", False), ("unassigned_at__isnull", True)),
                    models.Q(
                        ("rack_unit__isnull", True),
                        ("station__isnull", False),
                        ("unassigned_at__isnull", True),
                        models.Q(("storage_compartment", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="equipment_placement_layout_bench_only",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("layout_level__isnull", True),
                        ("layout_rotation_deg", 0),
                        ("layout_x_mm__isnull", True),
                        ("layout_y_mm__isnull", True),
                    ),
                    models.Q(
                        ("bench__isnull", False),
                        ("layout_level__isnull", False),
                        ("layout_x_mm__isnull", False),
                        ("layout_y_mm__isnull", False),
                    ),
                    models.Q(
                        ("layout_level__isnull", True),
                        ("layout_x_mm__isnull", False),
                        ("layout_y_mm__isnull", False),
                        ("station__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="equipment_placement_layout_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("layout_x_mm__isnull", True),
                        ("layout_x_mm__range", (0, 10000)),
                        _connector="OR",
                    ),
                    models.Q(
                        ("layout_y_mm__isnull", True),
                        ("layout_y_mm__range", (0, 10000)),
                        _connector="OR",
                    ),
                    models.Q(
                        ("layout_level__isnull", True),
                        ("layout_level__range", (0, 31)),
                        _connector="OR",
                    ),
                    ("layout_rotation_deg__range", (0, 359)),
                ),
                name="equipment_placement_layout_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("rack_depth_mm__isnull", True),
                        ("rack_face", ""),
                        ("rack_mount_type", ""),
                        ("rack_shelf_offset_mm__isnull", True),
                        ("rack_unit__isnull", True),
                        ("rack_unit_height__isnull", True),
                        ("rack_zero_u_side", ""),
                    ),
                    models.Q(
                        ("rack_face__in", ["front", "rear"]),
                        ("rack_mount_type__in", ["rails", "shelf", "ears", "zero_u"]),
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
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        models.Q(
                            ("rack_mount_type", "zero_u"),
                            ("rack_zero_u_side__in", ["left", "right"]),
                        ),
                        models.Q(
                            models.Q(("rack_mount_type", "zero_u"), _negated=True),
                            ("rack_zero_u_side", ""),
                        ),
                        _connector="OR",
                    ),
                    models.Q(
                        ("rack_shelf_offset_mm__isnull", True),
                        ("rack_mount_type", "shelf"),
                        _connector="OR",
                    ),
                    models.Q(
                        ("rack_shelf_offset_mm__isnull", True),
                        ("rack_shelf_offset_mm__lte", 1500),
                        _connector="OR",
                    ),
                    models.Q(
                        ("rack_depth_mm__isnull", True),
                        ("rack_depth_mm__range", (1, 1500)),
                        _connector="OR",
                    ),
                ),
                name="equipment_placement_rack_mount",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipmentassignment",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(
                    ("rack_unit__isnull", False),
                    ("unassigned_at__isnull", True),
                    models.Q(("rack_mount_type", "zero_u"), _negated=True),
                ),
                expressions=[
                    ("station", "="),
                    ("rack_face", "="),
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
            model_name="equipmentassignment",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("rack_mount_type", "zero_u"), ("unassigned_at__isnull", True)),
                expressions=[
                    ("station", "="),
                    ("rack_zero_u_side", "="),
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
                name="equipment_placement_zero_u_no_overlap",
            ),
        ),
        migrations.AddIndex(
            model_name="dcimtopologylink",
            index=models.Index(fields=["room", "link_type"], name="dcim_link_room_type_idx"),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("source_node__isnull", False), ("source_station__isnull", True)),
                    models.Q(("source_node__isnull", True), ("source_station__isnull", False)),
                    _connector="OR",
                ),
                name="dcim_link_one_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("target_node__isnull", False), ("target_station__isnull", True)),
                    models.Q(("target_node__isnull", True), ("target_station__isnull", False)),
                    _connector="OR",
                ),
                name="dcim_link_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("source_node", models.F("target_node")),
                        ("source_node__isnull", False),
                    ),
                    models.Q(
                        ("source_station", models.F("target_station")),
                        ("source_station__isnull", False),
                    ),
                    _connector="OR",
                    _negated=True,
                ),
                name="dcim_link_no_self_loop",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(("link_type__in", ["power", "fiber", "copper", "cooling"])),
                name="dcim_link_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(("power_feed__in", ["none", "feed_a", "feed_b", "dual"])),
                name="dcim_link_feed_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(("pathway__in", ["overhead", "underfloor", "direct"])),
                name="dcim_link_pathway_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="auditsession",
            index=models.Index(fields=["status", "-started_at"], name="audit_session_status_idx"),
        ),
        migrations.AddIndex(
            model_name="auditsession",
            index=models.Index(
                fields=["started_by", "-started_at"],
                name="audit_session_started_by_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["in_progress", "completed", "cancelled"])),
                name="audit_session_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_kind__in", ["container", "filter", "custom", "all"])),
                name="audit_session_scope_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("root_bench__isnull", True),
                        ("root_building__isnull", True),
                        ("root_room__isnull", True),
                        ("root_station__isnull", True),
                    ),
                    models.Q(
                        ("root_bench__isnull", True),
                        ("root_building__isnull", False),
                        ("root_room__isnull", True),
                        ("root_station__isnull", True),
                    ),
                    models.Q(
                        ("root_bench__isnull", True),
                        ("root_building__isnull", True),
                        ("root_room__isnull", False),
                        ("root_station__isnull", True),
                    ),
                    models.Q(
                        ("root_bench__isnull", True),
                        ("root_building__isnull", True),
                        ("root_room__isnull", True),
                        ("root_station__isnull", False),
                    ),
                    models.Q(
                        ("root_bench__isnull", False),
                        ("root_building__isnull", True),
                        ("root_room__isnull", True),
                        ("root_station__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="audit_session_at_most_one_root",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_kind", "container"), _negated=True),
                    ("root_building__isnull", False),
                    ("root_room__isnull", False),
                    ("root_station__isnull", False),
                    ("root_bench__isnull", False),
                    _connector="OR",
                ),
                name="audit_session_container_requires_root",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("completed_at__isnull", True), ("status", "in_progress")),
                    models.Q(
                        models.Q(("status", "in_progress"), _negated=True),
                        ("completed_at__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="audit_session_completed_at_consistency",
            ),
        ),
        migrations.AddConstraint(
            model_name="auditsession",
            constraint=models.UniqueConstraint(
                condition=models.Q(("idempotency_key__isnull", False)),
                fields=("started_by", "idempotency_key"),
                name="audit_session_idempotency_uniq",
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
            model_name="telemetryrollup",
            index=models.Index(
                fields=["target", "metric", "resolution", "bucket_start"],
                name="telemetry_rollup_target_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="telemetryrollup",
            index=models.Index(
                fields=["resolution", "bucket_start"],
                name="telemetry_rollup_bucket_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetryrollup",
            constraint=models.UniqueConstraint(
                fields=("channel", "resolution", "bucket_start"),
                name="telemetry_rollup_channel_bucket_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetryrollup",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("min__lte", models.F("avg")),
                    ("avg__lte", models.F("max")),
                    ("min__lte", models.F("last")),
                    ("last__lte", models.F("max")),
                ),
                name="telemetry_rollup_ordered",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetryrollup",
            constraint=models.CheckConstraint(
                condition=models.Q(("count__gte", 1)),
                name="telemetry_rollup_count_positive",
            ),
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
            model_name="telemetrydevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("poll_interval_s__gte", 1),
                    ("poll_interval_s__lte", 3600),
                    ("push_interval_s__gte", 1),
                    ("push_interval_s__lte", 3600),
                ),
                name="telemetry_device_intervals_range",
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
            model_name="telemetrythreshold",
            constraint=models.UniqueConstraint(
                fields=("metric", "target"),
                name="telemetry_threshold_metric_target_uniq",
                nulls_distinct=False,
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrythreshold",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("critical_low__isnull", True),
                    ("warning_low__isnull", True),
                    ("critical_low__lte", models.F("warning_low")),
                    _connector="OR",
                ),
                name="telemetry_threshold_critical_low_le_warning_low",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrythreshold",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("critical_low__isnull", True),
                    ("warning_high__isnull", True),
                    ("critical_low__lte", models.F("warning_high")),
                    _connector="OR",
                ),
                name="telemetry_threshold_critical_low_le_warning_high",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrythreshold",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("critical_low__isnull", True),
                    ("critical_high__isnull", True),
                    ("critical_low__lte", models.F("critical_high")),
                    _connector="OR",
                ),
                name="telemetry_threshold_critical_low_le_critical_high",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrythreshold",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("warning_low__isnull", True),
                    ("warning_high__isnull", True),
                    ("warning_low__lte", models.F("warning_high")),
                    _connector="OR",
                ),
                name="telemetry_threshold_warning_low_le_warning_high",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrythreshold",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("warning_low__isnull", True),
                    ("critical_high__isnull", True),
                    ("warning_low__lte", models.F("critical_high")),
                    _connector="OR",
                ),
                name="telemetry_threshold_warning_low_le_critical_high",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrythreshold",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("warning_high__isnull", True),
                    ("critical_high__isnull", True),
                    ("warning_high__lte", models.F("critical_high")),
                    _connector="OR",
                ),
                name="telemetry_threshold_warning_high_le_critical_high",
            ),
        ),
        migrations.AddConstraint(
            model_name="telemetrythreshold",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("critical_low__isnull", False),
                    ("warning_low__isnull", False),
                    ("warning_high__isnull", False),
                    ("critical_high__isnull", False),
                    _connector="OR",
                ),
                name="telemetry_threshold_has_bound",
            ),
        ),
        migrations.AddConstraint(
            model_name="stationtype",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["rack", "table", "cabinet", "shelf", "generic"])),
                name="station_type_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="stationtype",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("default_rack_units__isnull", True),
                    models.Q(("default_rack_units__range", (1, 60)), ("kind", "rack")),
                    _connector="OR",
                ),
                name="station_type_rack_units_rack_only",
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
        migrations.AddConstraint(
            model_name="equipment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("calibration_interval_months__isnull", True),
                    models.Q(
                        ("calibration_interval_months__gte", 1),
                        ("calibration_interval_months__lte", 120),
                    ),
                    _connector="OR",
                ),
                name="equipment_calibration_interval_range",
                violation_error_code="calibration_interval_range",
                violation_error_message="Use a calibration interval between 1 and 120 months.",
            ),
        ),
        migrations.AddConstraint(
            model_name="equipment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("calibration_interval_months__isnull", True),
                    ("calibration_required", True),
                    _connector="OR",
                ),
                name="equipment_calibration_interval_requires_calibration",
                violation_error_code="calibration_interval_requires_calibration",
                violation_error_message="A calibration interval is only kept while calibration is required.",
            ),
        ),
        migrations.AddIndex(
            model_name="dciminfrastructurenode",
            index=models.Index(fields=["room", "kind"], name="dcim_node_room_kind_idx"),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.UniqueConstraint(fields=("room", "code"), name="dcim_node_room_code_uniq"),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        [
                            "ups",
                            "pdu",
                            "busway",
                            "crac",
                            "crah",
                            "cable_tray",
                            "patch_panel",
                            "in_row_cooler",
                            "rear_door_hx",
                            "fire_panel",
                            "leak_sensor",
                        ],
                    )
                ),
                name="dcim_node_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(("power_feed__in", ["none", "feed_a", "feed_b", "dual"])),
                name="dcim_node_feed_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(("orientation_degrees__range", (0, 359))),
                name="dcim_node_orient_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("depth_mm__range", (100, 20000)),
                    ("height_mm__range", (50, 6000)),
                    ("width_mm__range", (100, 20000)),
                ),
                name="dcim_node_dims_valid",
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
                condition=models.Q(
                    models.Q(
                        ("surface_depth_mm__isnull", True),
                        ("surface_width_mm__isnull", True),
                    ),
                    models.Q(
                        ("surface_depth_mm__isnull", False),
                        ("surface_depth_mm__range", (100, 10000)),
                        ("surface_width_mm__isnull", False),
                        ("surface_width_mm__range", (100, 10000)),
                    ),
                    _connector="OR",
                ),
                name="bench_surface_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="bench",
            constraint=models.CheckConstraint(
                condition=models.Q(("shelf_count__range", (0, 4))),
                name="bench_shelf_count_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="bench",
            constraint=models.CheckConstraint(
                condition=models.Q(("lifecycle_status__in", ["planned", "in_service", "retired"])),
                name="bench_lifecycle_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="bench",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("rack_face", ""),
                        ("rack_unit__isnull", True),
                        ("rack_unit_height__isnull", True),
                    ),
                    models.Q(
                        ("rack_face__in", ["front", "rear"]),
                        ("rack_unit__range", (1, 60)),
                        ("rack_unit_height__range", (1, 60)),
                        ("setup_location__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="bench_rack_position",
            ),
        ),
        migrations.AddConstraint(
            model_name="bench",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("deleted_at__isnull", True), ("rack_unit__isnull", False)),
                expressions=[
                    ("setup_location", "="),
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
                name="bench_rack_no_overlap",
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
        migrations.CreateModel(
            name="FiveSCheck",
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
                    "pillar",
                    models.CharField(
                        choices=[
                            ("sort", "Sort"),
                            ("set_in_order", "Set in order"),
                            ("shine", "Shine"),
                            ("standardize", "Standardize"),
                            ("sustain", "Sustain"),
                        ],
                        max_length=16,
                    ),
                ),
                ("position", models.PositiveSmallIntegerField()),
                ("prompt", models.CharField(max_length=255)),
                (
                    "guidance",
                    models.TextField(
                        blank=True,
                        default="",
                        help_text="What counts as a problem; shown to auditors.",
                    ),
                ),
                ("weight", models.PositiveSmallIntegerField(default=1)),
                (
                    "photo_rule",
                    models.CharField(
                        choices=[
                            ("never", "Never"),
                            ("on_low", "When the score is low"),
                            ("always", "Always"),
                        ],
                        default="on_low",
                        max_length=16,
                    ),
                ),
                ("is_critical", models.BooleanField(default=False)),
                (
                    "auto_source",
                    models.CharField(
                        choices=[
                            ("none", "None"),
                            ("placement", "Equipment placement"),
                            ("calibration", "Calibration status"),
                            ("previous_fixes", "Previous fixes"),
                            ("schedule", "Schedule"),
                            ("trend", "Score trend"),
                        ],
                        default="none",
                        max_length=16,
                    ),
                ),
            ],
            options={
                "ordering": ("version_id", "pillar", "position"),
            },
        ),
        migrations.CreateModel(
            name="FiveSAudit",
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
                    "target_kind",
                    models.CharField(
                        choices=[
                            ("room", "Room"),
                            ("station", "Station"),
                            ("bench", "Bench"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("due_date", models.DateField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("scheduled", "Scheduled"),
                            ("in_progress", "In progress"),
                            ("submitted", "Submitted"),
                            ("reviewed", "Reviewed"),
                            ("cancelled", "Cancelled"),
                        ],
                        default="in_progress",
                        max_length=16,
                    ),
                ),
                (
                    "entry_mode",
                    models.CharField(
                        choices=[
                            ("live", "Direct entry"),
                            ("paper", "Print and enter later"),
                        ],
                        help_text="live: entered on a company device in the room; paper: printed, walked, entered later.",
                        max_length=16,
                    ),
                ),
                (
                    "conducted_date",
                    models.DateField(
                        blank=True,
                        help_text="The day the auditor walked the target.",
                        null=True,
                    ),
                ),
                ("sheet_printed_at", models.DateTimeField(blank=True, null=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                (
                    "cancel_reason",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                ("returned_count", models.PositiveSmallIntegerField(default=0)),
                ("review_comment", models.TextField(blank=True, default="")),
                ("notes", models.TextField(blank=True, default="")),
                ("total_pct", models.PositiveSmallIntegerField(blank=True, null=True)),
                (
                    "pillar_pct",
                    models.JSONField(
                        blank=True,
                        help_text='Per-pillar percent, e.g. {"sort": 84}.',
                        null=True,
                    ),
                ),
                (
                    "band",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("good", "Good"),
                            ("needs_work", "Needs work"),
                            ("poor", "Poor"),
                        ],
                        default="",
                        max_length=16,
                    ),
                ),
                ("capped_by_critical", models.BooleanField(default=False)),
                (
                    "auditor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="five_s_audits",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "previous_audit",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="next_audits",
                        to="labs.fivesaudit",
                    ),
                ),
                (
                    "reviewer",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reviewed_five_s_audits",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="submitted_five_s_audits",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "target_bench",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.bench",
                    ),
                ),
                (
                    "target_room",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.room",
                    ),
                ),
                (
                    "target_station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.station",
                    ),
                ),
            ],
            options={
                "ordering": ("-created", "-id"),
            },
        ),
        migrations.CreateModel(
            name="FiveSAnswer",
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
                    "pillar",
                    models.CharField(
                        choices=[
                            ("sort", "Sort"),
                            ("set_in_order", "Set in order"),
                            ("shine", "Shine"),
                            ("standardize", "Standardize"),
                            ("sustain", "Sustain"),
                        ],
                        max_length=16,
                    ),
                ),
                ("position", models.PositiveSmallIntegerField()),
                ("prompt", models.CharField(max_length=255)),
                ("guidance", models.TextField(blank=True, default="")),
                ("weight", models.PositiveSmallIntegerField()),
                (
                    "photo_rule",
                    models.CharField(
                        choices=[
                            ("never", "Never"),
                            ("on_low", "When the score is low"),
                            ("always", "Always"),
                        ],
                        max_length=16,
                    ),
                ),
                ("is_critical", models.BooleanField(default=False)),
                ("score", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("not_applicable", models.BooleanField(default=False)),
                ("remark", models.CharField(blank=True, default="", max_length=500)),
                ("hint", models.CharField(blank=True, default="", max_length=255)),
                ("hint_score", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("answered_at", models.DateTimeField(blank=True, null=True)),
                (
                    "answered_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="five_s_answers",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "audit",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="answers",
                        to="labs.fivesaudit",
                    ),
                ),
                (
                    "template_check",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="answers",
                        to="labs.fivescheck",
                    ),
                ),
            ],
            options={
                "ordering": ("audit_id", "id"),
            },
        ),
        migrations.CreateModel(
            name="FiveSFix",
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
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[("fix", "Fix"), ("red_tag", "Red tag")],
                        default="fix",
                        max_length=16,
                    ),
                ),
                ("title", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True, default="")),
                ("due_date", models.DateField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("done", "Done"),
                            ("verified", "Verified"),
                            ("cancelled", "Cancelled"),
                        ],
                        default="open",
                        max_length=16,
                    ),
                ),
                (
                    "red_tag_decision",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("dispose", "Dispose"),
                            ("move", "Move"),
                            ("keep", "Keep"),
                            ("return_to_owner", "Return to owner"),
                        ],
                        default="",
                        max_length=16,
                    ),
                ),
                (
                    "resource_uid",
                    models.UUIDField(
                        blank=True,
                        help_text="Optional inventory resource of a red tag.",
                        null=True,
                    ),
                ),
                ("ticket_key", models.CharField(blank=True, default="", max_length=32)),
                ("reopened_count", models.PositiveSmallIntegerField(default=0)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("last_comment", models.TextField(blank=True, default="")),
                (
                    "answer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fixes",
                        to="labs.fivesanswer",
                    ),
                ),
                (
                    "audit",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fixes",
                        to="labs.fivesaudit",
                    ),
                ),
                (
                    "completed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="completed_five_s_fixes",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="five_s_fixes",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "verified_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="verified_five_s_fixes",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("due_date", "id"),
            },
        ),
        migrations.CreateModel(
            name="FiveSFixEvent",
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
                    "event",
                    models.CharField(
                        choices=[
                            ("raised", "Raised"),
                            ("updated", "Updated"),
                            ("completed", "Completed"),
                            ("verified", "Verified"),
                            ("reopened", "Reopened"),
                            ("cancelled", "Cancelled"),
                        ],
                        max_length=16,
                    ),
                ),
                ("comment", models.TextField(blank=True, default="")),
                ("at", models.DateTimeField()),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="five_s_fix_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "fix",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events",
                        to="labs.fivesfix",
                    ),
                ),
            ],
            options={
                "ordering": ("fix_id", "at", "id"),
            },
        ),
        migrations.CreateModel(
            name="FiveSPhoto",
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
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("overview", "Overview"),
                            ("before", "Before"),
                            ("after", "After"),
                            ("general", "General"),
                        ],
                        default="general",
                        max_length=16,
                    ),
                ),
                ("storage_key", models.CharField(max_length=255, unique=True)),
                (
                    "original_filename",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "original_format",
                    models.CharField(
                        choices=[
                            ("jpeg", "JPEG"),
                            ("png", "PNG"),
                            ("webp", "WebP"),
                            ("heif", "HEIC/HEIF"),
                        ],
                        max_length=8,
                    ),
                ),
                (
                    "sequence",
                    models.PositiveSmallIntegerField(blank=True, help_text="P-number within the audit.", null=True),
                ),
                (
                    "file",
                    models.ImageField(
                        max_length=255,
                        upload_to=core.labs.models.auditing.five_s.five_s_photo_upload_path,
                    ),
                ),
                ("content_type", models.CharField(default="image/jpeg", max_length=64)),
                ("size", models.PositiveIntegerField()),
                (
                    "sha256",
                    models.CharField(
                        help_text="SHA-256 of the stored (re-encoded) file.",
                        max_length=64,
                    ),
                ),
                (
                    "original_sha256",
                    models.CharField(
                        help_text="SHA-256 of the uploaded bytes; the same file is attached once per audit or fix.",
                        max_length=64,
                    ),
                ),
                ("width", models.PositiveIntegerField()),
                ("height", models.PositiveIntegerField()),
                ("taken_at", models.DateTimeField()),
                (
                    "taken_at_source",
                    models.CharField(
                        choices=[
                            ("exif", "Camera (EXIF)"),
                            ("client", "File time"),
                            ("upload", "Upload time"),
                        ],
                        max_length=8,
                    ),
                ),
                ("time_mismatch", models.BooleanField(default=False)),
                ("caption", models.CharField(blank=True, default="", max_length=255)),
                (
                    "markup",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text="Shapes in 0-1 coordinates, at most 20.",
                    ),
                ),
                (
                    "scan_status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("clean", "Clean"),
                            ("infected", "Infected"),
                            ("failed", "Failed"),
                        ],
                        default="clean",
                        max_length=16,
                    ),
                ),
                ("deleted_at", models.DateTimeField(blank=True, null=True)),
                (
                    "answer",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="photos",
                        to="labs.fivesanswer",
                    ),
                ),
                (
                    "audit",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="photos",
                        to="labs.fivesaudit",
                    ),
                ),
                (
                    "fix",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="photos",
                        to="labs.fivesfix",
                    ),
                ),
                (
                    "uploaded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="five_s_photos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("audit_id", "sequence", "id"),
            },
        ),
        migrations.CreateModel(
            name="FiveSReferencePhoto",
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
                    "target_kind",
                    models.CharField(
                        choices=[
                            ("room", "Room"),
                            ("station", "Station"),
                            ("bench", "Bench"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("storage_key", models.CharField(max_length=255, unique=True)),
                (
                    "file",
                    models.ImageField(
                        max_length=255,
                        upload_to=core.labs.models.auditing.five_s.five_s_reference_upload_path,
                    ),
                ),
                ("content_type", models.CharField(default="image/jpeg", max_length=64)),
                ("size", models.PositiveIntegerField()),
                ("sha256", models.CharField(max_length=64)),
                ("width", models.PositiveIntegerField()),
                ("height", models.PositiveIntegerField()),
                ("caption", models.CharField(blank=True, default="", max_length=255)),
                ("replaced_at", models.DateTimeField(blank=True, null=True)),
                (
                    "target_bench",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.bench",
                    ),
                ),
                (
                    "target_room",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.room",
                    ),
                ),
                (
                    "target_station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.station",
                    ),
                ),
                (
                    "uploaded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="five_s_reference_photos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-created", "-id"),
            },
        ),
        migrations.CreateModel(
            name="FiveSSchedule",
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
                    "target_kind",
                    models.CharField(
                        choices=[
                            ("room", "Room"),
                            ("station", "Station"),
                            ("bench", "Bench"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "cadence",
                    models.CharField(
                        choices=[
                            ("weekly", "Weekly"),
                            ("every_2_weeks", "Every 2 weeks"),
                            ("monthly", "Monthly"),
                            ("every_2_months", "Every 2 months"),
                        ],
                        max_length=16,
                    ),
                ),
                ("start_date", models.DateField()),
                ("next_due_date", models.DateField()),
                ("lead_days", models.PositiveSmallIntegerField(default=2)),
                (
                    "rotation",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.BigIntegerField(),
                        blank=True,
                        default=list,
                        help_text="Auditor user ids in order.",
                        size=None,
                    ),
                ),
                ("rotation_index", models.PositiveSmallIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("missed_count", models.PositiveIntegerField(default=0)),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "target_bench",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.bench",
                    ),
                ),
                (
                    "target_room",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.room",
                    ),
                ),
                (
                    "target_station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="%(app_label)s_%(class)s_targets",
                        to="labs.station",
                    ),
                ),
            ],
            options={
                "ordering": ("next_due_date", "id"),
            },
        ),
        migrations.AddField(
            model_name="fivesaudit",
            name="schedule",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="audits",
                to="labs.fivesschedule",
            ),
        ),
        migrations.CreateModel(
            name="FiveSTemplate",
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
                    "code",
                    models.SlugField(
                        help_text="Stable key; the seed migration looks it up.",
                        max_length=64,
                        unique=True,
                    ),
                ),
                ("name", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "target_kinds",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(
                            choices=[
                                ("room", "Room"),
                                ("station", "Station"),
                                ("bench", "Bench"),
                            ],
                            max_length=16,
                        ),
                        help_text="Target kinds this template may audit (room, station, bench).",
                        size=None,
                    ),
                ),
                (
                    "is_active",
                    models.BooleanField(
                        default=True,
                        help_text="Inactive templates cannot start audits.",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
            ],
            options={
                "ordering": ("name", "id"),
            },
        ),
        migrations.AddField(
            model_name="fivesschedule",
            name="template",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="schedules",
                to="labs.fivestemplate",
            ),
        ),
        migrations.CreateModel(
            name="FiveSTemplateVersion",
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
                ("version", models.PositiveSmallIntegerField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("published", "Published"),
                            ("retired", "Retired"),
                        ],
                        default="draft",
                        max_length=16,
                    ),
                ),
                (
                    "good_from",
                    models.PositiveSmallIntegerField(
                        default=80,
                        help_text="Total percent from which the band is good.",
                    ),
                ),
                (
                    "poor_below",
                    models.PositiveSmallIntegerField(
                        default=60,
                        help_text="Total percent below which the band is poor.",
                    ),
                ),
                (
                    "photo_threshold",
                    models.PositiveSmallIntegerField(
                        default=2,
                        help_text="Answers scoring at or below this need a photo when the check's rule is on_low.",
                    ),
                ),
                ("require_overview_photo", models.BooleanField(default=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "published_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="published_five_s_template_versions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "template",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="labs.fivestemplate",
                    ),
                ),
            ],
            options={
                "ordering": ("template_id", "-version"),
            },
        ),
        migrations.AddField(
            model_name="fivescheck",
            name="version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="checks",
                to="labs.fivestemplateversion",
            ),
        ),
        migrations.AddField(
            model_name="fivesaudit",
            name="template_version",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="audits",
                to="labs.fivestemplateversion",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesanswer",
            constraint=models.UniqueConstraint(fields=("audit", "template_check"), name="five_s_answer_check_uniq"),
        ),
        migrations.AddConstraint(
            model_name="fivesanswer",
            constraint=models.CheckConstraint(condition=models.Q(("score__lte", 5)), name="five_s_answer_score_range"),
        ),
        migrations.AddConstraint(
            model_name="fivesanswer",
            constraint=models.CheckConstraint(
                condition=models.Q(("not_applicable", True), ("score__isnull", False), _negated=True),
                name="five_s_answer_score_or_na",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesanswer",
            constraint=models.CheckConstraint(
                condition=models.Q(("hint_score__lte", 5)),
                name="five_s_answer_hint_score_range",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesfix",
            index=models.Index(fields=["owner", "status", "due_date"], name="five_s_fix_owner_idx"),
        ),
        migrations.AddIndex(
            model_name="fivesfix",
            index=models.Index(fields=["audit", "status"], name="five_s_fix_audit_idx"),
        ),
        migrations.AddConstraint(
            model_name="fivesfix",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["fix", "red_tag"])),
                name="five_s_fix_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesfix",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["open", "done", "verified", "cancelled"])),
                name="five_s_fix_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesfix",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("red_tag_decision", ""),
                    models.Q(
                        ("kind", "red_tag"),
                        (
                            "red_tag_decision__in",
                            ["dispose", "move", "keep", "return_to_owner"],
                        ),
                    ),
                    _connector="OR",
                ),
                name="five_s_fix_red_tag_decision",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesfixevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "event__in",
                        [
                            "raised",
                            "updated",
                            "completed",
                            "verified",
                            "reopened",
                            "cancelled",
                        ],
                    )
                ),
                name="five_s_fix_event_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesphoto",
            index=models.Index(fields=["audit", "deleted_at"], name="five_s_photo_audit_idx"),
        ),
        migrations.AddConstraint(
            model_name="fivesphoto",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["overview", "before", "after", "general"])),
                name="five_s_photo_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesphoto",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("kind", "after"), _negated=True),
                    ("fix__isnull", False),
                    _connector="OR",
                ),
                name="five_s_photo_after_has_fix",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesphoto",
            constraint=models.CheckConstraint(
                condition=models.Q(("original_format__in", ["jpeg", "png", "webp", "heif"])),
                name="five_s_photo_format_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesphoto",
            constraint=models.CheckConstraint(
                condition=models.Q(("taken_at_source__in", ["exif", "client", "upload"])),
                name="five_s_photo_taken_source_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesphoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True), ("sequence__isnull", False)),
                fields=("audit", "sequence"),
                name="five_s_photo_sequence_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesphoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True), ("fix__isnull", True)),
                fields=("audit", "original_sha256"),
                name="five_s_photo_original_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesphoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(("deleted_at__isnull", True), ("fix__isnull", False)),
                fields=("fix", "original_sha256"),
                name="five_s_photo_after_original_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesreferencephoto",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("target_bench__isnull", True),
                        ("target_kind", "room"),
                        ("target_room__isnull", False),
                        ("target_station__isnull", True),
                    ),
                    models.Q(
                        ("target_bench__isnull", True),
                        ("target_kind", "station"),
                        ("target_room__isnull", True),
                        ("target_station__isnull", False),
                    ),
                    models.Q(
                        ("target_bench__isnull", False),
                        ("target_kind", "bench"),
                        ("target_room__isnull", True),
                        ("target_station__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="five_s_reference_exactly_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesreferencephoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(("replaced_at__isnull", True), ("target_room__isnull", False)),
                fields=("target_room",),
                name="five_s_reference_one_current_per_room",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesreferencephoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(("replaced_at__isnull", True), ("target_station__isnull", False)),
                fields=("target_station",),
                name="five_s_reference_one_current_per_station",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesreferencephoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(("replaced_at__isnull", True), ("target_bench__isnull", False)),
                fields=("target_bench",),
                name="five_s_reference_one_current_per_bench",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivestemplate",
            constraint=models.CheckConstraint(
                condition=models.Q(("target_kinds__len__gt", 0)),
                name="five_s_template_target_kinds_nonempty",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivestemplate",
            constraint=models.CheckConstraint(
                condition=models.Q(("target_kinds__contained_by", ["room", "station", "bench"])),
                name="five_s_template_target_kinds_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesschedule",
            index=models.Index(fields=["is_active", "next_due_date"], name="five_s_schedule_due_idx"),
        ),
        migrations.AddConstraint(
            model_name="fivesschedule",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("target_bench__isnull", True),
                        ("target_kind", "room"),
                        ("target_room__isnull", False),
                        ("target_station__isnull", True),
                    ),
                    models.Q(
                        ("target_bench__isnull", True),
                        ("target_kind", "station"),
                        ("target_room__isnull", True),
                        ("target_station__isnull", False),
                    ),
                    models.Q(
                        ("target_bench__isnull", False),
                        ("target_kind", "bench"),
                        ("target_room__isnull", True),
                        ("target_station__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="five_s_schedule_exactly_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesschedule",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "cadence__in",
                        ["weekly", "every_2_weeks", "monthly", "every_2_months"],
                    )
                ),
                name="five_s_schedule_cadence_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesschedule",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True), ("target_room__isnull", False)),
                fields=("target_room", "template"),
                name="five_s_schedule_one_active_per_room",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesschedule",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True), ("target_station__isnull", False)),
                fields=("target_station", "template"),
                name="five_s_schedule_one_active_per_station",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesschedule",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True), ("target_bench__isnull", False)),
                fields=("target_bench", "template"),
                name="five_s_schedule_one_active_per_bench",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivestemplateversion",
            constraint=models.UniqueConstraint(fields=("template", "version"), name="five_s_template_version_uniq"),
        ),
        migrations.AddConstraint(
            model_name="fivestemplateversion",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "published")),
                fields=("template",),
                name="five_s_one_published_version",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivestemplateversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["draft", "published", "retired"])),
                name="five_s_template_version_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivestemplateversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("good_from__lte", 100), ("poor_below__lt", models.F("good_from"))),
                name="five_s_template_version_bands_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivestemplateversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("photo_threshold__lte", 5)),
                name="five_s_template_version_threshold",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivestemplateversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "published"), _negated=True),
                    ("published_at__isnull", False),
                    _connector="OR",
                ),
                name="five_s_template_version_published_at",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivescheck",
            constraint=models.UniqueConstraint(
                fields=("version", "pillar", "position"),
                name="five_s_check_position_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivescheck",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "pillar__in",
                        ["sort", "set_in_order", "shine", "standardize", "sustain"],
                    )
                ),
                name="five_s_check_pillar_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivescheck",
            constraint=models.CheckConstraint(
                condition=models.Q(("weight__gte", 1), ("weight__lte", 3)),
                name="five_s_check_weight_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivescheck",
            constraint=models.CheckConstraint(
                condition=models.Q(("photo_rule__in", ["never", "on_low", "always"])),
                name="five_s_check_photo_rule_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivescheck",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "auto_source__in",
                        [
                            "none",
                            "placement",
                            "calibration",
                            "previous_fixes",
                            "schedule",
                            "trend",
                        ],
                    )
                ),
                name="five_s_check_auto_source_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesaudit",
            index=models.Index(
                fields=["target_room", "-conducted_date"],
                name="five_s_audit_room_walk_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesaudit",
            index=models.Index(
                fields=["target_station", "-conducted_date"],
                name="five_s_audit_station_walk_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesaudit",
            index=models.Index(
                fields=["target_bench", "-conducted_date"],
                name="five_s_audit_bench_walk_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesaudit",
            index=models.Index(
                fields=["status", "entry_mode", "sheet_printed_at"],
                name="five_s_audit_entry_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="fivesaudit",
            index=models.Index(fields=["status", "due_date"], name="five_s_audit_status_due_idx"),
        ),
        migrations.AddIndex(
            model_name="fivesaudit",
            index=models.Index(fields=["auditor", "status"], name="five_s_audit_auditor_idx"),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("target_bench__isnull", True),
                        ("target_kind", "room"),
                        ("target_room__isnull", False),
                        ("target_station__isnull", True),
                    ),
                    models.Q(
                        ("target_bench__isnull", True),
                        ("target_kind", "station"),
                        ("target_room__isnull", True),
                        ("target_station__isnull", False),
                    ),
                    models.Q(
                        ("target_bench__isnull", False),
                        ("target_kind", "bench"),
                        ("target_room__isnull", True),
                        ("target_station__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="five_s_audit_exactly_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "status__in",
                        [
                            "scheduled",
                            "in_progress",
                            "submitted",
                            "reviewed",
                            "cancelled",
                        ],
                    )
                ),
                name="five_s_audit_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(("entry_mode__in", ["live", "paper"])),
                name="five_s_audit_entry_mode_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("band", ""),
                    ("band__in", ["good", "needs_work", "poor"]),
                    _connector="OR",
                ),
                name="five_s_audit_band_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("status__in", ("scheduled", "in_progress")),
                    ("target_room__isnull", False),
                ),
                fields=("target_room",),
                name="five_s_audit_one_open_per_room",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("status__in", ("scheduled", "in_progress")),
                    ("target_station__isnull", False),
                ),
                fields=("target_station",),
                name="five_s_audit_one_open_per_station",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("status__in", ("scheduled", "in_progress")),
                    ("target_bench__isnull", False),
                ),
                fields=("target_bench",),
                name="five_s_audit_one_open_per_bench",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.UniqueConstraint(
                condition=models.Q(("schedule__isnull", False)),
                fields=("schedule", "due_date"),
                name="five_s_audit_schedule_due_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(("returned_count__lte", 1)),
                name="five_s_audit_returned_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status__in", ("submitted", "reviewed")), _negated=True),
                    models.Q(
                        ("conducted_date__isnull", False),
                        ("submitted_at__isnull", False),
                        ("total_pct__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="five_s_audit_scored_fields",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ("submitted", "reviewed")),
                    models.Q(("pillar_pct__isnull", True), ("total_pct__isnull", True)),
                    _connector="OR",
                ),
                name="five_s_audit_scores_only_when_scored",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(("total_pct__lte", 100)),
                name="five_s_audit_total_pct_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "reviewed"), _negated=True),
                    ("reviewed_at__isnull", False),
                    _connector="OR",
                ),
                name="five_s_audit_reviewed_at",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "cancelled"), _negated=True),
                    ("cancelled_at__isnull", False),
                    _connector="OR",
                ),
                name="five_s_audit_cancelled_at",
            ),
        ),
        migrations.AddConstraint(
            model_name="fivesaudit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ("scheduled", "cancelled")),
                    ("started_at__isnull", False),
                    _connector="OR",
                ),
                name="five_s_audit_started_at",
            ),
        ),
        migrations.AddField(
            model_name="bench",
            name="setup_template",
            field=models.ForeignKey(
                blank=True,
                help_text="The set-up this bench is meant to follow; used to check its units and connections.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="benches",
                to="labs.benchsetuptemplate",
            ),
        ),
        migrations.CreateModel(
            name="BenchSetupTemplateConnection",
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
                    "connection_type",
                    models.CharField(
                        choices=[
                            ("power", "DC power"),
                            ("ac_power", "AC power"),
                            ("wire", "Wire (single)"),
                            ("ground", "Ground (earth)"),
                            ("usb", "USB"),
                            ("debug", "Debug (JTAG/SWD)"),
                            ("serial", "Serial"),
                            ("can", "CAN"),
                            ("lin", "LIN"),
                            ("flexray", "FlexRay"),
                            ("ethernet_t1", "T1 Ethernet (automotive)"),
                            ("ethernet", "Ethernet"),
                            ("fiber", "Fiber (optical)"),
                            ("wifi", "Wi-Fi"),
                            ("bluetooth", "Bluetooth"),
                            ("video", "Video (HDMI, DisplayPort)"),
                            ("camera_link", "Camera link (GMSL, FPD-Link)"),
                            ("measurement", "Measurement"),
                            ("digital_io", "Digital I/O"),
                            ("trigger", "Trigger (sync)"),
                            ("rf", "RF (coax, antenna)"),
                            ("other", "Other"),
                        ],
                        max_length=16,
                    ),
                ),
                ("is_optional", models.BooleanField(default=False)),
                (
                    "source_item",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="connections_out",
                        to="labs.benchsetuptemplateitem",
                    ),
                ),
                (
                    "target_item",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="connections_in",
                        to="labs.benchsetuptemplateitem",
                    ),
                ),
            ],
            options={
                "ordering": (
                    "source_item__position",
                    "target_item__position",
                    "connection_type",
                    "pk",
                ),
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("source_item", models.F("target_item")), _negated=True),
                        name="bench_setup_connection_two_lines",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "connection_type__in",
                                [
                                    "power",
                                    "ac_power",
                                    "wire",
                                    "ground",
                                    "usb",
                                    "debug",
                                    "serial",
                                    "can",
                                    "lin",
                                    "flexray",
                                    "ethernet_t1",
                                    "ethernet",
                                    "fiber",
                                    "wifi",
                                    "bluetooth",
                                    "video",
                                    "camera_link",
                                    "measurement",
                                    "digital_io",
                                    "trigger",
                                    "rf",
                                    "other",
                                ],
                            )
                        ),
                        name="bench_setup_connection_type_valid",
                    ),
                    models.UniqueConstraint(
                        fields=("source_item", "target_item", "connection_type"),
                        name="bench_setup_connection_unique",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="EquipmentConnection",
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
                    "connection_type",
                    models.CharField(
                        choices=[
                            ("power", "DC power"),
                            ("ac_power", "AC power"),
                            ("wire", "Wire (single)"),
                            ("ground", "Ground (earth)"),
                            ("usb", "USB"),
                            ("debug", "Debug (JTAG/SWD)"),
                            ("serial", "Serial"),
                            ("can", "CAN"),
                            ("lin", "LIN"),
                            ("flexray", "FlexRay"),
                            ("ethernet_t1", "T1 Ethernet (automotive)"),
                            ("ethernet", "Ethernet"),
                            ("fiber", "Fiber (optical)"),
                            ("wifi", "Wi-Fi"),
                            ("bluetooth", "Bluetooth"),
                            ("video", "Video (HDMI, DisplayPort)"),
                            ("camera_link", "Camera link (GMSL, FPD-Link)"),
                            ("measurement", "Measurement"),
                            ("digital_io", "Digital I/O"),
                            ("trigger", "Trigger (sync)"),
                            ("rf", "RF (coax, antenna)"),
                            ("other", "Other"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "source_port",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "target_port",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "cable_label",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                ("note", models.CharField(blank=True, default="", max_length=255)),
                ("connected_at", models.DateTimeField()),
                ("disconnected_at", models.DateTimeField(blank=True, null=True)),
                (
                    "end_reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("removed", "Disconnected"),
                            ("unit_moved", "A unit moved"),
                            ("unit_gone", "A unit left the inventory"),
                        ],
                        default="",
                        max_length=16,
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "source",
                    models.ForeignKey(
                        help_text="The supply (power), the host (data) or the unit that sends (video, signals).",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="connections_out",
                        to="labs.equipment",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        help_text="The consumer (power), the device (data) or the unit that receives (video, signals).",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="connections_in",
                        to="labs.equipment",
                    ),
                ),
            ],
            options={
                "ordering": ("-connected_at", "-pk"),
                "indexes": [
                    models.Index(
                        condition=models.Q(("disconnected_at__isnull", True)),
                        fields=["target"],
                        name="equipment_connection_target",
                    )
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("source", models.F("target")), _negated=True),
                        name="equipment_connection_two_units",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "connection_type__in",
                                [
                                    "power",
                                    "ac_power",
                                    "wire",
                                    "ground",
                                    "usb",
                                    "debug",
                                    "serial",
                                    "can",
                                    "lin",
                                    "flexray",
                                    "ethernet_t1",
                                    "ethernet",
                                    "fiber",
                                    "wifi",
                                    "bluetooth",
                                    "video",
                                    "camera_link",
                                    "measurement",
                                    "digital_io",
                                    "trigger",
                                    "rf",
                                    "other",
                                ],
                            )
                        ),
                        name="equipment_connection_type_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("disconnected_at__isnull", True), ("end_reason", "")),
                            models.Q(
                                ("disconnected_at__isnull", False),
                                (
                                    "end_reason__in",
                                    ["removed", "unit_moved", "unit_gone"],
                                ),
                            ),
                            _connector="OR",
                        ),
                        name="equipment_connection_end_reason",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("disconnected_at__isnull", True),
                            ("disconnected_at__gte", models.F("connected_at")),
                            _connector="OR",
                        ),
                        name="equipment_connection_end_after",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("disconnected_at__isnull", True)),
                        fields=(
                            "source",
                            "target",
                            "connection_type",
                            "source_port",
                            "target_port",
                        ),
                        name="one_active_equipment_connection",
                    ),
                ],
            },
        ),
        # Hand-written, last: triggers, seeds and the partitioned telemetry table (see the module docstring).
        migrations.RunSQL(APPEND_ONLY_SQL, reverse_sql=APPEND_ONLY_REVERSE_SQL),
        migrations.RunPython(seed_requisition_priorities, unseed_requisition_priorities),
        migrations.RunPython(seed_metrics, remove_metrics),
        migrations.RunSQL(READING_SQL, reverse_sql="DROP TABLE IF EXISTS labs_telemetryreading CASCADE;"),
        migrations.RunPython(seed_thresholds, unseed_thresholds),
        migrations.RunPython(seed_energy_metric, unseed_energy_metric),
        migrations.RunPython(seed_currencies, unseed_currencies),
        migrations.RunPython(seed_five_s_template, remove_five_s_template),
    ]
