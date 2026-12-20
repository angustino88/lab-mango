"""New tickets are e-mailed to the lab management mailing lists through the transactional outbox."""

import pytest
from django.core import mail
from django.db import IntegrityError, transaction

from core.service_desk.features.tickets.application.create_ticket import CreateTicketInput, create_ticket
from core.service_desk.features.tickets.application.notifications import queue_address_email
from core.service_desk.features.tickets.application.tasks import process_notification_outbox
from core.service_desk.models.outbox import NotificationOutbox
from core.users.models import LabManagementEmail


def _new(setup, actor, **kw):
    return create_ticket(
        CreateTicketInput(
            subject=kw.pop("subject", "Oscilloscope dead"),
            description="secret serial 1234",
            category_id=setup["category"].id,
            **kw,
        ),
        actor=actor,
    )


def _address_rows():
    return NotificationOutbox.objects.filter(recipient__isnull=True)


@pytest.mark.django_db
class TestQueueing:
    def test_new_ticket_queues_one_email_per_active_list(self, service_desk_setup, requester_user):
        LabManagementEmail.objects.create(email="lab-mgmt@example.com")
        LabManagementEmail.objects.create(email="LAB-MGMT@example.com ")  # same list, different spelling
        LabManagementEmail.objects.create(email="coordinators@example.com", display_name="Coordinators")
        LabManagementEmail.objects.create(email="old-list@example.com", is_active=False)

        ticket = _new(service_desk_setup, requester_user)

        rows = list(_address_rows())
        assert sorted(r.recipient_email for r in rows) == ["coordinators@example.com", "lab-mgmt@example.com"]
        assert {r.channel for r in rows} == {"email"}
        payload = rows[0].payload
        assert payload["event_name"] == "ticket_created"
        assert payload["subject"] == f"[{ticket.key}] New unassigned ticket: Oscilloscope dead"
        assert "Category: General Hardware" in payload["message"]
        assert "Assignee: Unassigned" in payload["message"]
        assert "secret serial" not in payload["message"]  # the description is never copied out

    def test_explicitly_assigned_ticket_is_not_broadcast(self, service_desk_setup, agent_user):
        LabManagementEmail.objects.create(email="lab-mgmt@example.com")
        _new(service_desk_setup, agent_user, assignee_id=agent_user.pk)
        assert not _address_rows().exists()

    def test_auto_assigned_ticket_is_not_broadcast(self, service_desk_setup, requester_user, agent_user):
        LabManagementEmail.objects.create(email="lab-mgmt@example.com")
        category = service_desk_setup["category"]
        category.default_assignee = agent_user  # the category delegate takes it
        category.save()

        ticket = _new(service_desk_setup, requester_user)

        assert ticket.assignee_id == agent_user.pk
        assert not _address_rows().exists()

    def test_no_lists_configured_queues_nothing_extra(self, service_desk_setup, requester_user):
        _new(service_desk_setup, requester_user)
        assert not _address_rows().exists()

    def test_lists_are_not_emailed_for_other_events(self, service_desk_setup, requester_user, agent_user):
        from core.service_desk.features.tickets.application.add_comment import AddCommentInput, add_comment

        ticket = _new(service_desk_setup, requester_user)
        LabManagementEmail.objects.create(email="lab-mgmt@example.com")
        add_comment(AddCommentInput(ticket_key=ticket.key, body="On it"), actor=agent_user)

        assert not _address_rows().exists()

    def test_queueing_twice_for_one_event_keeps_one_row(self, requester_user):
        queue_address_email(event_id="evt-1", address="lab-mgmt@example.com", payload={"subject": "s"})
        queue_address_email(event_id="evt-1", address="lab-mgmt@example.com", payload={"subject": "s"})
        assert _address_rows().count() == 1


@pytest.mark.django_db
class TestRecipientConstraint:
    @pytest.mark.parametrize(
        "fields",
        [
            {"recipient_email": "", "channel": "email"},  # nobody
            {"recipient_email": "lab-mgmt@example.com", "channel": "in_app"},  # a list cannot get in-app
        ],
    )
    def test_address_rows_must_be_email_with_an_address(self, fields):
        with pytest.raises(IntegrityError), transaction.atomic():
            NotificationOutbox.objects.create(event_id="e", recipient=None, **fields)

    def test_row_cannot_have_both_user_and_address(self, requester_user):
        with pytest.raises(IntegrityError), transaction.atomic():
            NotificationOutbox.objects.create(
                event_id="e", recipient=requester_user, recipient_email="x@example.com", channel="email"
            )


def test_unassigned_template_uses_priority_colour_only_when_it_is_a_hex_colour():
    from core.service_desk.features.tickets.application.tasks import _email_bodies

    base = {
        "ticket_key": "SUP-1",
        "ticket_subject": "Broken",
        "email_template": "unassigned_ticket",
        "facts": [{"title": "Priority", "value": "High"}],
    }
    _, good = _email_bodies({**base, "priority_color": "#dc2626"}, subject="s", message="m", link="")
    _, bad = _email_bodies({**base, "priority_color": "red;background:url(x)"}, subject="s", message="m", link="")

    assert "color:#dc2626" in good
    assert "url(x)" not in bad and "color:#4b5563" in bad


@pytest.mark.django_db
def test_dispatcher_mails_the_list_address(service_desk_setup, requester_user, settings):
    settings.SERVICE_DESK_BASE_URL = "https://mango.example.com"
    LabManagementEmail.objects.create(email="lab-mgmt@example.com")
    ticket = _new(service_desk_setup, requester_user)

    process_notification_outbox()

    to_list = [m for m in mail.outbox if m.to == ["lab-mgmt@example.com"]]
    assert len(to_list) == 1
    message = to_list[0]
    assert message.subject == f"[{ticket.key}] New unassigned ticket: Oscilloscope dead"
    html = message.alternatives[0][0]
    assert f'href="https://mango.example.com/service-desk/{ticket.key}"' in html
    assert "lab management mailing list" in html
    assert "Needs an owner" in html and "Review and assign" in html
    assert "General Hardware" in html and "Unassigned" in html
    assert "secret serial" not in html
    assert _address_rows().get().status == "sent"
