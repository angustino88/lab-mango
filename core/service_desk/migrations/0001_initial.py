"""Initial Service Desk schema (ADR 010, regenerated 2026-12-22 as one file per app; no deployed database).

Hand-written: pg_trgm for the label search index (first).
Hand-written (last): the ticket number sequence and the insert-only TicketActivity trigger.
"""

import django.contrib.postgres.indexes
import django.core.validators
import django.db.models.deletion
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import core.service_desk.models.settings


def create_ticket_number_sequence(apps, schema_editor):
    """PostgreSQL-only: native sequence backing ``Ticket.number`` (SQLite uses a MAX()+1 fallback)."""
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("CREATE SEQUENCE IF NOT EXISTS ticket_number_seq START WITH 1;")


def drop_ticket_number_sequence(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP SEQUENCE IF EXISTS ticket_number_seq;")


def create_activity_immutability_trigger(apps, schema_editor):
    """TicketActivity rows are insert-only."""
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE OR REPLACE FUNCTION prevent_ticket_activity_modification()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'TicketActivity records are immutable and cannot be updated or deleted.';
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_update ON service_desk_ticketactivity;
            CREATE TRIGGER trg_prevent_ticket_activity_update
            BEFORE UPDATE ON service_desk_ticketactivity
            FOR EACH ROW EXECUTE FUNCTION prevent_ticket_activity_modification();

            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_delete ON service_desk_ticketactivity;
            CREATE TRIGGER trg_prevent_ticket_activity_delete
            BEFORE DELETE ON service_desk_ticketactivity
            FOR EACH ROW EXECUTE FUNCTION prevent_ticket_activity_modification();
        """)


def drop_activity_immutability_trigger(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_update ON service_desk_ticketactivity;
            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_delete ON service_desk_ticketactivity;
            DROP FUNCTION IF EXISTS prevent_ticket_activity_modification();
        """)


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunSQL("CREATE EXTENSION IF NOT EXISTS pg_trgm;", reverse_sql=migrations.RunSQL.noop),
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
                    "sla_escalation_percent",
                    models.PositiveSmallIntegerField(
                        default=90,
                        help_text="The team lead is alerted once this percentage of an SLA window has elapsed.",
                    ),
                ),
                (
                    "business_hours_enabled",
                    models.BooleanField(
                        default=False,
                        help_text="Count SLA time only during the working hours below. Off: clocks run 24/7.",
                    ),
                ),
                (
                    "business_timezone",
                    models.CharField(
                        default="Asia/Ho_Chi_Minh",
                        help_text="IANA time zone of the working hours, e.g. Asia/Ho_Chi_Minh.",
                        max_length=64,
                    ),
                ),
                (
                    "business_hours",
                    models.JSONField(
                        default=core.service_desk.models.settings.default_business_hours,
                        help_text='Working windows: [{"weekday": 0-6 (0 = Monday), "open_time": "08:00", "close_time": "17:00"}].',
                    ),
                ),
                (
                    "holidays",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text='Days without SLA time: [{"holiday_date": "2027-01-01", "name": "New Year"}].',
                    ),
                ),
                (
                    "repair_verification_required",
                    models.BooleanField(
                        default=False,
                        help_text="Refuse to resolve a ticket while a resource it took out of service is not verified (off: warn).",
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
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Service Desk Settings",
                "verbose_name_plural": "Service Desk Settings",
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
                (
                    "assignment_strategy",
                    models.CharField(
                        choices=[
                            ("manual", "Manual"),
                            ("round_robin", "Round Robin"),
                            ("load_balanced", "Load Balanced"),
                        ],
                        default="manual",
                        help_text="How new unassigned tickets routed to this team get an assignee among its members.",
                        max_length=20,
                    ),
                ),
                (
                    "max_open_tickets_per_member",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Automatic assignment skips members who already hold this many open tickets (empty: no cap).",
                        null=True,
                    ),
                ),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "last_auto_assignee",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        help_text="Round-robin cursor: the member who received the team's last automatic assignment.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "lead",
                    models.ForeignKey(
                        blank=True,
                        help_text="Receives SLA breach escalations for tickets owned by this team.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="led_service_desk_teams",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "members",
                    models.ManyToManyField(
                        blank=True,
                        help_text="Agents who work this team's queue and are notified about new tickets.",
                        related_name="service_desk_teams",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Service Desk Team",
                "verbose_name_plural": "Service Desk Teams",
                "ordering": ["name", "id"],
            },
        ),
        migrations.CreateModel(
            name="RequestTemplate",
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
                    models.SlugField(help_text="Stable machine-readable identifier.", unique=True),
                ),
                (
                    "description",
                    models.TextField(
                        blank=True,
                        default="",
                        help_text="Shown to requesters when they pick a request.",
                    ),
                ),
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
                        default="service_request",
                        max_length=20,
                    ),
                ),
                (
                    "fields",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text='Questions: [{"key", "label", "type", "is_required", "help_text", "options": [..]}].',
                    ),
                ),
                (
                    "checklist",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text='Steps copied to every ticket: ["text", ...].',
                    ),
                ),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "approvers",
                    models.ManyToManyField(
                        blank=True,
                        help_text="Any one of them must approve before work starts. Empty: no approval.",
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="service_desk.servicedeskteam",
                    ),
                ),
            ],
            options={
                "verbose_name": "Request Template",
                "verbose_name_plural": "Request Templates",
                "ordering": ["sort_order", "name", "id"],
            },
        ),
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
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        blank=True,
                        help_text="Restrict to one team's agents; empty means available to every agent.",
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="canned_responses",
                        to="service_desk.servicedeskteam",
                    ),
                ),
            ],
            options={
                "verbose_name": "Canned Response",
                "verbose_name_plural": "Canned Responses",
                "ordering": ["title", "id"],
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
                    "form_answers",
                    models.JSONField(
                        blank=True,
                        db_default=models.Value([], models.JSONField()),
                        default=list,
                        help_text="Snapshot of the template questions and answers: [{key, label, value}].",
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
                            ("wont_fix", "Won't Fix"),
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
                (
                    "is_sla_in_working_hours",
                    models.BooleanField(
                        db_default=False,
                        default=False,
                        help_text="The clocks count the desk's working hours; otherwise 24/7. Fixed when the clocks start.",
                    ),
                ),
                (
                    "is_priority_set_by_hand",
                    models.BooleanField(
                        blank=True,
                        help_text="Impact and urgency no longer change the priority. Empty: not recorded (older tickets).",
                        null=True,
                    ),
                ),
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
                (
                    "assignee",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="assigned_tickets",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_tickets",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "parent",
                    models.ForeignKey(
                        blank=True,
                        help_text="Parent ticket (one level of sub-tickets only).",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="children",
                        to="service_desk.ticket",
                    ),
                ),
                (
                    "request_template",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="tickets",
                        to="service_desk.requesttemplate",
                    ),
                ),
                (
                    "requester",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="requested_tickets",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "resolved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="resolved_tickets",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="tickets",
                        to="service_desk.servicedeskteam",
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
                            ("sla_warning", "Sla Warning"),
                            ("approval_requested", "Approval Requested"),
                            ("approval_granted", "Approval Granted"),
                            ("approval_rejected", "Approval Rejected"),
                            ("checklist_updated", "Checklist Updated"),
                            ("outage_started", "Outage Started"),
                            ("outage_repaired", "Outage Repaired"),
                            ("outage_verified", "Outage Verified"),
                            ("outage_cancelled", "Outage Cancelled"),
                            ("outage_released", "Outage Released"),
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
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="activities",
                        to="service_desk.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Activity",
                "verbose_name_plural": "Ticket Activities",
                "ordering": ["occurred_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketApproval",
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
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=10,
                    ),
                ),
                ("requested_at", models.DateTimeField(auto_now_add=True)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("comment", models.TextField(blank=True, default="")),
                (
                    "approvers",
                    models.ManyToManyField(
                        related_name="service_desk_approvals",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="approval",
                        to="service_desk.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Approval",
                "verbose_name_plural": "Ticket Approvals",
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
                (
                    "default_assignee",
                    models.ForeignKey(
                        blank=True,
                        help_text="Delegate who receives new unassigned tickets in this category, ahead of the team's automatic assignment. Skipped while they are inactive or no longer a service desk agent.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "default_team",
                    models.ForeignKey(
                        blank=True,
                        help_text="Tickets created in this category are routed to this team unless one is specified.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="default_categories",
                        to="service_desk.servicedeskteam",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Category",
                "verbose_name_plural": "Ticket Categories",
                "ordering": ["sort_order", "name", "id"],
            },
        ),
        migrations.AddField(
            model_name="ticket",
            name="category",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="service_desk.ticketcategory",
            ),
        ),
        migrations.AddField(
            model_name="requesttemplate",
            name="category",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="service_desk.ticketcategory",
            ),
        ),
        migrations.CreateModel(
            name="TicketChecklistItem",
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
                ("position", models.PositiveSmallIntegerField()),
                ("text", models.CharField(max_length=255)),
                ("done_at", models.DateTimeField(blank=True, null=True)),
                (
                    "done_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="checklist_items",
                        to="service_desk.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Checklist Item",
                "verbose_name_plural": "Ticket Checklist Items",
                "ordering": ["position", "id"],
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
                (
                    "author",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="service_desk_comments",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="comments",
                        to="service_desk.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Comment",
                "verbose_name_plural": "Ticket Comments",
                "ordering": ["created_at", "id"],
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
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="attachments",
                        to="service_desk.ticket",
                    ),
                ),
                (
                    "uploaded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="service_desk_attachments",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "comment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="attachments",
                        to="service_desk.ticketcomment",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Attachment",
                "verbose_name_plural": "Ticket Attachments",
                "ordering": ["created_at", "id"],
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
                "indexes": [
                    django.contrib.postgres.indexes.GinIndex(
                        fields=["name"],
                        name="ticket_label_name_trgm_idx",
                        opclasses=["gin_trgm_ops"],
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        django.db.models.functions.text.Lower("name"),
                        name="unique_ticket_label_name_ci",
                    )
                ],
            },
        ),
        migrations.AddField(
            model_name="ticket",
            name="labels",
            field=models.ManyToManyField(blank=True, related_name="tickets", to="service_desk.ticketlabel"),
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
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "source",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="outgoing_links",
                        to="service_desk.ticket",
                    ),
                ),
                (
                    "target",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="incoming_links",
                        to="service_desk.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Link",
                "verbose_name_plural": "Ticket Links",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketPresence",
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
                ("is_replying", models.BooleanField(default=False)),
                ("seen_at", models.DateTimeField(db_index=True)),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="presences",
                        to="service_desk.ticket",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Presence",
                "verbose_name_plural": "Ticket Presences",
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
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("is_active", True)),
                        fields=("name",),
                        name="unique_active_ticket_priority_name",
                    )
                ],
            },
        ),
        migrations.AddField(
            model_name="ticket",
            name="priority",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="service_desk.ticketpriority",
            ),
        ),
        migrations.AddField(
            model_name="requesttemplate",
            name="priority",
            field=models.ForeignKey(
                blank=True,
                help_text="Used when neither a priority nor impact and urgency are given.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="service_desk.ticketpriority",
            ),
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
                (
                    "linked_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="resource_links",
                        to="service_desk.ticket",
                    ),
                ),
                (
                    "unlinked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Resource Link",
                "verbose_name_plural": "Ticket Resource Links",
                "ordering": ["-linked_at", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketResourceOutage",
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
                        max_length=20,
                    ),
                ),
                ("resource_id", models.CharField(max_length=64)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("out_of_service", "Out Of Service"),
                            ("repaired", "Repaired"),
                            ("returned", "Returned"),
                            ("cancelled", "Cancelled"),
                            ("released", "Released"),
                        ],
                        default="out_of_service",
                        max_length=16,
                    ),
                ),
                ("reason", models.TextField()),
                ("downtime_id", models.BigIntegerField()),
                ("started_at", models.DateTimeField()),
                ("repaired_at", models.DateTimeField(blank=True, null=True)),
                ("repair_notes", models.TextField(blank=True, default="")),
                (
                    "verified_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Last verification, passed or failed.",
                        null=True,
                    ),
                ),
                ("verification_notes", models.TextField(blank=True, default="")),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                (
                    "repaired_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "started_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="outages",
                        to="service_desk.ticket",
                    ),
                ),
                (
                    "verified_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Resource Outage",
                "verbose_name_plural": "Ticket Resource Outages",
                "ordering": ["-started_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="TicketSavedView",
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
                ("name", models.CharField(max_length=60)),
                (
                    "query",
                    models.CharField(
                        help_text="Queue page query string, without the leading '?'.",
                        max_length=1000,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="service_desk_saved_views",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Saved View",
                "verbose_name_plural": "Ticket Saved Views",
                "ordering": ["name", "id"],
            },
        ),
        migrations.CreateModel(
            name="TicketSlaAlert",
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
                    "clock",
                    models.CharField(
                        choices=[
                            ("response", "Response"),
                            ("resolution", "Resolution"),
                        ],
                        max_length=12,
                    ),
                ),
                (
                    "stage",
                    models.CharField(
                        choices=[("warning", "Warning"), ("escalation", "Escalation")],
                        max_length=12,
                    ),
                ),
                (
                    "cycle_started_at",
                    models.DateTimeField(help_text="Origin of the clock the alert is about."),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="sla_alerts",
                        to="service_desk.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket SLA Alert",
                "verbose_name_plural": "Ticket SLA Alerts",
            },
        ),
        migrations.AddField(
            model_name="ticket",
            name="status",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="service_desk.ticketstatus",
            ),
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
                (
                    "from_status",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="outgoing_transitions",
                        to="service_desk.ticketstatus",
                    ),
                ),
                (
                    "to_status",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incoming_transitions",
                        to="service_desk.ticketstatus",
                    ),
                ),
            ],
            options={
                "verbose_name": "Ticket Status Transition",
                "verbose_name_plural": "Ticket Status Transitions",
                "ordering": ["from_status__sort_order", "to_status__sort_order", "id"],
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
                (
                    "added_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="watchers",
                        to="service_desk.ticket",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="watched_tickets",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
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
                (
                    "author",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="service_desk_work_logs",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="work_logs",
                        to="service_desk.ticket",
                    ),
                ),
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
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="service_desk.ticket",
                    ),
                ),
            ],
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
                    "recipient_email",
                    models.EmailField(
                        blank=True,
                        default="",
                        help_text="Mailing-list address (e.g. a lab management group) for e-mail rows that have no user recipient.",
                        max_length=254,
                    ),
                ),
                (
                    "channel",
                    models.CharField(
                        choices=[
                            ("email", "Email"),
                            ("in_app", "In_App"),
                            ("teams", "Teams"),
                        ],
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
                (
                    "recipient",
                    models.ForeignKey(
                        blank=True,
                        help_text="User to notify. Empty for a mailing-list row (``recipient_email``) or a Teams channel post.",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Notification Outbox Entry",
                "verbose_name_plural": "Notification Outbox Entries",
                "ordering": ["created_at", "id"],
                "indexes": [
                    models.Index(
                        fields=["status", "next_attempt_at"],
                        name="idx_outbox_status_attempt",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("event_id", "recipient", "channel"),
                        name="unique_outbox_event_recipient_channel",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("recipient__isnull", True)),
                        fields=("event_id", "recipient_email", "channel"),
                        name="unique_outbox_event_address_channel",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("recipient__isnull", False),
                                ("recipient_email", ""),
                                models.Q(("channel", "teams"), _negated=True),
                            ),
                            models.Q(
                                ("channel", "email"),
                                ("recipient__isnull", True),
                                models.Q(("recipient_email", ""), _negated=True),
                            ),
                            models.Q(
                                ("channel", "teams"),
                                ("recipient__isnull", True),
                                ("recipient_email", ""),
                            ),
                            _connector="OR",
                        ),
                        name="outbox_user_or_address_recipient",
                    ),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="servicedeskteam",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("code",),
                name="unique_active_sd_team_code",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicedeskteam",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("name",),
                name="unique_active_sd_team_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicedeskteam",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "assignment_strategy__in",
                        ["manual", "round_robin", "load_balanced"],
                    )
                ),
                name="sd_team_assignment_strategy_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicedeskteam",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("max_open_tickets_per_member__isnull", True),
                    ("max_open_tickets_per_member__gte", 1),
                    _connector="OR",
                ),
                name="sd_team_max_open_tickets_positive",
            ),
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
        migrations.AddIndex(
            model_name="ticketactivity",
            index=models.Index(fields=["ticket", "occurred_at"], name="idx_activity_ticket_occurred"),
        ),
        migrations.AddConstraint(
            model_name="ticketapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("decided_at__isnull", True), ("status", "pending")),
                    models.Q(
                        ("decided_at__isnull", False),
                        ("status__in", ["approved", "rejected"]),
                    ),
                    _connector="OR",
                ),
                name="ticket_approval_decision_consistent",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketcategory",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("name",),
                name="unique_active_ticket_category_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketchecklistitem",
            constraint=models.UniqueConstraint(fields=("ticket", "position"), name="ticket_checklist_position"),
        ),
        migrations.AddConstraint(
            model_name="ticketchecklistitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("done_by__isnull", True),
                    ("done_at__isnull", False),
                    _connector="OR",
                ),
                name="ticket_checklist_done_by_needs_time",
            ),
        ),
        migrations.AddIndex(
            model_name="ticketcomment",
            index=models.Index(fields=["ticket", "created_at"], name="idx_comment_ticket_created"),
        ),
        migrations.AddIndex(
            model_name="ticketattachment",
            index=models.Index(fields=["ticket", "created_at"], name="idx_att_ticket_created"),
        ),
        migrations.AddIndex(
            model_name="ticketlink",
            index=models.Index(fields=["target", "link_type"], name="idx_ticket_link_target"),
        ),
        migrations.AddConstraint(
            model_name="ticketlink",
            constraint=models.UniqueConstraint(fields=("source", "target", "link_type"), name="unique_ticket_link"),
        ),
        migrations.AddConstraint(
            model_name="ticketlink",
            constraint=models.CheckConstraint(
                condition=models.Q(("source", models.F("target")), _negated=True),
                name="ticket_link_no_self_reference",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketpresence",
            constraint=models.UniqueConstraint(fields=("ticket", "user"), name="ticket_presence_once_per_user"),
        ),
        migrations.AddConstraint(
            model_name="requesttemplate",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "ticket_type__in",
                        [
                            "incident",
                            "service_request",
                            "problem",
                            "change",
                            "question",
                            "bug",
                            "feature_request",
                            "feedback",
                        ],
                    )
                ),
                name="request_template_type_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="ticketresourcelink",
            index=models.Index(
                fields=["resource_type", "resource_id", "ticket"],
                name="idx_res_link_lookup",
            ),
        ),
        migrations.AddIndex(
            model_name="ticketresourcelink",
            index=models.Index(fields=["ticket", "is_active"], name="idx_res_link_ticket_active"),
        ),
        migrations.AddConstraint(
            model_name="ticketresourcelink",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("ticket", "resource_type", "resource_id"),
                name="unique_active_ticket_resource_link",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketresourceoutage",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status__in", ("out_of_service", "repaired"))),
                fields=("resource_type", "resource_id"),
                name="one_open_outage_per_resource",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketresourceoutage",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("ended_at__isnull", True),
                        ("status__in", ("out_of_service", "repaired")),
                    ),
                    models.Q(
                        ("ended_at__isnull", False),
                        ("status__in", ["returned", "cancelled", "released"]),
                    ),
                    _connector="OR",
                ),
                name="ticket_outage_end_consistent",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketresourceoutage",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "returned"), _negated=True),
                    models.Q(("repaired_at__isnull", False), ("verified_at__isnull", False)),
                    _connector="OR",
                ),
                name="ticket_outage_return_needs_verification",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketsavedview",
            constraint=models.UniqueConstraint(
                models.F("user"),
                django.db.models.functions.text.Lower("name"),
                name="saved_view_name_per_user",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketslaalert",
            constraint=models.UniqueConstraint(
                fields=("ticket", "clock", "stage", "cycle_started_at"),
                name="sla_alert_once_per_cycle",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketslaalert",
            constraint=models.CheckConstraint(
                condition=models.Q(("clock__in", ["response", "resolution"])),
                name="sla_alert_clock_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketslaalert",
            constraint=models.CheckConstraint(
                condition=models.Q(("stage__in", ["warning", "escalation"])),
                name="sla_alert_stage_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(fields=["status", "priority", "created_at"], name="idx_ticket_queue"),
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(fields=["assignee", "status"], name="idx_ticket_assignee_status"),
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(fields=["requester", "created_at"], name="idx_ticket_req_created"),
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(fields=["category"], name="idx_ticket_category"),
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(fields=["team", "status"], name="idx_ticket_team_status"),
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(fields=["resolution_due_at"], name="idx_ticket_resolution_due"),
        ),
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(fields=["response_due_at"], name="idx_ticket_response_due"),
        ),
        migrations.AddConstraint(
            model_name="ticket",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("csat_score__isnull", True),
                    models.Q(("csat_score__gte", 1), ("csat_score__lte", 5)),
                    _connector="OR",
                ),
                name="ticket_csat_score_1_to_5",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticket",
            constraint=models.CheckConstraint(
                condition=models.Q(("parent", models.F("pk")), _negated=True),
                name="ticket_parent_not_self",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticket",
            constraint=models.CheckConstraint(
                condition=models.Q(("page_path", ""), ("page_path__startswith", "/"), _connector="OR"),
                name="ticket_page_path_relative",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketstatustransition",
            constraint=models.UniqueConstraint(
                fields=("from_status", "to_status"),
                name="unique_ticket_status_transition",
            ),
        ),
        migrations.AddIndex(
            model_name="ticketwatcher",
            index=models.Index(fields=["user", "ticket"], name="idx_watcher_user_ticket"),
        ),
        migrations.AddConstraint(
            model_name="ticketwatcher",
            constraint=models.UniqueConstraint(fields=("ticket", "user"), name="unique_ticket_watcher"),
        ),
        migrations.AddIndex(
            model_name="ticketworklog",
            index=models.Index(
                fields=["ticket", "-started_at", "-id"],
                name="idx_work_log_ticket_started",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketworklog",
            constraint=models.CheckConstraint(
                condition=models.Q(("time_spent_minutes__gte", 1), ("time_spent_minutes__lte", 14400)),
                name="work_log_minutes_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="ticketworklogcreatereceipt",
            constraint=models.UniqueConstraint(fields=("actor", "key"), name="work_log_create_replay_scope"),
        ),
        migrations.RunPython(create_ticket_number_sequence, drop_ticket_number_sequence),
        migrations.RunPython(create_activity_immutability_trigger, drop_activity_immutability_trigger),
    ]
