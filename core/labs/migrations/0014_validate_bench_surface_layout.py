from django.contrib.postgres.operations import ValidateConstraint
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("labs", "0013_bench_surface_layout")]
    operations = [
        migrations.RunSQL("SET LOCAL lock_timeout = '5s'", migrations.RunSQL.noop),
        ValidateConstraint("bench", "bench_surface_complete"),
        ValidateConstraint("bench", "bench_shelf_count_valid"),
        ValidateConstraint("equipmentassignment", "equipment_placement_layout_bench_only"),
        ValidateConstraint("equipmentassignment", "equipment_placement_layout_complete"),
        ValidateConstraint("equipmentassignment", "equipment_placement_layout_range"),
    ]
