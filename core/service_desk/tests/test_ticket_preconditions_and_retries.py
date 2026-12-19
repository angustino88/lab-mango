"""If-Match / ETag on ticket writes (audit F05) and Idempotency-Key on creates (audit F04, F29)."""

import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.service_desk.models import ServiceDeskCreateReceipt, Ticket, TicketAttachment, TicketComment

TICKETS = "/api/service-desk/tickets"


def _ticket_body(setup, subject="Retry"):
    return {"subject": subject, "description": "Desc", "category_id": setup["category"].id}


def _create(client, setup):
    res = client.post(TICKETS, _ticket_body(setup), format="json")
    assert res.status_code == 201, res.content
    return res


@pytest.mark.django_db
class TestTicketETag:
    def test_reads_and_writes_return_the_current_etag(self, service_desk_setup, requester_client, agent_client):
        created = _create(requester_client, service_desk_setup)
        data = created.json()["data"]
        assert created["ETag"] == data["etag"] == f'"ticket-{data["id"]}-v{data["version"]}"'
        detail = agent_client.get(f"{TICKETS}/{data['key']}")
        assert detail["ETag"] == detail.json()["data"]["etag"] == data["etag"]

        res = agent_client.patch(
            f"{TICKETS}/{data['key']}", {"subject": "Renamed"}, format="json", HTTP_IF_MATCH=data["etag"]
        )
        assert res.status_code == 200, res.content
        assert res["ETag"] == res.json()["data"]["etag"] != data["etag"]

    def test_stale_if_match_is_412_and_changes_nothing(self, service_desk_setup, requester_client, agent_client):
        data = _create(requester_client, service_desk_setup).json()["data"]
        stale = data["etag"]
        assert (
            agent_client.patch(f"{TICKETS}/{data['key']}", {"subject": "First"}, format="json", HTTP_IF_MATCH=stale)
        ).status_code == 200
        for res in (
            agent_client.patch(f"{TICKETS}/{data['key']}", {"subject": "Second"}, format="json", HTTP_IF_MATCH=stale),
            agent_client.post(
                f"{TICKETS}/{data['key']}/actions/transition",
                {"to_status_id": service_desk_setup["status_active"].id},
                format="json",
                HTTP_IF_MATCH=stale,
            ),
            agent_client.post(
                f"{TICKETS}/{data['key']}/actions/assign", {"assignee_id": None}, format="json", HTTP_IF_MATCH=stale
            ),
            # A weak validator never matches If-Match (WRT-9).
            agent_client.patch(
                f"{TICKETS}/{data['key']}", {"subject": "Weak"}, format="json", HTTP_IF_MATCH=f"W/{stale}"
            ),
        ):
            assert res.status_code == 412, res.content
            assert res.json()["error"]["code"] == "precondition_failed"
        assert Ticket.objects.get(key=data["key"]).subject == "First"

    def test_missing_precondition_is_428(self, service_desk_setup, requester_client, agent_client):
        key = _create(requester_client, service_desk_setup).json()["data"]["key"]
        for res in (
            agent_client.patch(f"{TICKETS}/{key}", {"subject": "No version"}, format="json"),
            agent_client.post(
                f"{TICKETS}/{key}/actions/transition",
                {"to_status_id": service_desk_setup["status_active"].id},
                format="json",
            ),
        ):
            assert res.status_code == 428, res.content
            assert res.json()["error"]["code"] == "precondition_required"

    def test_star_and_body_version_still_work(self, service_desk_setup, requester_client, agent_client):
        data = _create(requester_client, service_desk_setup).json()["data"]
        res = agent_client.patch(f"{TICKETS}/{data['key']}", {"subject": "Any"}, format="json", HTTP_IF_MATCH="*")
        assert res.status_code == 200, res.content
        # The body version keeps working for one release, with its old 409 on a stale value.
        version = res.json()["data"]["version"]
        assert (
            agent_client.patch(f"{TICKETS}/{data['key']}", {"subject": "Body", "version": version}, format="json")
        ).status_code == 200
        stale = agent_client.patch(f"{TICKETS}/{data['key']}", {"subject": "Old", "version": version}, format="json")
        assert stale.status_code == 409

    def test_if_match_on_a_ticket_the_caller_cannot_see_is_404(
        self, service_desk_setup, agent_client, requester_client
    ):
        data = _create(agent_client, service_desk_setup).json()["data"]
        res = requester_client.patch(
            f"{TICKETS}/{data['key']}", {"subject": "x"}, format="json", HTTP_IF_MATCH=data["etag"]
        )
        assert res.status_code in (403, 404)


@pytest.mark.django_db
class TestIdempotencyKey:
    def test_ticket_create_replays(self, service_desk_setup, requester_client):
        key = str(uuid.uuid4())
        first = requester_client.post(
            TICKETS, _ticket_body(service_desk_setup), format="json", HTTP_IDEMPOTENCY_KEY=key
        )
        again = requester_client.post(
            TICKETS, _ticket_body(service_desk_setup), format="json", HTTP_IDEMPOTENCY_KEY=key
        )
        assert first.status_code == again.status_code == 201
        assert again["Idempotency-Replayed"] == "true"
        assert "Idempotency-Replayed" not in first
        assert again.json() == first.json()
        assert again["Location"] == first["Location"]
        assert again["ETag"] == first["ETag"]
        assert Ticket.objects.filter(subject="Retry").count() == 1

    def test_same_key_with_another_body_or_path_is_reuse(self, service_desk_setup, requester_client):
        key = str(uuid.uuid4())
        ticket = requester_client.post(
            TICKETS, _ticket_body(service_desk_setup), format="json", HTTP_IDEMPOTENCY_KEY=key
        ).json()["data"]
        for res in (
            requester_client.post(
                TICKETS, _ticket_body(service_desk_setup, "Other"), format="json", HTTP_IDEMPOTENCY_KEY=key
            ),
            requester_client.post(
                f"{TICKETS}/{ticket['key']}/comments", {"body": "Hi"}, format="json", HTTP_IDEMPOTENCY_KEY=key
            ),
        ):
            assert res.status_code == 422, res.content
            assert res.json()["error"]["code"] == "idempotency_key_reuse"
        assert Ticket.objects.filter(subject="Other").count() == 0

    def test_keys_belong_to_one_caller(self, service_desk_setup, requester_client, agent_client):
        key = str(uuid.uuid4())
        mine = requester_client.post(
            TICKETS, _ticket_body(service_desk_setup), format="json", HTTP_IDEMPOTENCY_KEY=key
        )
        theirs = agent_client.post(TICKETS, _ticket_body(service_desk_setup), format="json", HTTP_IDEMPOTENCY_KEY=key)
        assert mine.status_code == theirs.status_code == 201
        assert "Idempotency-Replayed" not in theirs
        assert mine.json()["data"]["id"] != theirs.json()["data"]["id"]

    def test_invalid_key_is_400(self, service_desk_setup, requester_client):
        res = requester_client.post(TICKETS, _ticket_body(service_desk_setup), format="json", HTTP_IDEMPOTENCY_KEY="1")
        assert res.status_code == 400
        assert res.json()["error"]["code"] == "invalid_idempotency_key"

    def test_a_failed_attempt_is_not_stored(self, service_desk_setup, requester_client):
        key = str(uuid.uuid4())
        bad = requester_client.post(
            TICKETS,
            {**_ticket_body(service_desk_setup), "category_id": 987654},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        assert bad.status_code >= 400
        assert not ServiceDeskCreateReceipt.objects.filter(key=key).exists()

    def test_comment_and_attachment_replay(self, service_desk_setup, requester_client):
        ticket = _create(requester_client, service_desk_setup).json()["data"]
        key = str(uuid.uuid4())
        path = f"{TICKETS}/{ticket['key']}/comments"
        first = requester_client.post(path, {"body": "Once"}, format="json", HTTP_IDEMPOTENCY_KEY=key)
        again = requester_client.post(path, {"body": "Once"}, format="json", HTTP_IDEMPOTENCY_KEY=key)
        assert first.status_code == again.status_code == 201
        assert again["Idempotency-Replayed"] == "true"
        assert TicketComment.objects.filter(ticket__key=ticket["key"], body="Once").count() == 1

        key = str(uuid.uuid4())
        path = f"{TICKETS}/{ticket['key']}/attachments"

        def upload(content=b"same"):
            return requester_client.post(
                path,
                {"file": SimpleUploadedFile("a.txt", content, content_type="text/plain")},
                format="multipart",
                HTTP_IDEMPOTENCY_KEY=key,
            )

        first, again = upload(), upload()
        assert first.status_code == again.status_code == 201, first.content
        assert again["Idempotency-Replayed"] == "true"
        assert TicketAttachment.objects.filter(ticket__key=ticket["key"]).count() == 1
        other = upload(b"different bytes")
        assert other.status_code == 422
        assert other.json()["error"]["code"] == "idempotency_key_reuse"
