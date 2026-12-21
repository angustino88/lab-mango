"""Unit tests for Service Desk application commands and business rules."""

from datetime import timedelta

import pytest
from django.utils import timezone
from freezegun import freeze_time

from core.service_desk.contracts import ActivityEventType, CommentVisibility, SystemState
from core.service_desk.exceptions import (
    AttachmentSizeLimitExceededError,
    AttachmentTypeNotAllowedError,
    CommentAuthorMismatchError,
    CommentEditWindowExpiredError,
    ConcurrencyConflictError,
    ConfigurationInUseError,
    DuplicateResourceLinkError,
    MissingResolutionSummaryError,
    MissingTransitionReasonError,
    PermissionDeniedError,
    RecordNotFoundError,
    ReopenWindowExpiredError,
    TicketCreationDisabledError,
)
from core.service_desk.features.tickets.application import (
    AddAttachmentInput,
    AddCommentInput,
    AssignTicketInput,
    CreateCategoryInput,
    CreateTicketInput,
    LinkResourceInput,
    TransitionTicketInput,
    UnlinkResourceInput,
    UpdateCommentInput,
    UpdateTicketInput,
    add_attachment,
    add_comment,
    assign_ticket,
    create_category,
    create_ticket,
    delete_category,
    link_resource,
    transition_ticket,
    unlink_resource,
    update_comment,
    update_ticket,
)
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.outbox import NotificationOutbox
from core.service_desk.models.ticket import Ticket
from tests.factories import BenchFactory, UserFactory


@pytest.mark.django_db
class TestTicketCreation:
    def test_create_ticket_success_and_auto_sequence(self, service_desk_setup, requester_user):
        cmd = CreateTicketInput(
            subject="Oscilloscope broken",
            description="Screen flickers and fails to calibrate.",
            category_id=service_desk_setup["category"].id,
            priority_id=service_desk_setup["priority_med"].id,
        )
        ticket = create_ticket(cmd, actor=requester_user)

        assert ticket.id is not None
        assert ticket.key == f"SUP-{ticket.number:06d}"
        assert ticket.status.system_state == SystemState.OPEN.value
        assert ticket.requester == requester_user
        assert ticket.version == 1

        # Check activity entry was created
        act = TicketActivity.objects.filter(ticket=ticket, event_type=ActivityEventType.CREATED.value).first()
        assert act is not None
        assert act.actor == requester_user

        # Check outbox notifications were queued
        assert NotificationOutbox.objects.filter(payload__ticket_key=ticket.key).exists()

        # Second ticket gets next sequence
        ticket2 = create_ticket(cmd, actor=requester_user)
        assert ticket2.number == ticket.number + 1
        assert ticket2.key == f"SUP-{ticket2.number:06d}"

    def test_idempotency_key_prevents_duplicate(self, service_desk_setup, requester_user):
        cmd = CreateTicketInput(
            subject="Idempotent test",
            description="Desc",
            category_id=service_desk_setup["category"].id,
            priority_id=service_desk_setup["priority_med"].id,
            idempotency_key="idemp-key-12345",
        )
        t1 = create_ticket(cmd, actor=requester_user)
        t2 = create_ticket(cmd, actor=requester_user)
        assert t1.id == t2.id
        assert Ticket.objects.filter(idempotency_key="idemp-key-12345").count() == 1

    def test_create_ticket_disabled_if_no_category(self, service_desk_setup, requester_user):
        TicketCategory.objects.all().update(is_active=False)
        cmd = CreateTicketInput(
            subject="Test",
            description="Desc",
            category_id=service_desk_setup["category"].id,
            priority_id=service_desk_setup["priority_med"].id,
        )
        with pytest.raises(TicketCreationDisabledError):
            create_ticket(cmd, actor=requester_user)

    def test_create_on_behalf_of_other_user(self, service_desk_setup, agent_user, requester_user):
        other_user = UserFactory(username="other_person")
        cmd = CreateTicketInput(
            subject="Reported on behalf",
            description="Created by agent for requester",
            category_id=service_desk_setup["category"].id,
            priority_id=service_desk_setup["priority_med"].id,
            on_behalf_of_id=other_user.id,
        )
        ticket = create_ticket(cmd, actor=agent_user)
        assert ticket.created_by == agent_user
        assert ticket.requester == other_user

    def test_requester_cannot_create_on_behalf(self, service_desk_setup, requester_user):
        other_user = UserFactory(username="other_person_2")
        cmd = CreateTicketInput(
            subject="Unauthorized behalf",
            description="Desc",
            category_id=service_desk_setup["category"].id,
            priority_id=service_desk_setup["priority_med"].id,
            on_behalf_of_id=other_user.id,
        )
        with pytest.raises(PermissionDeniedError):
            create_ticket(cmd, actor=requester_user)


@pytest.mark.django_db
class TestTicketUpdateAndConcurrency:
    def test_update_ticket_success(self, service_desk_setup, requester_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Initial",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        updated = update_ticket(
            UpdateTicketInput(
                ticket_key=ticket.key,
                version=ticket.version,
                subject="Updated subject",
            ),
            actor=requester_user,
        )
        assert updated.subject == "Updated subject"
        assert updated.version == 2

    def test_update_ticket_concurrency_conflict(self, service_desk_setup, requester_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Initial",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        with pytest.raises(ConcurrencyConflictError):
            update_ticket(
                UpdateTicketInput(
                    ticket_key=ticket.key,
                    version=ticket.version - 1,  # Stale version
                    subject="Stale update",
                ),
                actor=requester_user,
            )


@pytest.mark.django_db
class TestTicketUpdateNotifications:
    """Only the edits in NOTIFIED_UPDATE_FIELDS are sent to people on the ticket; triage edits stay in history."""

    def _ticket(self, setup, requester):
        return create_ticket(
            CreateTicketInput(
                subject="Microscope focus drift",
                description="Original description",
                category_id=setup["category"].id,
                priority_id=setup["priority_med"].id,
            ),
            actor=requester,
        )

    def test_update_notifies_requester_with_filtered_changes_only(
        self, service_desk_setup, requester_user, agent_user
    ):
        ticket = self._ticket(service_desk_setup, requester_user)
        update_ticket(
            UpdateTicketInput(
                ticket_key=ticket.key,
                version=ticket.version,
                subject="Microscope focus drifts after warm-up",
                priority_id=service_desk_setup["priority_high"].id,
                description="Secret internal detail",
                impact="1",
                external_reference="EXT-42",
            ),
            actor=agent_user,
        )
        rows = NotificationOutbox.objects.filter(payload__event_name="ticket_updated")
        assert {(row.recipient, row.channel) for row in rows} == {
            (requester_user, "email"),
            (requester_user, "in_app"),
        }
        payload = rows.first().payload
        assert [change["field"] for change in payload["changes"]] == ["subject", "priority", "description"]
        assert payload["changes"][1] == {"field": "priority", "label": "Priority", "old": "Medium", "new": "High"}
        assert payload["changes"][2] == {"field": "description", "label": "Description", "old": "", "new": "Updated"}
        assert "Secret internal detail" not in str(payload) and "EXT-42" not in str(payload)
        assert payload["message"].endswith(f"updated the subject, priority and description of ticket [{ticket.key}].")
        # The full edit, including the filtered-out fields, is still in the ticket history.
        activity = TicketActivity.objects.get(ticket=ticket, event_type=ActivityEventType.UPDATED.value)
        assert {"impact", "external_reference", "description"} <= set(activity.payload["changes"])

    def test_triage_only_update_sends_nothing(self, service_desk_setup, requester_user, agent_user):
        ticket = self._ticket(service_desk_setup, requester_user)
        update_ticket(
            UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, impact="1", external_reference="EXT-1"),
            actor=agent_user,
        )
        assert not NotificationOutbox.objects.filter(payload__event_name="ticket_updated").exists()

    def test_actor_is_not_notified_of_own_update(self, service_desk_setup, requester_user):
        ticket = self._ticket(service_desk_setup, requester_user)
        update_ticket(
            UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, subject="Renamed"), actor=requester_user
        )
        assert not NotificationOutbox.objects.filter(payload__event_name="ticket_updated").exists()

    def test_update_email_lists_only_filtered_changes(self, service_desk_setup, requester_user, agent_user, settings):
        from django.core import mail

        from core.service_desk.features.tickets.application.tasks import process_notification_outbox

        settings.SERVICE_DESK_BASE_URL = "https://mango.example.com"
        ticket = self._ticket(service_desk_setup, requester_user)
        NotificationOutbox.objects.all().delete()
        update_ticket(
            UpdateTicketInput(
                ticket_key=ticket.key,
                version=ticket.version,
                priority_id=service_desk_setup["priority_high"].id,
                external_reference="EXT-42",
            ),
            actor=agent_user,
        )
        assert process_notification_outbox() == 0  # held while the ticket may still be edited
        with freeze_time(timezone.now() + timedelta(minutes=6)):
            process_notification_outbox()
        (email,) = mail.outbox
        assert email.subject == f"[{ticket.key}] Ticket Updated: Microscope focus drift"
        assert "Priority: Medium -> High" in email.body and "EXT-42" not in email.body
        html = email.alternatives[0][0]
        assert "<title>Ticket Updated: Microscope focus drift</title>" in html
        assert ">Medium<" in html and ">High<" in html and "EXT-42" not in html
        assert f'href="https://mango.example.com/service-desk/{ticket.key}"' in html
        assert "EDS" not in html


@pytest.mark.django_db
class TestTicketUpdateAntiSpam:
    """Field-by-field edits become one message per recipient and channel, not one per save."""

    def _ticket(self, setup, requester):
        return create_ticket(
            CreateTicketInput(
                subject="Oven alarm",
                description="d",
                category_id=setup["category"].id,
                priority_id=setup["priority_med"].id,
            ),
            actor=requester,
        )

    def _edit(self, ticket, actor, **fields):
        ticket.refresh_from_db()
        return update_ticket(UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, **fields), actor=actor)

    def _updates(self, channel="email"):
        return list(NotificationOutbox.objects.filter(payload__event_name="ticket_updated", channel=channel))

    def test_edits_in_a_row_merge_into_one_message(self, service_desk_setup, requester_user, agent_user, admin_user):
        ticket = self._ticket(service_desk_setup, requester_user)
        start = timezone.now()
        with freeze_time(start):
            self._edit(ticket, agent_user, subject="Oven alarm keeps sounding")
        with freeze_time(start + timedelta(minutes=2)):
            self._edit(ticket, agent_user, priority_id=service_desk_setup["priority_high"].id)
        with freeze_time(start + timedelta(minutes=3)):
            self._edit(ticket, admin_user, priority_id=service_desk_setup["priority_low"].id)

        (row,) = [r for r in self._updates() if r.recipient == requester_user]
        assert len(self._updates("in_app")) == len(self._updates())  # in-app is grouped the same way
        payload = row.payload
        assert [(c["field"], c["old"], c["new"]) for c in payload["changes"]] == [
            ("subject", "Oven alarm", "Oven alarm keeps sounding"),
            ("priority", "Medium", "Low"),  # first 'before', latest 'now'
        ]
        assert payload["subject"] == f"[{ticket.key}] Ticket Updated: Oven alarm keeps sounding"
        assert payload["message"].startswith(f"{payload['actor_names'][0]} and {payload['actor_names'][1]} updated")
        # Held for a quiet period after the last edit.
        assert row.next_attempt_at == start + timedelta(minutes=3) + timedelta(minutes=5)

    def test_continuous_editing_is_capped(self, service_desk_setup, requester_user, agent_user):
        ticket = self._ticket(service_desk_setup, requester_user)
        start = timezone.now()
        for minute in range(0, 20, 4):
            with freeze_time(start + timedelta(minutes=minute)):
                self._edit(ticket, agent_user, subject=f"Oven alarm v{minute}")
        rows = [r for r in self._updates() if r.recipient == requester_user]
        # One message held to at most 15 minutes after the first edit; the edit at minute 16 starts the next one.
        assert [r.next_attempt_at for r in rows if r.payload["first_edit_at"] == start.isoformat()] == [
            start + timedelta(minutes=15)
        ]
        assert len(rows) == 2

    def test_edit_undone_before_sending_sends_nothing(self, service_desk_setup, requester_user, agent_user):
        ticket = self._ticket(service_desk_setup, requester_user)
        self._edit(ticket, agent_user, priority_id=service_desk_setup["priority_high"].id)
        self._edit(ticket, agent_user, priority_id=service_desk_setup["priority_med"].id)
        assert self._updates() == [] and self._updates("in_app") == []

    def test_message_being_sent_is_never_merged_into(self, service_desk_setup, requester_user, agent_user):
        from core.service_desk.features.tickets.application.tasks import _claim_outbox_batch

        ticket = self._ticket(service_desk_setup, requester_user)
        start = timezone.now()
        with freeze_time(start):
            self._edit(ticket, agent_user, subject="First")
        with freeze_time(start + timedelta(minutes=6)):
            assert _claim_outbox_batch(100)  # a worker has picked the message up (leased, still pending)
            self._edit(ticket, agent_user, subject="Second")
        rows = sorted((r for r in self._updates() if r.recipient == requester_user), key=lambda r: r.created_at)
        assert [r.payload["changes"][0]["new"] for r in rows] == ["First", "Second"]


@pytest.mark.django_db
class TestTicketAssignment:
    def test_agent_can_assign(self, service_desk_setup, agent_user, requester_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Assign me",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        assigned = assign_ticket(
            AssignTicketInput(ticket_key=ticket.key, assignee_id=agent_user.id),
            actor=agent_user,
        )
        assert assigned.assignee == agent_user
        assert TicketActivity.objects.filter(ticket=ticket, event_type=ActivityEventType.ASSIGNED.value).exists()

    def test_requester_cannot_assign(self, service_desk_setup, requester_user, agent_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Assign attempt",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        with pytest.raises(PermissionDeniedError):
            assign_ticket(
                AssignTicketInput(ticket_key=ticket.key, assignee_id=agent_user.id),
                actor=requester_user,
            )


@pytest.mark.django_db
class TestTicketLifecycleTransitions:
    def test_full_lifecycle_and_reopen(self, service_desk_setup, agent_user, requester_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Lifecycle test",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        # Open -> In Progress (agent)
        t1 = transition_ticket(
            TransitionTicketInput(
                ticket_key=ticket.key,
                to_status_id=service_desk_setup["status_active"].id,
                version=ticket.version,
            ),
            actor=agent_user,
        )
        assert t1.status == service_desk_setup["status_active"]

        # In Progress -> Resolved without summary fails
        with pytest.raises(MissingResolutionSummaryError):
            transition_ticket(
                TransitionTicketInput(
                    ticket_key=ticket.key,
                    to_status_id=service_desk_setup["status_resolved"].id,
                    version=t1.version,
                    resolution_summary="",
                ),
                actor=agent_user,
            )

        # In Progress -> Resolved with summary succeeds
        t2 = transition_ticket(
            TransitionTicketInput(
                ticket_key=ticket.key,
                to_status_id=service_desk_setup["status_resolved"].id,
                version=t1.version,
                resolution_summary="Replaced fuse",
                root_cause="Overvoltage spike",
            ),
            actor=agent_user,
        )
        assert t2.status == service_desk_setup["status_resolved"]
        assert t2.resolved_at is not None

        # Reopen without reason fails
        with pytest.raises(MissingTransitionReasonError):
            transition_ticket(
                TransitionTicketInput(
                    ticket_key=ticket.key,
                    to_status_id=service_desk_setup["status_open"].id,
                    version=t2.version,
                    reason="",
                ),
                actor=requester_user,
            )

        # Reopen with reason succeeds
        t3 = transition_ticket(
            TransitionTicketInput(
                ticket_key=ticket.key,
                to_status_id=service_desk_setup["status_open"].id,
                version=t2.version,
                reason="Issue reoccurred immediately",
            ),
            actor=requester_user,
        )
        assert t3.status == service_desk_setup["status_open"]
        assert t3.reopen_count == 1
        assert TicketActivity.objects.filter(ticket=ticket, event_type=ActivityEventType.REOPENED.value).exists()

    def test_reopen_outside_window_rejected(self, service_desk_setup, requester_user, agent_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Old resolved ticket",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        ticket.status = service_desk_setup["status_resolved"]
        ticket.resolved_at = timezone.now() - timedelta(days=20)  # Configured window is 14 days
        ticket.save()

        with pytest.raises(ReopenWindowExpiredError):
            transition_ticket(
                TransitionTicketInput(
                    ticket_key=ticket.key,
                    to_status_id=service_desk_setup["status_open"].id,
                    version=ticket.version,
                    reason="Too late",
                ),
                actor=requester_user,
            )


@pytest.mark.django_db
class TestTicketComments:
    def test_add_public_and_internal_comment(self, service_desk_setup, requester_user, agent_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Comment test",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        # Requester adds public comment
        c1 = add_comment(
            AddCommentInput(ticket_key=ticket.key, body="Any updates?"),
            actor=requester_user,
        )
        assert c1.visibility == CommentVisibility.PUBLIC.value

        # Requester cannot add internal note
        with pytest.raises(PermissionDeniedError):
            add_comment(
                AddCommentInput(
                    ticket_key=ticket.key, body="Internal note attempt", visibility=CommentVisibility.INTERNAL.value
                ),
                actor=requester_user,
            )

        # Agent adds internal note
        c2 = add_comment(
            AddCommentInput(
                ticket_key=ticket.key, body="Internal diagnostic note", visibility=CommentVisibility.INTERNAL.value
            ),
            actor=agent_user,
        )
        assert c2.visibility == CommentVisibility.INTERNAL.value

    def test_edit_comment_window_and_ownership(self, service_desk_setup, requester_user, agent_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Comment edit test",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        c = add_comment(
            AddCommentInput(ticket_key=ticket.key, body="Original message"),
            actor=requester_user,
        )

        # Edit within window succeeds
        c_edited = update_comment(
            UpdateCommentInput(comment_id=c.id, body="Edited message"),
            actor=requester_user,
        )
        assert c_edited.body == "Edited message"
        assert c_edited.edited_at is not None

        # A user who cannot see the ticket gets "not found" (audit F22); one who can still may not edit.
        other_user = UserFactory()
        with pytest.raises(RecordNotFoundError):
            update_comment(
                UpdateCommentInput(comment_id=c.id, body="Intruder edit"),
                actor=other_user,
            )
        with pytest.raises(CommentAuthorMismatchError):
            update_comment(
                UpdateCommentInput(comment_id=c.id, body="Intruder edit"),
                actor=agent_user,
            )

        # Edit outside 15 min window fails
        c.created_at = timezone.now() - timedelta(minutes=20)
        c.save(update_fields=["created_at"])
        with pytest.raises(CommentEditWindowExpiredError):
            update_comment(
                UpdateCommentInput(comment_id=c.id, body="Too late edit"),
                actor=requester_user,
            )


@pytest.mark.django_db
class TestTicketAttachments:
    def test_attachment_type_and_real_bytes_validation(self, service_desk_setup, requester_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Attachment test",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )

        # Valid text file
        att = add_attachment(
            AddAttachmentInput(
                ticket_key=ticket.key,
                filename="log.txt",
                content_type="text/plain",
                size=12,
                content=b"Sample log...",
            ),
            actor=requester_user,
        )
        assert att.id is not None
        assert att.filename == "log.txt"

        # Disallowed extension (.exe)
        with pytest.raises(AttachmentTypeNotAllowedError):
            add_attachment(
                AddAttachmentInput(
                    ticket_key=ticket.key,
                    filename="malicious.exe",
                    content_type="application/octet-stream",
                    size=10,
                    content=b"MZ\x90\x00\x03\x00\x00\x00",
                ),
                actor=requester_user,
            )

        # Executable disguised as .png
        with pytest.raises(AttachmentTypeNotAllowedError):
            add_attachment(
                AddAttachmentInput(
                    ticket_key=ticket.key,
                    filename="fake.png",
                    content_type="image/png",
                    size=10,
                    content=b"MZ\x90\x00fake",
                ),
                actor=requester_user,
            )

    def test_attachment_size_limit(self, service_desk_setup, requester_user):
        ticket = create_ticket(
            CreateTicketInput(
                subject="Large file test",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )
        service_desk_setup["settings"].max_attachment_size_bytes = 100
        service_desk_setup["settings"].save()

        with pytest.raises(AttachmentSizeLimitExceededError):
            add_attachment(
                AddAttachmentInput(
                    ticket_key=ticket.key,
                    filename="big.txt",
                    content_type="text/plain",
                    size=200,
                    content=b"A" * 200,
                ),
                actor=requester_user,
            )


@pytest.mark.django_db
class TestResourceTraceability:
    def test_link_and_unlink_resource_preserves_snapshot(self, service_desk_setup, requester_user, agent_user):
        bench = BenchFactory(name="Traceable Bench")
        ticket = create_ticket(
            CreateTicketInput(
                subject="Bench issue",
                description="Desc",
                category_id=service_desk_setup["category"].id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )

        link = link_resource(
            LinkResourceInput(ticket_key=ticket.key, resource_type="bench", resource_id=str(bench.id)),
            actor=requester_user,
        )
        assert link.is_active is True
        assert link.snapshot.get("name") == "Traceable Bench"

        # Duplicate link raises conflict
        with pytest.raises(DuplicateResourceLinkError):
            link_resource(
                LinkResourceInput(ticket_key=ticket.key, resource_type="bench", resource_id=str(bench.id)),
                actor=requester_user,
            )

        # Agent unlinks resource
        unlinked = unlink_resource(
            UnlinkResourceInput(
                ticket_key=ticket.key,
                resource_type="bench",
                resource_id=str(bench.id),
                reason="Linked by mistake",
            ),
            actor=agent_user,
        )
        assert unlinked.is_active is False
        assert unlinked.unlink_reason == "Linked by mistake"
        # Snapshot is retained forever for historical traceability
        assert unlinked.snapshot.get("name") == "Traceable Bench"


@pytest.mark.django_db
class TestAdminConfiguration:
    def test_delete_in_use_category_rejected(self, service_desk_setup, requester_user, admin_user):
        cat = create_category(
            CreateCategoryInput(name="In Use Category"),
            actor=admin_user,
        )
        create_ticket(
            CreateTicketInput(
                subject="Ticket in category",
                description="Desc",
                category_id=cat.id,
                priority_id=service_desk_setup["priority_med"].id,
            ),
            actor=requester_user,
        )

        with pytest.raises(ConfigurationInUseError):
            delete_category(cat.id, actor=admin_user)


@pytest.mark.django_db
def test_group_names_grant_no_support_role():
    from django.contrib.auth.models import Group

    from core.service_desk.contracts import ServiceDeskRole
    from core.service_desk.features.tickets.application.policies import resolve_service_desk_role
    from tests.factories import UserFactory

    user = UserFactory(username="named-group-only")
    for name in ("Support Agent", "Support Administrator", "Coordinator", "admin"):
        group, _ = Group.objects.get_or_create(name=name)
        user.groups.add(group)

    assert resolve_service_desk_role(user) == ServiceDeskRole.REQUESTER
