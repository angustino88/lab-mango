"""Professional service desk: working hours, early SLA warnings, templates, approvals, repair workflow, workspace.

Expand only: new tables, nullable columns and columns with defaults. ``lock_timeout`` bounds the wait for the ticket
table lock. Rollback: reversing drops the new tables and columns together with the data in them.
"""

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models

import core.service_desk.models.settings


class Migration(migrations.Migration):
    dependencies = [
        ("service_desk", "0002_canned_response_title_unique_for_all_teams"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunSQL("SET LOCAL lock_timeout = '5s'", reverse_sql=migrations.RunSQL.noop),
        migrations.AddField(
            model_name="servicedesksettings",
            name="business_hours",
            field=models.JSONField(
                default=core.service_desk.models.settings.default_business_hours,
                help_text='Working windows: [{"weekday": 0-6 (0 = Monday), "open_time": "08:00", "close_time": "17:00"}].',
            ),
        ),
        migrations.AddField(
            model_name="servicedesksettings",
            name="business_hours_enabled",
            field=models.BooleanField(
                default=False,
                help_text="Count SLA time only during the working hours below. Off: clocks run 24/7.",
            ),
        ),
        migrations.AddField(
            model_name="servicedesksettings",
            name="business_timezone",
            field=models.CharField(
                default="Asia/Ho_Chi_Minh",
                help_text="IANA time zone of the working hours, e.g. Asia/Ho_Chi_Minh.",
                max_length=64,
            ),
        ),
        migrations.AddField(
            model_name="servicedesksettings",
            name="holidays",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text='Days without SLA time: [{"holiday_date": "2027-01-01", "name": "New Year"}].',
            ),
        ),
        migrations.AddField(
            model_name="servicedesksettings",
            name="repair_verification_required",
            field=models.BooleanField(
                default=False,
                help_text="Refuse to resolve a ticket while a resource it took out of service is not verified (off: warn).",
            ),
        ),
        migrations.AddField(
            model_name="servicedesksettings",
            name="sla_escalation_percent",
            field=models.PositiveSmallIntegerField(
                default=90,
                help_text="The team lead is alerted once this percentage of an SLA window has elapsed.",
            ),
        ),
        # A desk may already warn later than the default: the escalation never comes before the first warning.
        migrations.RunSQL(
            "UPDATE service_desk_servicedesksettings SET sla_escalation_percent = sla_at_risk_percent "
            "WHERE sla_at_risk_percent > sla_escalation_percent",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.AddField(
            model_name="ticket",
            name="is_sla_in_working_hours",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="The clocks count the desk's working hours; otherwise 24/7. Fixed when the clocks start.",
            ),
        ),
        migrations.AddField(
            model_name="ticket",
            name="is_priority_set_by_hand",
            field=models.BooleanField(
                blank=True,
                help_text="Impact and urgency no longer change the priority. Empty: not recorded (older tickets).",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="ticket",
            name="form_answers",
            field=models.JSONField(
                blank=True,
                db_default=models.Value([], models.JSONField()),
                default=list,
                help_text="Snapshot of the template questions and answers: [{key, label, value}].",
            ),
        ),
        migrations.AlterField(
            model_name="ticketactivity",
            name="event_type",
            field=models.CharField(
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
                    "category",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="service_desk.ticketcategory",
                    ),
                ),
                (
                    "priority",
                    models.ForeignKey(
                        blank=True,
                        help_text="Used when neither a priority nor impact and urgency are given.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="service_desk.ticketpriority",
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
        migrations.AddField(
            model_name="ticket",
            name="request_template",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="tickets",
                to="service_desk.requesttemplate",
            ),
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
        migrations.AddConstraint(
            model_name="ticketpresence",
            constraint=models.UniqueConstraint(fields=("ticket", "user"), name="ticket_presence_once_per_user"),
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
    ]
