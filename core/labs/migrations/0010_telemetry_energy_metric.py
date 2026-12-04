"""Seed the `energy_wh` counter metric (docs/proposals/environment-telemetry.md §12, metering only).

Migration plan: data only, one reference row in `labs_metricdefinition` (update_or_create, so a rerun or an
existing row is harmless). No schema change, no lock beyond the single-row write. Reverse: delete the row only
while no channel or reading uses it (the PROTECT foreign keys from channels refuse otherwise, which keeps
history safe).
"""

from decimal import Decimal

from django.db import migrations

ENERGY = {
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


def seed(apps, schema_editor):
    metric = apps.get_model("labs", "MetricDefinition")
    metric.objects.using(schema_editor.connection.alias).update_or_create(key="energy_wh", defaults=ENERGY)


def unseed(apps, schema_editor):
    metric = apps.get_model("labs", "MetricDefinition")
    channel = apps.get_model("labs", "TelemetryChannel")
    alias = schema_editor.connection.alias
    if not channel.objects.using(alias).filter(metric_id="energy_wh").exists():
        metric.objects.using(alias).filter(key="energy_wh").delete()


class Migration(migrations.Migration):
    dependencies = [("labs", "0009_telemetry_scan_requests")]

    operations = [migrations.RunPython(seed, unseed)]
