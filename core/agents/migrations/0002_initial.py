import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("agents", "0001_initial"),
        ("labs", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="agentidentity",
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
            model_name="agentidentity",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="agent_identities",
                to="labs.equipment",
            ),
        ),
        migrations.AddField(
            model_name="agentidentity",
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
            model_name="enrollmentgrant",
            name="agent",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="enrollment_grants",
                to="agents.agentidentity",
            ),
        ),
        migrations.AddField(
            model_name="enrollmentgrant",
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
            model_name="enrollmentgrant",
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
        migrations.AddIndex(
            model_name="agentidentity",
            index=models.Index(fields=["state", "last_seen_at"], name="agent_state_seen_idx"),
        ),
        migrations.AddConstraint(
            model_name="agentidentity",
            constraint=models.UniqueConstraint(
                condition=models.Q(("state__in", ("active", "pending"))),
                fields=("equipment",),
                name="agent_one_live_per_equipment",
            ),
        ),
        migrations.AddConstraint(
            model_name="agentidentity",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("state", "active"), _negated=True),
                    models.Q(("public_key__gt", ""), ("public_key_sha256__gt", "")),
                    _connector="OR",
                ),
                name="active_agent_has_public_key",
            ),
        ),
        migrations.AddConstraint(
            model_name="agentidentity",
            constraint=models.CheckConstraint(
                condition=models.Q(("key_algorithm", ""), ("key_algorithm", "Ed25519"), _connector="OR"),
                name="agent_key_algorithm_ed25519",
            ),
        ),
        migrations.AddConstraint(
            model_name="agentidentity",
            constraint=models.UniqueConstraint(
                condition=models.Q(("public_key_sha256", ""), _negated=True),
                fields=("public_key_sha256",),
                name="agent_public_key_sha256_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="enrollmentgrant",
            index=models.Index(fields=["expires_at", "used_at"], name="agent_grant_expiry_idx"),
        ),
        migrations.AddConstraint(
            model_name="enrollmentgrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("used_at__isnull", True),
                    ("revoked_at__isnull", True),
                    _connector="OR",
                ),
                name="agent_grant_not_used_and_revoked",
            ),
        ),
    ]
