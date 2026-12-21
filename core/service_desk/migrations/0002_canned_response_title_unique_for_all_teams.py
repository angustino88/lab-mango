"""One active canned response title for "every agent" (team NULL), as for each team (audit F07 follow-up).

The constraint keeps its name, so the IntegrityError -> 409 mapping in ``manage_catalog`` still finds it. The check
before the swap stops the migration with a clear message when active duplicates already exist; it changes no data,
so the owner decides which duplicate to rename or deactivate. ``lock_timeout`` bounds the wait for the table lock
the constraint swap takes. Rollback: reversing restores the old constraint (NULL teams distinct again).
"""

from django.db import migrations, models
from django.db.models import Count


def refuse_existing_duplicates(apps, schema_editor):
    canned = apps.get_model("service_desk", "CannedResponse")
    duplicates = (
        canned.objects.filter(is_active=True, team__isnull=True)
        .values("title")
        .annotate(rows=Count("id"))
        .filter(rows__gt=1)
        .count()
    )
    if duplicates:
        raise RuntimeError(
            f"{duplicates} canned response title(s) are active more than once for every agent (team empty). "
            "Rename or deactivate the extra rows, then run this migration again."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("service_desk", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL("SET LOCAL lock_timeout = '5s'", reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(refuse_existing_duplicates, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="cannedresponse",
            name="unique_active_canned_response_title_team",
        ),
        migrations.AddConstraint(
            model_name="cannedresponse",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("title", "team"),
                name="unique_active_canned_response_title_team",
                nulls_distinct=False,
            ),
        ),
    ]
