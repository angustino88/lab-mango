import uuid

import django.utils.timezone
import model_utils.fields
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="AgentIdentity",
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
                    "agent_uid",
                    models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
                ),
                ("public_key", models.TextField(blank=True, default="")),
                (
                    "public_key_sha256",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "key_algorithm",
                    models.CharField(
                        blank=True,
                        choices=[("Ed25519", "Ed25519")],
                        default="",
                        max_length=8,
                    ),
                ),
                (
                    "key_storage",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("tpm", "TPM"),
                            ("os_keystore", "OS keystore"),
                            ("software", "Software key store"),
                        ],
                        default="",
                        max_length=16,
                    ),
                ),
                (
                    "fingerprint",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("active", "Active"),
                            ("revoked", "Revoked"),
                            ("decommissioned", "Decommissioned"),
                        ],
                        default="pending",
                        max_length=16,
                    ),
                ),
                (
                    "agent_version",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                ("last_seen_at", models.DateTimeField(blank=True, null=True)),
                ("enrolled_at", models.DateTimeField(blank=True, null=True)),
                ("key_rotated_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "db_table": "labs_agentidentity",
            },
        ),
        migrations.CreateModel(
            name="EnrollmentGrant",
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
                ("token_hash", models.CharField(max_length=64, unique=True)),
                ("expires_at", models.DateTimeField()),
                ("used_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "db_table": "labs_enrollmentgrant",
            },
        ),
    ]
