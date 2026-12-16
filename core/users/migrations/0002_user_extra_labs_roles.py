"""Extra Labs roles: ``User.extra_labs_roles`` and the Lab Finance role (``finance``) for URS groups.

Written plan (AGENTS.md rule 6), 2026-12-16: additive. ``User.extra_labs_roles`` is a new array column that defaults
to empty, with a check constraint limiting it to ``storekeeper`` and ``finance``. ``URSGroup.labs_role`` gains the
``finance`` choice and its check constraint is replaced by one that also allows it. No data is migrated. The change
in who holds ``finance.manage`` (now Lab Finance, not Lab Coordinator) is in code, not here. Reversing drops the
column and so removes directly given extra roles.
"""

import django.contrib.postgres.fields
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="ursgroup",
            name="users_ursgroup_valid_labs_role",
        ),
        migrations.AddField(
            model_name="user",
            name="extra_labs_roles",
            field=django.contrib.postgres.fields.ArrayField(
                base_field=models.CharField(
                    choices=[
                        ("storekeeper", "Lab Storekeeper"),
                        ("finance", "Lab Finance"),
                    ],
                    max_length=20,
                ),
                blank=True,
                default=list,
                help_text="Lab Storekeeper or Lab Finance, given to this person directly in addition to the roles of their URS groups. They count only while the person is a Lab Coordinator or Lab Administrator. URS sync does not change them.",
                size=None,
                verbose_name="Extra Labs roles",
            ),
        ),
        migrations.AlterField(
            model_name="ursgroup",
            name="labs_role",
            field=models.CharField(
                blank=True,
                choices=[
                    ("admin", "Lab Administrator"),
                    ("coord", "Lab Coordinator"),
                    ("storekeeper", "Lab Storekeeper"),
                    ("finance", "Lab Finance"),
                    ("member", "Lab Member"),
                ],
                default="",
                help_text="Labs role granted to members of the linked Django group. Empty grants no Labs role.",
                max_length=20,
                verbose_name="Labs role",
            ),
        ),
        migrations.AddConstraint(
            model_name="ursgroup",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "labs_role__in",
                        ["", "admin", "coord", "storekeeper", "finance", "member"],
                    )
                ),
                name="users_ursgroup_valid_labs_role",
            ),
        ),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.CheckConstraint(
                condition=models.Q(("extra_labs_roles__contained_by", ["storekeeper", "finance"])),
                name="users_user_valid_extra_labs_roles",
            ),
        ),
    ]
