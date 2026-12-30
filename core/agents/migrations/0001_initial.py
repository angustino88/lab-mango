import uuid

import django.db.models.deletion
import django.db.models.functions.comparison
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
import model_utils.fields
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("labs", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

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
                ("app_public_key", models.TextField(blank=True, default="")),
                (
                    "app_public_key_sha256",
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
                ("service_last_seen_at", models.DateTimeField(blank=True, null=True)),
                ("enrolled_at", models.DateTimeField(blank=True, null=True)),
                ("key_rotated_at", models.DateTimeField(blank=True, null=True)),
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
                        related_name="agent_identities",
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
                (
                    "agent",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="enrollment_grants",
                        to="agents.agentidentity",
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
                "db_table": "labs_enrollmentgrant",
            },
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
        migrations.AddConstraint(
            model_name="agentidentity",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("app_public_key_sha256", ""),
                    models.Q(("app_public_key_sha256", models.F("public_key_sha256")), _negated=True),
                    _connector="OR",
                ),
                name="agent_app_key_differs",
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
        migrations.CreateModel(
            name="AgentCommand",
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
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("restart", "Restart"),
                            ("shutdown", "Shut down"),
                            ("logoff", "Log off user"),
                            ("lock", "Lock screen"),
                            ("restart_agent", "Restart agent"),
                            ("collect_logs", "Get agent log"),
                            ("list_processes", "List processes"),
                            ("run_command", "Run command"),
("install_software", "Install software"),
("remove_software", "Remove software"),
                        ],
                        max_length=16,
                    ),
                ),
                ("params", models.JSONField(default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("queued", "Queued"),
                            ("dispatched", "Dispatched"),
                            ("acked", "Acknowledged"),
                            ("reboot_pending", "Reboot pending"),
                            ("succeeded", "Succeeded"),
                            ("failed", "Failed"),
                            ("timed_out", "Timed out"),
                            ("expired", "Expired"),
                            ("cancelled", "Cancelled"),
                            ("rejected_by_agent", "Rejected by agent"),
                        ],
                        default="queued",
                        max_length=20,
                    ),
                ),
                ("override_active_session", models.BooleanField(default=False)),
                ("reason", models.CharField(blank=True, default="", max_length=500)),
                (
                    "request_mac",
                    models.CharField(
                        blank=True, default="", editable=False, max_length=64
                    ),
                ),
                ("envelope", models.JSONField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("expires_at", models.DateTimeField()),
                ("dispatched_at", models.DateTimeField(blank=True, null=True)),
                ("lease_expires_at", models.DateTimeField(blank=True, null=True)),
                ("acked_at", models.DateTimeField(blank=True, null=True)),
                ("reboot_pending_at", models.DateTimeField(blank=True, null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("pre_boot_at", models.DateTimeField(blank=True, null=True)),
                ("post_boot_at", models.DateTimeField(blank=True, null=True)),
                (
                    "result_code",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "result_detail",
                    models.CharField(blank=True, default="", max_length=1024),
                ),
                ("result", models.JSONField(blank=True, null=True)),
                (
                    "agent",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="commands",
                        to="agents.agentidentity",
                    ),
                ),
                (
                    "cancelled_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cancelled_agent_commands",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="agent_commands",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "agents_agentcommand",
                "ordering": ("-created_at", "-pk"),
                "indexes": [
                    models.Index(
                        fields=["agent", "-created_at"], name="agent_command_agent_idx"
                    ),
                    models.Index(
                        fields=["status", "expires_at"],
                        name="agent_command_status_exp_idx",
                    ),
                    models.Index(
                        fields=["created_by", "created_at"],
                        name="agent_command_actor_idx",
                    ),
                    models.Index(
                        condition=models.Q(("result__isnull", False)),
                        fields=["completed_at"],
                        name="agent_command_result_age_idx",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(
                            (
                                "status__in",
                                ("queued", "dispatched", "acked", "reboot_pending"),
                            )
                        ),
                        fields=("agent",),
                        name="agent_command_one_open_per_agent",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "status__in",
                                [
                                    "queued",
                                    "dispatched",
                                    "acked",
                                    "reboot_pending",
                                    "succeeded",
                                    "failed",
                                    "timed_out",
                                    "expired",
                                    "cancelled",
                                    "rejected_by_agent",
                                ],
                            )
                        ),
                        name="agent_command_status_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "action__in",
                                [
                                    "restart",
                                    "shutdown",
                                    "logoff",
                                    "lock",
                                    "restart_agent",
                                    "collect_logs",
                                    "list_processes",
                                    "run_command",
                                    "install_software",
                                    "remove_software",
                                ],
                            )
                        ),
                        name="agent_command_action_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("override_active_session", False),
                            models.Q(("reason", ""), _negated=True),
                            _connector="OR",
                        ),
                        name="agent_command_override_needs_reason",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("action__in", ["shutdown", "run_command"]), _negated=True),
                            models.Q(("reason", ""), _negated=True),
                            _connector="OR",
                        ),
                        name="agent_command_needs_reason",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("expires_at__gt", models.F("created_at"))),
                        name="agent_command_expiry_after_create",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("completed_at__isnull", True),
                                (
                                    "status__in",
                                    ("queued", "dispatched", "acked", "reboot_pending"),
                                ),
                            ),
                            models.Q(
                                ("completed_at__isnull", False),
                                (
                                    "status__in",
                                    (
                                        "succeeded",
                                        "failed",
                                        "timed_out",
                                        "expired",
                                        "cancelled",
                                        "rejected_by_agent",
                                    ),
                                ),
                            ),
                            _connector="OR",
                        ),
                        name="agent_command_completed_iff_terminal",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("cancelled_by__isnull", True),
                            ("status", "cancelled"),
                            _connector="OR",
                        ),
                        name="agent_command_cancelled_by_only_cancelled",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("status", "queued"),
                            ("dispatched_at__isnull", False),
                            ("status__in", ("expired", "cancelled")),
                            _connector="OR",
                        ),
                        name="agent_command_dispatched_at_set",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                (
                                    "status__in",
                                    (
                                        "acked",
                                        "reboot_pending",
                                        "succeeded",
                                        "failed",
                                        "timed_out",
                                    ),
                                ),
                                _negated=True,
                            ),
                            ("acked_at__isnull", False),
                            _connector="OR",
                        ),
                        name="agent_command_acked_at_set",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("status", "dispatched"), _negated=True),
                            ("envelope__isnull", False),
                            _connector="OR",
                        ),
                        name="agent_command_dispatched_is_signed",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("result__isnull", True),
                            ("status__in", ["succeeded", "failed"]),
                            _connector="OR",
                        ),
                        name="agent_command_result_only_finished",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("result__isnull", True),
                            django.db.models.lookups.LessThanOrEqual(
                                django.db.models.functions.text.Length(
                                    django.db.models.functions.comparison.Cast(
                                        "result", output_field=models.TextField()
                                    )
                                ),
                                262144,
                            ),
                            _connector="OR",
                        ),
                        name="agent_command_result_bounded",
                    ),
                ],
            },
        ),
            migrations.CreateModel(
            name="AgentSoftware",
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
                    "packages",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text='[{"name": ..., "version": ...}]',
                    ),
                ),
                (
                    "chocolatey_version",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "not_ready_reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            (
                                "chocolatey_missing",
                                "Chocolatey is not installed on this computer",
                            ),
                            (
                                "tls_not_verified",
                                "The agent does not verify the server's certificate",
                            ),
                            (
                                "unsafe_permissions",
                                "A folder the agent needs can be changed by users of this computer",
                            ),
                        ],
                        default="",
                        max_length=32,
                    ),
                ),
                ("reported_at", models.DateTimeField()),
            ],
            options={
                "db_table": "agents_agentsoftware",
            },
        ),
        migrations.CreateModel(
            name="SoftwareCatalogState",
            fields=[
                (
                    "id",
                    models.PositiveSmallIntegerField(
                        default=1, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "synced_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Last sync that read the whole repository.",
                        null=True,
                    ),
                ),
                ("attempted_at", models.DateTimeField(blank=True, null=True)),
                (
                    "error_code",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Why the last attempt failed.",
                        max_length=32,
                    ),
                ),
            ],
            options={
                "db_table": "agents_softwarecatalogstate",
            },
        ),
        migrations.CreateModel(
            name="SoftwarePackage",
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
                    "name",
                    models.CharField(
                        help_text="NuGet package ID, for example 7zip.", max_length=100
                    ),
                ),
                ("title", models.CharField(blank=True, default="", max_length=200)),
                ("summary", models.CharField(blank=True, default="", max_length=500)),
                (
                    "latest_version",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Newest listed release; a prerelease only if there is no other.",
                        max_length=64,
                    ),
                ),
                ("is_listed", models.BooleanField(default=True)),
            ],
            options={
                "db_table": "agents_softwarepackage",
                "ordering": ("name", "pk"),
            },
        ),
        migrations.CreateModel(
            name="SoftwareRelease",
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
                ("version", models.CharField(max_length=64)),
                (
                    "sha512",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Lowercase hex; empty: not installable.",
                        max_length=128,
                    ),
                ),
                ("size_bytes", models.BigIntegerField(blank=True, null=True)),
                (
                    "dependencies",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text='[{"name": ..., "range": NuGet range}]',
                    ),
                ),
                (
                    "download_url",
                    models.CharField(blank=True, default="", max_length=1000),
                ),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("is_prerelease", models.BooleanField(default=False)),
                ("is_listed", models.BooleanField(default=True)),
            ],
            options={
                "db_table": "agents_softwarerelease",
                "ordering": ("package_id", "pk"),
            },
        ),
        migrations.AddIndex(
            model_name="agentcommand",
            index=models.Index(
                fields=["action", "-created_at"], name="agent_command_action_idx"
            ),
        ),
        migrations.AddField(
            model_name="agentsoftware",
            name="agent",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="software",
                to="agents.agentidentity",
            ),
        ),
        migrations.AddConstraint(
            model_name="softwarecatalogstate",
            constraint=models.CheckConstraint(
                condition=models.Q(("id", 1)), name="software_catalog_state_single_row"
            ),
        ),
        migrations.AddConstraint(
            model_name="softwarepackage",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="software_package_name_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="softwarepackage",
            constraint=models.CheckConstraint(
                condition=models.Q(("name", ""), _negated=True),
                name="software_package_has_name",
            ),
        ),
        migrations.AddField(
            model_name="softwarerelease",
            name="package",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="releases",
                to="agents.softwarepackage",
            ),
        ),
        migrations.AddConstraint(
            model_name="agentsoftware",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "not_ready_reason__in",
                        [
                            "",
                            "chocolatey_missing",
                            "tls_not_verified",
                            "unsafe_permissions",
                        ],
                    )
                ),
                name="agent_software_not_ready_reason_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="softwarerelease",
            constraint=models.UniqueConstraint(
                models.F("package"),
                django.db.models.functions.text.Lower("version"),
                name="software_release_version_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="softwarerelease",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("sha512", ""),
                    ("sha512__regex", "^[0-9a-f]{128}$"),
                    _connector="OR",
                ),
                name="software_release_sha512_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="softwarerelease",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("size_bytes__isnull", True),
                    ("size_bytes__gte", 0),
                    _connector="OR",
                ),
                name="software_release_size_positive",
            ),
        ),
    ]
