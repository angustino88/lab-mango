"""Response shapes (audit F14, F17, F19, F20).

- Every collection is paged with ``meta.pagination`` and refuses a ``page_size`` over the maximum (COL-1).
- Enums are ``{value, label}``, and an empty enum is ``null`` (ENU-1).
- Labels are relations ``{id, name}``; only ``label_ids`` writes them, the ``labels`` names form is gone (REL-9).
- Attachments use the file names ``name``, ``size_bytes`` and ``status`` (FIL-1).
"""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.service_desk.models import TicketLabel

API = "/api/service-desk"
TICKETS = f"{API}/tickets"


def _ticket(client, setup, **extra):
    body = {"subject": "Shapes", "description": "Desc", "category_id": setup["category"].id, **extra}
    res = client.post(TICKETS, body, format="json")
    assert res.status_code == 201, res.content
    return res.json()["data"]


def _assert_paged(res, size):
    assert res.status_code == 200, res.content
    body = res.json()
    assert isinstance(body["data"], list)
    assert body["meta"]["pagination"]["page_size"] == size
    return body


@pytest.mark.django_db
class TestPaging:
    def test_ticket_sub_lists_are_paged(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        for _ in range(3):
            agent_client.post(f"{TICKETS}/{key}/comments", {"body": "Hello"}, format="json")
        body = _assert_paged(agent_client.get(f"{TICKETS}/{key}/comments", {"page_size": 2}), 2)
        assert len(body["data"]) == 2 and body["meta"]["pagination"]["count"] == 3
        _assert_paged(agent_client.get(f"{TICKETS}/{key}/activity", {"page_size": 5}), 5)
        _assert_paged(agent_client.get(f"{TICKETS}/{key}/links"), 25)
        _assert_paged(agent_client.get(f"{API}/canned-responses", {"ticket": key}), 25)

    @pytest.mark.parametrize(
        "path",
        ["categories", "priorities", "statuses", "admin/transitions", "teams", "labels", "admin/canned-responses"],
    )
    def test_admin_lists_are_paged(self, path, service_desk_setup, admin_client):
        _assert_paged(admin_client.get(f"{API}/{path}", {"page": 1, "page_size": 10}), 10)

    def test_page_size_over_the_maximum_is_400(self, service_desk_setup, admin_client):
        assert admin_client.get(f"{API}/categories", {"page_size": 101}).status_code == 400


@pytest.mark.django_db
class TestLabeledValues:
    def test_enums_are_value_and_label(self, service_desk_setup, agent_client):
        data = _ticket(agent_client, service_desk_setup, impact="1", urgency="2")
        assert data["impact"]["value"] == "1" and data["impact"]["label"]
        assert data["urgency"]["value"] == "2"
        assert data["resolution_code"] is None
        assert set(data["sla"]["state"]) == {"value", "label"}
        assert set(data["sla"]["response"]["state"]) == {"value", "label"}
        row = agent_client.get(TICKETS).json()["data"][0]
        assert set(row["impact"]) == {"value", "label"}

    def test_empty_enums_are_null(self, service_desk_setup, agent_client):
        data = _ticket(agent_client, service_desk_setup)
        assert data["impact"] is None and data["urgency"] is None

    def test_transition_roles_are_value_and_label(self, service_desk_setup, admin_client):
        rows = admin_client.get(f"{API}/admin/transitions").json()["data"]
        for row in rows:
            assert all(set(role) == {"value", "label"} for role in row["allowed_roles"])


@pytest.mark.django_db
class TestLabels:
    def test_labels_read_as_relations_and_write_by_id(self, service_desk_setup, agent_client):
        urgent = TicketLabel.objects.create(name="urgent")
        data = _ticket(agent_client, service_desk_setup, label_ids=[urgent.id])
        assert data["labels"] == [{"id": urgent.id, "name": "urgent"}]
        res = agent_client.patch(
            f"{TICKETS}/{data['key']}", {"label_ids": [], "version": data["version"]}, format="json"
        )
        assert res.status_code == 200, res.content
        assert res.json()["data"]["labels"] == []

    def test_label_names_are_no_longer_accepted(self, service_desk_setup, agent_client):
        body = {"subject": "x", "description": "y", "category_id": service_desk_setup["category"].id}
        res = agent_client.post(TICKETS, {**body, "labels": ["network"]}, format="json")
        assert res.status_code == 422, res.content
        assert ("labels", "unknown_field") in [(d["field"], d["code"]) for d in res.json()["error"]["details"]]
        assert not TicketLabel.objects.filter(name="network").exists()

    def test_unknown_label_id_is_422(self, service_desk_setup, agent_client):
        body = {
            "subject": "x",
            "description": "y",
            "category_id": service_desk_setup["category"].id,
            "label_ids": [999999],
        }
        res = agent_client.post(TICKETS, body, format="json")
        assert res.status_code == 422, res.content
        assert res.json()["error"]["code"] == "invalid_field_value"

    @pytest.mark.parametrize("module", ["create_ticket", "update_ticket"])
    def test_label_deleted_before_the_write_is_422_and_not_recreated(
        self, module, service_desk_setup, agent_client, monkeypatch
    ):
        """Race guard: the ids are locked inside the write, so a label deleted after the pre-check is not recreated."""
        import importlib

        triage = importlib.import_module("core.service_desk.features.tickets.application.triage")

        data = _ticket(agent_client, service_desk_setup)
        vpn = TicketLabel.objects.create(name="vpn")
        real = triage.label_names_for_ids

        def names_then_delete(ids):
            names = real(ids)
            TicketLabel.objects.filter(pk=vpn.pk).delete()
            return names

        monkeypatch.setattr(
            importlib.import_module(f"core.service_desk.features.tickets.application.{module}"),
            "label_names_for_ids",
            names_then_delete,
        )
        if module == "create_ticket":
            body = {"subject": "x", "description": "y", "category_id": service_desk_setup["category"].id}
            res = agent_client.post(TICKETS, {**body, "label_ids": [vpn.pk]}, format="json")
        else:
            res = agent_client.patch(
                f"{TICKETS}/{data['key']}", {"label_ids": [vpn.pk], "version": data["version"]}, format="json"
            )
        assert res.status_code == 422, res.content
        assert res.json()["error"]["code"] == "invalid_field_value"
        assert not TicketLabel.objects.filter(name__iexact="vpn").exists()


@pytest.mark.django_db
class TestAttachmentNames:
    def test_attachment_uses_file_resource_names(self, service_desk_setup, requester_client):
        key = _ticket(requester_client, service_desk_setup)["key"]
        upload = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        res = requester_client.post(f"{TICKETS}/{key}/attachments", {"file": upload}, format="multipart")
        assert res.status_code == 201, res.content
        data = res.json()["data"]
        assert data["name"] == "notes.txt" and data["size_bytes"] == 5
        assert set(data["status"]) == {"value", "label"}
        assert not {"filename", "size", "scan_status"} & set(data)
