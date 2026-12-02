"""Initial Support Desk schema, part 2 (ADR 010).

Hand-written (last): the ticket number sequence and the insert-only TicketActivity trigger.
"""

import django.contrib.postgres.indexes
import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


def create_ticket_number_sequence(apps, schema_editor):
    """PostgreSQL-only: native sequence backing ``SupportTicket.number`` (SQLite uses a MAX()+1 fallback)."""
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("CREATE SEQUENCE IF NOT EXISTS support_ticket_number_seq START WITH 1;")


def drop_ticket_number_sequence(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP SEQUENCE IF EXISTS support_ticket_number_seq;")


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

            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_update ON support_desk_ticketactivity;
            CREATE TRIGGER trg_prevent_ticket_activity_update
            BEFORE UPDATE ON support_desk_ticketactivity
            FOR EACH ROW EXECUTE FUNCTION prevent_ticket_activity_modification();

            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_delete ON support_desk_ticketactivity;
            CREATE TRIGGER trg_prevent_ticket_activity_delete
            BEFORE DELETE ON support_desk_ticketactivity
            FOR EACH ROW EXECUTE FUNCTION prevent_ticket_activity_modification();
        """)


def drop_activity_immutability_trigger(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_update ON support_desk_ticketactivity;
            DROP TRIGGER IF EXISTS trg_prevent_ticket_activity_delete ON support_desk_ticketactivity;
            DROP FUNCTION IF EXISTS prevent_ticket_activity_modification();
        """)


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("support_desk", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="cannedresponse",
            name="created_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="notificationoutbox",
            name="recipient",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddIndex(
            model_name="supportlabel",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"],
                name="support_label_name_trgm_idx",
                opclasses=["gin_trgm_ops"],
            ),
        ),
        migrations.AddConstraint(
            model_name="supportlabel",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                name="unique_support_label_name_ci",
            ),
        ),
        migrations.AddConstraint(
            model_name="supportpriority",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("name",),
                name="unique_active_support_priority_name",
            ),
        ),
        migrations.AddField(
            model_name="supportsettings",
            name="updated_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="supportstatustransition",
            name="from_status",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="outgoing_transitions",
                to="support_desk.supportstatus",
            ),
        ),
        migrations.AddField(
            model_name="supportstatustransition",
            name="to_status",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="incoming_transitions",
                to="support_desk.supportstatus",
            ),
        ),
        migrations.AddField(
            model_name="supportteam",
            name="lead",
            field=models.ForeignKey(
                blank=True,
                help_text="Receives SLA breach escalations for tickets owned by this team.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="led_support_teams",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="supportteam",
            name="members",
            field=models.ManyToManyField(
                blank=True,
                help_text="Agents who work this team's queue and are notified about new tickets.",
                related_name="support_teams",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="supportcategory",
            name="default_team",
            field=models.ForeignKey(
                blank=True,
                help_text="Tickets created in this category are routed to this team unless one is specified.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="default_categories",
                to="support_desk.supportteam",
            ),
        ),
        migrations.AddField(
            model_name="cannedresponse",
            name="team",
            field=models.ForeignKey(
                blank=True,
                help_text="Restrict to one team's agents; empty means available to every agent.",
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="canned_responses",
                to="support_desk.supportteam",
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="assignee",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="assigned_support_tickets",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="category",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="support_desk.supportcategory",
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="created_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="created_support_tickets",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="labels",
            field=models.ManyToManyField(blank=True, related_name="tickets", to="support_desk.supportlabel"),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                help_text="Parent ticket (one level of sub-tickets only).",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="children",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="priority",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="support_desk.supportpriority",
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="requester",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="requested_support_tickets",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="resolved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="resolved_support_tickets",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="status",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="support_desk.supportstatus",
            ),
        ),
        migrations.AddField(
            model_name="supportticket",
            name="team",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="tickets",
                to="support_desk.supportteam",
            ),
        ),
        migrations.AddField(
            model_name="ticketactivity",
            name="actor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketactivity",
            name="ticket",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="activities",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketattachment",
            name="ticket",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="attachments",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketattachment",
            name="uploaded_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="support_attachments",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketcomment",
            name="author",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="support_comments",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketcomment",
            name="ticket",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="comments",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketattachment",
            name="comment",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="attachments",
                to="support_desk.ticketcomment",
            ),
        ),
        migrations.AddField(
            model_name="ticketlink",
            name="created_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketlink",
            name="source",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="outgoing_links",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketlink",
            name="target",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="incoming_links",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketresourcelink",
            name="linked_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketresourcelink",
            name="ticket",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="resource_links",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketresourcelink",
            name="unlinked_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketwatcher",
            name="added_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketwatcher",
            name="ticket",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="watchers",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketwatcher",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="watched_support_tickets",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketworklog",
            name="author",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="support_work_logs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="ticketworklog",
            name="ticket",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="work_logs",
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddField(
            model_name="ticketworklogcreatereceipt",
            name="actor",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="ticketworklogcreatereceipt",
            name="ticket",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                to="support_desk.supportticket",
            ),
        ),
        migrations.AddIndex(
            model_name="notificationoutbox",
            index=models.Index(fields=["status", "next_attempt_at"], name="idx_outbox_status_attempt"),
        ),
        migrations.AddConstraint(
            model_name="notificationoutbox",
            constraint=models.UniqueConstraint(
                fields=("event_id", "recipient", "channel"),
                name="unique_outbox_event_recipient_channel",
            ),
        ),
        migrations.AddConstraint(
            model_name="supportstatustransition",
            constraint=models.UniqueConstraint(
                fields=("from_status", "to_status"),
                name="unique_support_status_transition",
            ),
        ),
        migrations.AddConstraint(
            model_name="supportteam",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("code",),
                name="unique_active_support_team_code",
            ),
        ),
        migrations.AddConstraint(
            model_name="supportteam",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("name",),
                name="unique_active_support_team_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="supportcategory",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("name",),
                name="unique_active_support_category_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="cannedresponse",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("title", "team"),
                name="unique_active_canned_response_title_team",
            ),
        ),
        migrations.AddIndex(
            model_name="supportticket",
            index=models.Index(fields=["status", "priority", "created_at"], name="idx_ticket_queue"),
        ),
        migrations.AddIndex(
            model_name="supportticket",
            index=models.Index(fields=["assignee", "status"], name="idx_ticket_assignee_status"),
        ),
        migrations.AddIndex(
            model_name="supportticket",
            index=models.Index(fields=["requester", "created_at"], name="idx_ticket_req_created"),
        ),
        migrations.AddIndex(
            model_name="supportticket",
            index=models.Index(fields=["category"], name="idx_ticket_category"),
        ),
        migrations.AddIndex(
            model_name="supportticket",
            index=models.Index(fields=["team", "status"], name="idx_ticket_team_status"),
        ),
        migrations.AddIndex(
            model_name="supportticket",
            index=models.Index(fields=["resolution_due_at"], name="idx_ticket_resolution_due"),
        ),
        migrations.AddIndex(
            model_name="supportticket",
            index=models.Index(fields=["response_due_at"], name="idx_ticket_response_due"),
        ),
        migrations.AddConstraint(
            model_name="supportticket",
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
            model_name="supportticket",
            constraint=models.CheckConstraint(
                condition=models.Q(("parent", models.F("pk")), _negated=True),
                name="ticket_parent_not_self",
            ),
        ),
        migrations.AddConstraint(
            model_name="supportticket",
            constraint=models.CheckConstraint(
                condition=models.Q(("page_path", ""), ("page_path__startswith", "/"), _connector="OR"),
                name="ticket_page_path_relative",
            ),
        ),
        migrations.AddIndex(
            model_name="ticketactivity",
            index=models.Index(fields=["ticket", "occurred_at"], name="idx_activity_ticket_occurred"),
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
