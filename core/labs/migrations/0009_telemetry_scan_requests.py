"""Scan requests and probe results on telemetry sources (docs/proposals/environment-telemetry.md §7.3).

Migration plan: three new columns on `labs_telemetrydevice`, all nullable or with a constant default, so
PostgreSQL adds them without rewriting the table; no data migration and no lock beyond the brief ALTER.
Reverse: drop the three columns (scan requests and probe results are lost; nothing else reads them).
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("labs", "0008_telemetry_history"),
    ]

    operations = [
        migrations.AddField(
            model_name="telemetrydevice",
            name="last_probe",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="Sources: kind-specific probe findings (Modbus: unit IDs that answered).",
            ),
        ),
        migrations.AddField(
            model_name="telemetrydevice",
            name="last_probe_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="telemetrydevice",
            name="scan_requested_at",
            field=models.DateTimeField(
                blank=True,
                help_text="Sources: staff asked its gateway to probe it; cleared when a probe arrives.",
                null=True,
            ),
        ),
    ]
