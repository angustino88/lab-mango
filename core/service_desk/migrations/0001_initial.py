"""Initial Service Desk schema, part 1 (ADR 010, regenerated 2026-12-02; no deployed database).

Hand-written: pg_trgm for the label search index (first).
"""

import django.core.validators
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.RunSQL("CREATE EXTENSION IF NOT EXISTS pg_trgm;", reverse_sql=migrations.RunSQL.noop),
        migrations.CreateModel(
            name="CannedResponse",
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
                ("title", models.CharField(max_length=120)),
                ("body", models.TextField()),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Canned Response",
                "verbose_name_plural": "Canned Responses",
                "ordering": ["title", "id"],
            },
        ),
        migrations.CreateModel(
            name="NotificationOutbox",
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
                ("event_id", models.CharField(db_index=True, max_length=64)),
                (
                    "channel",
                    models.CharField(
                        choices=[("email", "Email"), ("in_app", "In_App")],
                        max_length=20,
                    ),
                ),
                ("payload", models.JSONField(default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("sent", "Sent"),
                            ("failed", "Failed"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=20,
                    ),
                ),
                ("attempts", models.PositiveIntegerField(default=0)),
                (
                    "next_attempt_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("error_message", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Notification Outbox Entry",
                "verbose_name_plural": "Notification Outbox Entries",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketCategory",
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
                ("name", models.CharField(max_length=100)),
                (
                    "code",
                    models.SlugField(
                        blank=True,
                        default="",
                        help_text="Stable machine-readable identifier (exposed as 'sku' by the options API).",
                    ),
                ),
                ("description", models.TextField(blank=True, default="")),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Ticket Category",
                "verbose_name_plural": "Ticket Categories",
                "ordering": ["sort_order", "name", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketLabel",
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
                ("name", models.CharField(max_length=50)),
                (
                    "color_hex",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Optional '#RRGGBB' badge colour.",
                        max_length=7,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Ticket Label",
                "verbose_name_plural": "Ticket Labels",
                "ordering": ["name", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketPriority",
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
                ("name", models.CharField(max_length=50)),
                (
                    "code",
                    models.SlugField(
                        blank=True,
                        default="",
                        help_text="Stable machine-readable identifier.",
                    ),
                ),
                (
                    "color_hex",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Optional '#RRGGBB' badge colour.",
                        max_length=7,
                    ),
                ),
                (
                    "rank",
                    models.PositiveIntegerField(help_text="Lower rank indicates higher urgency (1=Critical)"),
                ),
                (
                    "response_target_minutes",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="SLA: minutes allowed until the first agent response (empty = no target).",
                        null=True,
                    ),
                ),
                (
                    "resolution_target_minutes",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="SLA: minutes allowed until the ticket is resolved (empty = no target).",
                        null=True,
                    ),
                ),
                ("is_default", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Ticket Priority",
                "verbose_name_plural": "Ticket Priorities",
                "ordering": ["rank", "name", "id"],
            },
        ),
        migrations.CreateModel(
            name="ServiceDeskSettings",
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
                    "reopen_window_days",
                    models.PositiveIntegerField(
                        default=14,
                        help_text="Days after resolution during which a requester may reopen a ticket.",
                    ),
                ),
                (
                    "auto_close_days",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Days after resolution before auto-closing a ticket (0 to disable).",
                    ),
                ),
                (
                    "max_attachment_size_bytes",
                    models.PositiveBigIntegerField(
                        default=26214400,
                        help_text="Maximum allowed attachment size in bytes (default 25 MB).",
                    ),
                ),
                (
                    "allowed_attachment_extensions",
                    models.JSONField(
                        default=list,
                        help_text="List of permitted file extensions with dots, e.g. ['.png', '.pdf'].",
                    ),
                ),
                (
                    "max_attachments_per_ticket",
                    models.PositiveIntegerField(
                        default=10,
                        help_text="Maximum number of attachments allowed on a single ticket.",
                    ),
                ),
                (
                    "comment_edit_window_minutes",
                    models.PositiveIntegerField(
                        default=15,
                        help_text="Minutes after creation during which an author may edit/delete their comment.",
                    ),
                ),
                (
                    "requesters_can_set_priority",
                    models.BooleanField(
                        default=True,
                        help_text="If disabled, requesters describe impact/urgency and the priority is derived (agents still set it).",
                    ),
                ),
                (
                    "sla_enabled",
                    models.BooleanField(
                        default=True,
                        help_text="Compute SLA deadlines and flag breaches from the priority targets.",
                    ),
                ),
                (
                    "sla_at_risk_percent",
                    models.PositiveSmallIntegerField(
                        default=80,
                        help_text="A ticket is 'at risk' once this percentage of its SLA window has elapsed.",
                    ),
                ),
                (
                    "csat_enabled",
                    models.BooleanField(
                        default=True,
                        help_text="Allow requesters to rate resolved tickets (1-5).",
                    ),
                ),
                (
                    "csat_window_days",
                    models.PositiveIntegerField(
                        default=14,
                        help_text="Days after resolution during which the requester can submit a satisfaction rating.",
                    ),
                ),
                (
                    "default_ticket_type",
                    models.CharField(
                        choices=[
                            ("incident", "Incident"),
                            ("service_request", "Service Request"),
                            ("problem", "Problem"),
                            ("change", "Change"),
                            ("question", "Question"),
                            ("bug", "Bug"),
                            ("feature_request", "Feature Request"),
                            ("feedback", "Feedback"),
                        ],
                        default="incident",
                        help_text="Type applied when a ticket is created without one.",
                        max_length=20,
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Service Desk Settings",
                "verbose_name_plural": "Service Desk Settings",
            },
        ),
        migrations.CreateModel(
            name="TicketStatus",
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
                ("name", models.CharField(max_length=50, unique=True)),
                (
                    "system_state",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("active", "Active"),
                            ("waiting", "Waiting"),
                            ("done", "Done"),
                        ],
                        db_index=True,
                        default="open",
                        max_length=20,
                    ),
                ),
                (
                    "color_hex",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Optional '#RRGGBB' badge colour.",
                        max_length=7,
                    ),
                ),
                ("is_initial", models.BooleanField(default=False)),
                (
                    "is_final",
                    models.BooleanField(
                        default=False,
                        help_text="Terminal status (e.g. Closed). Entering it stamps closed_at; auto-close moves tickets here.",
                    ),
                ),
                (
                    "pauses_sla",
                    models.BooleanField(
                        default=False,
                        help_text="While a ticket is in this status (e.g. Waiting for Customer) SLA clocks are paused.",
                    ),
                ),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Ticket Status",
                "verbose_name_plural": "Ticket Statuses",
                "ordering": ["sort_order", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketStatusTransition",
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
                    "allowed_roles",
                    models.JSONField(
                        default=list,
                        help_text="List of roles allowed to trigger this transition, e.g. ['agent', 'admin'].",
                    ),
                ),
                (
                    "requires_reason",
                    models.BooleanField(
                        default=False,
                        help_text="Whether this transition requires a reason from the actor.",
                    ),
                ),
                (
                    "requires_resolution",
                    models.BooleanField(
                        default=False,
                        help_text="Whether this transition requires a resolution summary.",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Ticket Status Transition",
                "verbose_name_plural": "Ticket Status Transitions",
                "ordering": ["from_status__sort_order", "to_status__sort_order", "id"],
            },
        ),
        migrations.CreateModel(
            name="ServiceDeskTeam",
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
                ("name", models.CharField(max_length=100)),
                (
                    "code",
                    models.SlugField(help_text="Stable machine-readable identifier used by the options API."),
                ),
                ("description", models.TextField(blank=True, default="")),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Service Desk Team",
                "verbose_name_plural": "Service Desk Teams",
                "ordering": ["name", "id"],
            },
        ),
        migrations.CreateModel(
            name="Ticket",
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
                ("key", models.CharField(editable=False, max_length=32, unique=True)),
                ("number", models.BigIntegerField(editable=False, unique=True)),
                ("subject", models.CharField(max_length=200)),
                ("description", models.TextField()),
                (
                    "ticket_type",
                    models.CharField(
                        choices=[
                            ("incident", "Incident"),
                            ("service_request", "Service Request"),
                            ("problem", "Problem"),
                            ("change", "Change"),
                            ("question", "Question"),
                            ("bug", "Bug"),
                            ("feature_request", "Feature Request"),
                            ("feedback", "Feedback"),
                        ],
                        db_index=True,
                        default="incident",
                        max_length=20,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("web", "Web"),
                            ("email", "Email"),
                            ("phone", "Phone"),
                            ("walk_in", "Walk In"),
                            ("api", "Api"),
                            ("system", "System"),
                        ],
                        default="web",
                        max_length=20,
                    ),
                ),
                (
                    "impact",
                    models.CharField(
                        blank=True,
                        choices=[("1", "High"), ("2", "Medium"), ("3", "Low")],
                        default="",
                        max_length=1,
                    ),
                ),
                (
                    "urgency",
                    models.CharField(
                        blank=True,
                        choices=[("1", "High"), ("2", "Medium"), ("3", "Low")],
                        default="",
                        max_length=1,
                    ),
                ),
                (
                    "external_reference",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Reference in an external system (vendor RMA / case number, legacy Jira key...).",
                        max_length=128,
                    ),
                ),
                (
                    "page_path",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Optional web app route path where the ticket or feedback was submitted.",
                        max_length=255,
                    ),
                ),
                (
                    "client_context",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Optional sanitized client diagnostics (browser, os, viewport, theme, app_version, language).",
                    ),
                ),
                (
                    "due_date",
                    models.DateField(
                        blank=True,
                        help_text="Requester/agent-set target date, independent of the SLA.",
                        null=True,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True, db_index=True)),
                (
                    "last_activity_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                ("first_response_at", models.DateTimeField(blank=True, null=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("response_due_at", models.DateTimeField(blank=True, null=True)),
                ("resolution_due_at", models.DateTimeField(blank=True, null=True)),
                (
                    "sla_paused_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Set while the ticket sits in a status that pauses SLA clocks.",
                        null=True,
                    ),
                ),
                (
                    "sla_paused_seconds",
                    models.PositiveBigIntegerField(
                        default=0,
                        help_text="Total seconds the SLA clocks have been paused (already added to the due dates).",
                    ),
                ),
                ("response_breached_at", models.DateTimeField(blank=True, null=True)),
                ("resolution_breached_at", models.DateTimeField(blank=True, null=True)),
                (
                    "response_clock_base_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Response clock origin minus the paused seconds already counted when it started; due = base + target + sla_paused_seconds. Empty means created_at.",
                        null=True,
                    ),
                ),
                (
                    "resolution_clock_base_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Resolution clock origin (creation, reopen or reclassification) minus the paused seconds already counted when it started; due = base + target + sla_paused_seconds. Empty means created_at.",
                        null=True,
                    ),
                ),
                ("reopen_count", models.PositiveIntegerField(default=0)),
                (
                    "resolution_code",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("fixed", "Fixed"),
                            ("workaround", "Workaround"),
                            ("cannot_reproduce", "Cannot Reproduce"),
                            ("duplicate", "Duplicate"),
                            ("wont_fix", "Wont Fix"),
                            ("user_error", "User Error"),
                            ("vendor", "Vendor"),
                            ("fulfilled", "Fulfilled"),
                            ("partially_fulfilled", "Partially Fulfilled"),
                            ("guidance_provided", "Guidance Provided"),
                            ("change_implemented", "Change Implemented"),
                            ("declined", "Declined"),
                            ("withdrawn", "Withdrawn"),
                        ],
                        default="",
                        max_length=20,
                    ),
                ),
                ("resolution_summary", models.TextField(blank=True, default="")),
                ("root_cause", models.TextField(blank=True, default="")),
                (
                    "csat_score",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(5),
                        ],
                    ),
                ),
                ("csat_comment", models.TextField(blank=True, default="")),
                ("csat_submitted_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                (
                    "idempotency_key",
                    models.CharField(
                        blank=True,
                        db_index=True,
                        max_length=128,
                        null=True,
                        unique=True,
                    ),
                ),
            ],
            options={
                "verbose_name": "Service Desk Ticket",
                "verbose_name_plural": "Service Desk Tickets",
                "ordering": ["priority__rank", "created_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketActivity",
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
                    "event_type",
                    models.CharField(
                        choices=[
                            ("created", "Created"),
                            ("updated", "Updated"),
                            ("assigned", "Assigned"),
                            ("unassigned", "Unassigned"),
                            ("status_changed", "Status Changed"),
                            ("priority_changed", "Priority Changed"),
                            ("category_changed", "Category Changed"),
                            ("comment_added", "Comment Added"),
                            ("comment_edited", "Comment Edited"),
                            ("comment_deleted", "Comment Deleted"),
                            ("attachment_added", "Attachment Added"),
                            ("attachment_removed", "Attachment Removed"),
                            ("resource_linked", "Resource Linked"),
                            ("resource_unlinked", "Resource Unlinked"),
                            ("resolved", "Resolved"),
                            ("reopened", "Reopened"),
                            ("watcher_added", "Watcher Added"),
                            ("watcher_removed", "Watcher Removed"),
                            ("ticket_linked", "Ticket Linked"),
                            ("ticket_unlinked", "Ticket Unlinked"),
                            ("sla_breached", "Sla Breached"),
                            ("sla_paused", "Sla Paused"),
                            ("sla_resumed", "Sla Resumed"),
                            ("csat_submitted", "Csat Submitted"),
                            ("work_logged", "Work Logged"),
                            ("work_log_updated", "Work Log Updated"),
                            ("work_log_deleted", "Work Log Deleted"),
                        ],
                        db_index=True,
                        max_length=64,
                    ),
                ),
                ("actor_name", models.CharField(max_length=255)),
                ("occurred_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("payload", models.JSONField(default=dict)),
                (
                    "correlation_id",
                    models.CharField(blank=True, default="", max_length=64),
                ),
            ],
            options={
                "verbose_name": "Ticket Activity",
                "verbose_name_plural": "Ticket Activities",
                "ordering": ["occurred_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketAttachment",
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
                ("storage_key", models.CharField(max_length=255, unique=True)),
                (
                    "file",
                    models.FileField(
                        blank=True,
                        max_length=500,
                        upload_to="service_desk/attachments/%Y/%m/%d/",
                    ),
                ),
                ("filename", models.CharField(max_length=255)),
                ("content_type", models.CharField(max_length=100)),
                ("size", models.PositiveBigIntegerField()),
                ("sha256", models.CharField(max_length=64)),
                (
                    "scan_status",
                    models.CharField(
                        choices=[
                            ("clean", "Clean"),
                            ("pending", "Pending"),
                            ("infected", "Infected"),
                        ],
                        default="clean",
                        max_length=20,
                    ),
                ),
                (
                    "is_restricted",
                    models.BooleanField(
                        default=False,
                        help_text="Restricted attachments are visible only to service desk agents and administrators.",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("deleted_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "verbose_name": "Ticket Attachment",
                "verbose_name_plural": "Ticket Attachments",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketComment",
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
                ("body", models.TextField()),
                (
                    "visibility",
                    models.CharField(
                        choices=[("public", "Public"), ("internal", "Internal")],
                        default="public",
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("edited_at", models.DateTimeField(blank=True, null=True)),
                (
                    "deleted_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
            ],
            options={
                "verbose_name": "Ticket Comment",
                "verbose_name_plural": "Ticket Comments",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketLink",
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
                    "link_type",
                    models.CharField(
                        choices=[
                            ("relates_to", "Relates To"),
                            ("duplicates", "Duplicates"),
                            ("blocks", "Blocks"),
                            ("caused_by", "Caused By"),
                        ],
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Ticket Link",
                "verbose_name_plural": "Ticket Links",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketResourceLink",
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
                    "resource_type",
                    models.CharField(
                        choices=[
                            ("room", "Room"),
                            ("station", "Station"),
                            ("bench", "Bench"),
                            ("equipment", "Equipment"),
                            ("license", "License"),
                        ],
                        db_index=True,
                        max_length=50,
                    ),
                ),
                ("resource_id", models.CharField(db_index=True, max_length=64)),
                (
                    "snapshot",
                    models.JSONField(
                        default=dict,
                        help_text="Immutable snapshot of resource name, code, parent context at link time.",
                    ),
                ),
                ("linked_at", models.DateTimeField(auto_now_add=True)),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("unlinked_at", models.DateTimeField(blank=True, null=True)),
                ("unlink_reason", models.TextField(blank=True, default="")),
            ],
            options={
                "verbose_name": "Ticket Resource Link",
                "verbose_name_plural": "Ticket Resource Links",
                "ordering": ["-linked_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketWatcher",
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
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "Ticket Watcher",
                "verbose_name_plural": "Ticket Watchers",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketWorkLog",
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
                    "time_spent_minutes",
                    models.PositiveIntegerField(
                        help_text="Effort spent in whole minutes (1 to 14,400).",
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(14400),
                        ],
                    ),
                ),
                (
                    "started_at",
                    models.DateTimeField(
                        db_index=True,
                        default=django.utils.timezone.now,
                        help_text="When the work was started or performed.",
                    ),
                ),
                (
                    "description",
                    models.TextField(
                        blank=True,
                        default="",
                        help_text="Optional summary of the work performed.",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("version", models.PositiveIntegerField(default=1)),
            ],
            options={
                "verbose_name": "Ticket Work Log",
                "verbose_name_plural": "Ticket Work Logs",
                "ordering": ["-started_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="TicketWorkLogCreateReceipt",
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
                ("key", models.UUIDField()),
                ("request_hash", models.CharField(max_length=64)),
                ("response_body", models.JSONField()),
                ("expires_at", models.DateTimeField(db_index=True)),
            ],
        ),
    ]
