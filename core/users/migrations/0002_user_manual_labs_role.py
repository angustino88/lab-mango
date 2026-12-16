"""Add ``User.manual_labs_role``: a Labs role a superuser gives one person directly (Lab Storekeeper only).

Written plan (AGENTS.md rule 6), 2026-12-16: additive. A new column with an empty default (every existing user keeps
exactly the roles their URS groups grant) and a check constraint limiting it to ``""`` or ``"storekeeper"``. No data
is migrated. Reversing drops the column and so removes manual grants.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="manual_labs_role",
            field=models.CharField(
                blank=True,
                choices=[("storekeeper", "Lab Storekeeper")],
                default="",
                help_text="Granted to this person directly, in addition to the roles of their URS groups. URS sync does not change it. Only Lab Storekeeper can be given this way. URS still decides whether the account is active: a URS-managed person in no URS group is deactivated.",
                max_length=20,
                verbose_name="Manual Labs role",
            ),
        ),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.CheckConstraint(
                condition=models.Q(("manual_labs_role__in", ["", "storekeeper"])),
                name="users_user_valid_manual_labs_role",
            ),
        ),
    ]
