import uuid

import django.db.models.deletion
import django.utils.timezone
import model_utils.fields
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Notification",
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
                ("message", models.CharField(default="", max_length=255)),
                (
                    "details",
                    models.CharField(blank=True, default="", max_length=255, null=True),
                ),
                (
                    "message_type",
                    models.CharField(
                        choices=[
                            ("success", "Success"),
                            ("error", "Error"),
                            ("warning", "Warning"),
                            ("info", "Info"),
                        ],
                        default="info",
                        max_length=255,
                    ),
                ),
                (
                    "display_mode",
                    models.CharField(
                        choices=[
                            ("alert", "One-time alert"),
                            ("banner", "Expiring banner"),
                        ],
                        default="alert",
                        help_text="One-time alert pops up once and lives in the bell inbox; expiring banner stays pinned at the top until expiry or dismissal.",
                        max_length=16,
                    ),
                ),
                (
                    "is_dismissible",
                    models.BooleanField(
                        default=True,
                        help_text="Banners only: when unchecked, the banner stays pinned until expiry and cannot be dismissed.",
                    ),
                ),
                (
                    "published_at",
                    models.DateTimeField(
                        blank=True,
                        editable=False,
                        help_text="When this notification was first broadcast over WebSocket.",
                        null=True,
                    ),
                ),
                ("expiry_date", models.DateTimeField()),
                (
                    "action_path",
                    models.CharField(blank=True, default="", max_length=500),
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
                    "target_user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="targeted_notifications",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Notification",
                "verbose_name_plural": "Notifications",
                "ordering": ["-created"],
            },
        ),
        migrations.CreateModel(
            name="AlertNotification",
            fields=[],
            options={
                "verbose_name": "One-time Alert",
                "verbose_name_plural": "One-time Alerts",
                "proxy": True,
                "indexes": [],
                "constraints": [],
            },
            bases=("websocket.notification",),
        ),
        migrations.CreateModel(
            name="BannerNotification",
            fields=[],
            options={
                "verbose_name": "Expiring Banner",
                "verbose_name_plural": "Expiring Banners",
                "proxy": True,
                "indexes": [],
                "constraints": [],
            },
            bases=("websocket.notification",),
        ),
        migrations.CreateModel(
            name="NotificationRead",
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
                ("read_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "notification",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="reads",
                        to="websocket.notification",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="notification_reads",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="notification",
            index=models.Index(fields=["expiry_date"], name="websocket_n_expiry__bac246_idx"),
        ),
        migrations.AddIndex(
            model_name="notification",
            index=models.Index(fields=["target_user", "created"], name="websocket_n_target__dbcd3b_idx"),
        ),
        migrations.AddIndex(
            model_name="notification",
            index=models.Index(
                fields=["display_mode", "expiry_date"],
                name="websocket_n_display_4d1c01_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="notification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("action_path", ""),
                    models.Q(
                        ("action_path__startswith", "/"),
                        models.Q(("action_path__startswith", "//"), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="notification_action_path_internal",
            ),
        ),
        migrations.AddConstraint(
            model_name="notification",
            constraint=models.CheckConstraint(
                condition=models.Q(("display_mode__in", ("alert", "banner"))),
                name="notification_display_mode_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="notificationread",
            constraint=models.UniqueConstraint(fields=("user", "notification"), name="notification_read_unique"),
        ),
        migrations.CreateModel(
            name="TeamsMessage",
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
                ("event_type", models.CharField(max_length=64)),
                (
                    "audience",
                    models.CharField(choices=[("user", "user"), ("channel", "channel")], max_length=8),
                ),
                ("channel", models.CharField(blank=True, default="", max_length=32)),
                ("body", models.JSONField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "available_at",
                    models.DateTimeField(default=django.utils.timezone.now),
                ),
                ("expires_at", models.DateTimeField()),
                ("state", models.CharField(default="pending", max_length=12)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("lease_token", models.UUIDField(blank=True, null=True)),
                ("lease_until", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("outcome", models.CharField(blank=True, default="", max_length=32)),
                (
                    "recipient",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="teams_messages",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Teams message",
                "verbose_name_plural": "Teams messages",
                "indexes": [
                    models.Index(fields=["state", "available_at"], name="teams_message_ready_idx"),
                    models.Index(fields=["finished_at"], name="teams_message_finished_idx"),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("audience", "user"),
                                ("channel", ""),
                                ("recipient__isnull", False),
                            ),
                            models.Q(
                                ("audience", "channel"),
                                ("channel__in", ["lab_operations", "lab_management"]),
                                ("recipient__isnull", True),
                            ),
                            _connector="OR",
                        ),
                        name="teams_message_one_destination",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "state__in",
                                [
                                    "pending",
                                    "leased",
                                    "sent",
                                    "failed",
                                    "skipped",
                                    "expired",
                                ],
                            )
                        ),
                        name="teams_message_state",
                    ),
                ],
            },
        ),
    ]
