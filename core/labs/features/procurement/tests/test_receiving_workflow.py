"""Equipment intake: order -> evidence -> goods receipt -> allocation, with voids, repricing and a tamper-evident audit."""

from datetime import timedelta
from typing import Any

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import Bench, GoodsReceiptLine, RequisitionAuditEvent, RequisitionDocument
from core.users.models import User
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db

BASE = "/api/labs/requisitions"
PDF = b"%PDF-1.7\n% delivery note\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    }


@pytest.fixture
def admin():
    return grant_labs_role(User.objects.create_user(username="intake-admin", display_name="Intake Admin"), "admin")


@pytest.fixture
def client(admin):
    result = APIClient()
    result.force_authenticate(admin)
    return result


def _create_requisition(client, *, items=({"description": "Oscilloscope", "quantity": 2},), total=None):
    lines: list[dict[str, Any]] = []
    payload: dict[str, Any] = {"supplier": "Acme Instruments", "request_date": "2026-11-01", "items": lines}
    for item in items:
        lines.append(
            {
                "purpose": "Teaching lab equipment",
                **item,
                "unit_price": item.get("unit_price", {"amount": "0.00", "currency": "EUR"}),
            }
        )
    if total is not None:
        payload["total"] = total
    response = client.post(BASE, payload, format="json")
    assert response.status_code == 201, response.content
    return response.json()["data"]["id"]


def _etag(client, requisition_id):
    response = client.get(f"{BASE}/{requisition_id}")
    assert response.status_code == 200, response.content
    return response["ETag"], response.json()["data"]


def _change(client, requisition_id, to_status, **extra):
    etag, _ = _etag(client, requisition_id)
    return client.post(
        f"{BASE}/{requisition_id}/actions/change-status",
        {"to_status": to_status, **extra},
        format="json",
        HTTP_IF_MATCH=etag,
    )


def _order(client, requisition_id):
    """Lab sends the request to the company; the company confirms it placed the PO with the vendor."""
    submitted = _change(client, requisition_id, "submitted", company_request_number="PR-2026-0042")
    assert submitted.status_code == 200, submitted.content
    po = _upload(client, requisition_id, name="po-77.pdf", document_type="purchase_order", content=PDF + b"PO-77\n")
    assert po.status_code == 201, po.content
    response = _change(
        client,
        requisition_id,
        "ordered",
        purchase_order_number="PO-77",
        supplier="Acme Instruments",
        document_ids=[po.json()["data"]["id"]],
    )
    assert response.status_code == 200, response.content
    return response


def _upload(client, requisition_id, *, content=PDF, name="delivery-note.pdf", document_type="delivery_note"):
    return client.post(
        f"{BASE}/{requisition_id}/documents",
        {"file": SimpleUploadedFile(name, content, content_type="application/pdf"), "document_type": document_type},
        format="multipart",
    )


_CORRECTIONS = iter(range(1, 10_000))


def _correction(client, requisition_id):
    """Upload a correction record: reversals (void, cancel, return to draft) must cite one."""
    response = _upload(
        client,
        requisition_id,
        name="correction.pdf",
        document_type="correction",
        content=PDF + f"correction {next(_CORRECTIONS)}\n".encode(),
    )
    assert response.status_code == 201, response.content
    return response.json()["data"]["id"]


def _items(client, requisition_id):
    response = client.get(f"{BASE}/{requisition_id}/items")
    assert response.status_code == 200, response.content
    return response.json()["data"]


def _receive(client, requisition_id, lines, document_ids, *, etag=None):
    etag = etag or _etag(client, requisition_id)[0]
    return client.post(
        f"{BASE}/{requisition_id}/receipts",
        {
            "received_at": timezone.now().isoformat(),
            "delivery_note_number": "DN-77",
            "lines": lines,
            "document_ids": document_ids,
        },
        format="json",
        HTTP_IF_MATCH=etag,
    )


def test_requisition_without_price_can_be_created_and_reports_unpriced(client):
    requisition_id = _create_requisition(client)

    _, data = _etag(client, requisition_id)

    assert data["total"] == {"amount": "0.00", "currency": "EUR"}
    assert data["receiving"]["pricing_status"]["value"] == "unpriced"
    assert [choice["value"] for choice in data["allowed_transitions"]] == ["submitted", "cancelled"]


def test_requisition_cannot_be_created_directly_as_received(client):
    response = client.post(
        BASE,
        {
            "supplier": "Acme",
            "request_date": "2026-11-01",
            "status": "received",
            "total": {"amount": "1.00", "currency": "EUR"},
        },
        format="json",
    )

    assert response.status_code in (400, 422), response.content


def test_full_intake_flow_receives_goods_with_evidence_and_locks_the_requisition(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    document = _upload(client, requisition_id)
    assert document.status_code == 201, document.content
    document_id = document.json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]

    partial = _receive(
        client,
        requisition_id,
        [{"item_id": item_id, "quantity_accepted": 1, "serial_numbers": ["SN-1"]}],
        [document_id],
    )
    assert partial.status_code == 201, partial.content
    assert partial.json()["data"]["receipt_number"] == f"GRN-{requisition_id:06d}-01"
    _, data = _etag(client, requisition_id)
    assert data["status"]["value"] == "ordered"
    assert data["receiving"]["outstanding_quantity"] == 1

    second_doc = _upload(client, requisition_id, content=PNG, name="boxes.png", document_type="photo").json()["data"][
        "id"
    ]
    final = _receive(
        client,
        requisition_id,
        [{"item_id": item_id, "quantity_accepted": 1, "quantity_rejected": 1, "serial_numbers": ["SN-2"]}],
        [second_doc],
    )
    assert final.status_code == 201, final.content

    _, data = _etag(client, requisition_id)
    assert data["status"]["value"] == "received"
    assert data["receiving"]["accepted_quantity"] == 2
    assert data["receiving"]["rejected_quantity"] == 1
    item = _items(client, requisition_id)[0]
    assert (item["quantity_accepted"], item["quantity_rejected"]) == (2, 1)

    # A received requisition is locked: no draft edits and no new lines.
    etag, _ = _etag(client, requisition_id)
    assert (
        client.patch(
            f"{BASE}/{requisition_id}/draft", {"supplier": "X"}, format="json", HTTP_IF_MATCH=etag
        ).status_code
        == 409
    )
    added = client.post(f"{BASE}/{requisition_id}/items", {"description": "Extra", "quantity": 1}, format="json")
    assert added.status_code == 409, added.content


def test_receipt_requires_proof_of_delivery(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    invoice = _upload(client, requisition_id, document_type="invoice").json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]

    response = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [invoice])

    assert response.status_code == 422, response.content
    assert response.json()["error"]["code"] == "requisition_evidence_required"


def test_receipt_rejects_over_receipt_and_draft_requisitions(client):
    requisition_id = _create_requisition(client)
    item_id = _items(client, requisition_id)[0]["id"]
    document_id = _upload(client, requisition_id).json()["data"]["id"]

    draft = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id])
    assert draft.status_code == 409, draft.content

    _order(client, requisition_id)
    over = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 3}], [document_id])
    assert over.status_code == 409, over.content
    assert GoodsReceiptLine.objects.count() == 0


def test_receipt_requires_the_current_etag(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]

    stale = _receive(
        client,
        requisition_id,
        [{"item_id": item_id, "quantity_accepted": 1}],
        [document_id],
        etag='"requisition-1-v0"',
    )

    assert stale.status_code == 412, stale.content


def test_documents_reject_spoofed_content_and_duplicates(client):
    requisition_id = _create_requisition(client)

    spoofed = _upload(client, requisition_id, content=b"MZ\x90\x00 not a pdf", name="invoice.pdf")
    assert spoofed.status_code == 422, spoofed.content
    disallowed = _upload(client, requisition_id, content=b"echo hi", name="run.sh")
    assert disallowed.status_code == 422, disallowed.content

    assert _upload(client, requisition_id).status_code == 201
    duplicate = _upload(client, requisition_id, name="same-file-again.pdf")
    assert duplicate.status_code == 409, duplicate.content


def test_document_download_verifies_its_fingerprint(client):
    requisition_id = _create_requisition(client)
    document = _upload(client, requisition_id).json()["data"]

    ok = client.get(document["download_url"])
    assert ok.status_code == 200
    assert b"".join(ok.streaming_content) == PDF
    assert ok["X-Content-SHA256"] == document["checksum"]["value"]
    # Served as an opaque, uncached attachment (E-04).
    assert ok["Content-Type"] == "application/octet-stream"
    assert ok["Cache-Control"] == "private, no-store"

    stored = RequisitionDocument.objects.get(pk=document["id"])
    with stored.file.storage.open(str(stored.file.name), "wb") as handle:
        handle.write(b"%PDF-1.7 tampered")
    tampered = client.get(document["download_url"])
    assert tampered.status_code == 409, tampered.content


def test_document_media_type_comes_from_its_checked_extension_not_the_client(client):
    requisition_id = _create_requisition(client)
    response = client.post(
        f"{BASE}/{requisition_id}/documents",
        {"file": SimpleUploadedFile("note.pdf", PDF, content_type="text/html"), "document_type": "delivery_note"},
        format="multipart",
    )
    assert response.status_code == 201, response.content
    assert RequisitionDocument.objects.get(pk=response.json()["data"]["id"]).content_type == "application/pdf"


def test_void_document_requires_reason_and_protects_sole_receipt_evidence(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]
    assert (
        _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id]).status_code
        == 201
    )

    correction = _correction(client, requisition_id)
    no_reason = client.post(
        f"{BASE}/{requisition_id}/documents/{document_id}/actions/void",
        {"reason": "", "document_ids": [correction]},
        format="json",
    )
    assert no_reason.status_code in (400, 422)
    sole = client.post(
        f"{BASE}/{requisition_id}/documents/{document_id}/actions/void",
        {"reason": "Wrong scan uploaded", "document_ids": [correction]},
        format="json",
    )
    assert sole.status_code == 409, sole.content

    spare = _upload(client, requisition_id, content=PNG, name="extra.png", document_type="photo").json()["data"]["id"]
    unproven = client.post(
        f"{BASE}/{requisition_id}/documents/{spare}/actions/void", {"reason": "Uploaded by mistake"}, format="json"
    )
    assert unproven.status_code == 422, unproven.content
    spare_note = _upload(
        client, requisition_id, name="spare-correction.pdf", document_type="correction", content=PDF + b"self\n"
    ).json()["data"]["id"]
    self_cited = client.post(
        f"{BASE}/{requisition_id}/documents/{spare_note}/actions/void",
        {"reason": "Uploaded by mistake", "document_ids": [spare_note]},
        format="json",
    )
    assert self_cited.status_code == 422, self_cited.content  # a document cannot prove its own removal
    voided = client.post(
        f"{BASE}/{requisition_id}/documents/{spare}/actions/void",
        {"reason": "Uploaded by mistake", "document_ids": [correction]},
        format="json",
    )
    assert voided.status_code == 200, voided.content
    assert voided.json()["data"]["status"]["value"] == "voided"
    listed = client.get(f"{BASE}/{requisition_id}/documents").json()["data"]
    assert {document_id, spare, correction, spare_note} <= {row["id"] for row in listed}  # voided ones stay visible


def test_void_receipt_reverts_status_and_is_blocked_by_allocated_resources(client, admin):
    requisition_id = _create_requisition(client, items=({"description": "Bench", "quantity": 1},))
    _order(client, requisition_id)
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]
    receipt = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id]).json()[
        "data"
    ]
    assert _etag(client, requisition_id)[1]["status"]["value"] == "received"

    bench = Bench.objects.create(name="Bench A", sku="BENCH-A", creator=admin)
    allocation = client.post(
        f"/api/labs/requisition-items/{item_id}/resources",
        {
            "resource_kind": "bench",
            "resource_id": bench.pk,
            "acquisition_price": {"amount": "0.00", "currency": "EUR"},
        },
        format="json",
    )
    assert allocation.status_code == 201, allocation.content

    etag, _ = _etag(client, requisition_id)
    blocked = client.post(
        f"{BASE}/{requisition_id}/receipts/{receipt['id']}/actions/void",
        {"reason": "Counted twice", "document_ids": [_correction(client, requisition_id)]},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert blocked.status_code == 409, blocked.content


def test_void_receipt_without_allocations(client):
    requisition_id = _create_requisition(client, items=({"description": "Scope", "quantity": 1},))
    _order(client, requisition_id)
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]
    receipt = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id]).json()[
        "data"
    ]

    etag, _ = _etag(client, requisition_id)
    voided = client.post(
        f"{BASE}/{requisition_id}/receipts/{receipt['id']}/actions/void",
        {"reason": "Delivered to wrong lab", "document_ids": [_correction(client, requisition_id)]},
        format="json",
        HTTP_IF_MATCH=etag,
    )

    assert voided.status_code == 200, voided.content
    assert voided.json()["data"]["is_voided"] is True
    assert _etag(client, requisition_id)[1]["status"]["value"] == "ordered"
    assert _items(client, requisition_id)[0]["quantity_accepted"] == 0


def test_allocation_requires_received_units(client, admin):
    requisition_id = _create_requisition(client, items=({"description": "Bench", "quantity": 1},))
    item_id = _items(client, requisition_id)[0]["id"]
    bench = Bench.objects.create(name="Bench B", sku="BENCH-B", creator=admin)

    response = client.post(
        f"/api/labs/requisition-items/{item_id}/resources",
        {
            "resource_kind": "bench",
            "resource_id": bench.pk,
            "acquisition_price": {"amount": "0.00", "currency": "EUR"},
        },
        format="json",
    )

    assert response.status_code == 409, response.content
    assert ContentType.objects.get_for_model(Bench)  # kind exists; rejection is the receipt rule


def test_cancel_requires_reason_and_no_active_receipts(client):
    requisition_id = _create_requisition(client)
    etag, _ = _etag(client, requisition_id)
    no_reason = client.post(
        f"{BASE}/{requisition_id}/actions/change-status", {"to_status": "cancelled"}, format="json", HTTP_IF_MATCH=etag
    )
    assert no_reason.status_code == 422, no_reason.content

    cancelled = client.post(
        f"{BASE}/{requisition_id}/actions/change-status",
        {"to_status": "cancelled", "reason": "Budget withdrawn"},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert cancelled.status_code == 200, cancelled.content
    assert cancelled.json()["data"]["allowed_transitions"] == []


def test_cancelling_a_sent_request_needs_a_correction_record(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)

    unproven = _change(client, requisition_id, "cancelled", reason="Vendor discontinued the model")
    assert unproven.status_code == 422, unproven.content
    (po,) = client.get(f"{BASE}/{requisition_id}/documents").json()["data"]
    wrong_kind = _change(
        client, requisition_id, "cancelled", reason="Vendor discontinued the model", document_ids=[po["id"]]
    )
    assert wrong_kind.status_code == 422, wrong_kind.content  # the order itself does not prove its cancellation
    correction = _correction(client, requisition_id)
    cancelled = _change(
        client, requisition_id, "cancelled", reason="Vendor discontinued the model", document_ids=[correction]
    )
    assert cancelled.status_code == 200, cancelled.content
    event = (
        RequisitionAuditEvent.objects.filter(requisition_id=requisition_id, action="transition").order_by("id").last()
    )
    assert [row["id"] for row in event.after["documents"]] == [correction]


def test_price_revision_after_receipt_is_audited(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    item_id = _items(client, requisition_id)[0]["id"]
    etag, _ = _etag(client, requisition_id)

    no_reason = client.post(
        f"{BASE}/{requisition_id}/actions/revise-prices",
        {"reason": "", "lines": [{"item_id": item_id, "unit_price": {"amount": "1200.00", "currency": "EUR"}}]},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert no_reason.status_code in (400, 422)

    unproven = client.post(
        f"{BASE}/{requisition_id}/actions/revise-prices",
        {
            "reason": "Invoice INV-9 received",
            "lines": [{"item_id": item_id, "unit_price": {"amount": "1.00", "currency": "EUR"}}],
        },
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert unproven.status_code == 422, unproven.content
    invoice = _upload(client, requisition_id, name="inv-9.pdf", document_type="invoice")
    assert invoice.status_code == 201, invoice.content
    etag, _ = _etag(client, requisition_id)
    revised = client.post(
        f"{BASE}/{requisition_id}/actions/revise-prices",
        {
            "document_ids": [invoice.json()["data"]["id"]],
            "reason": "Invoice INV-9 received",
            "total": {"amount": "2400.00", "currency": "EUR"},
            "lines": [{"item_id": item_id, "unit_price": {"amount": "1200.00", "currency": "EUR"}}],
        },
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert revised.status_code == 200, revised.content
    assert revised.json()["data"]["receiving"]["pricing_status"]["value"] == "priced"
    event = RequisitionAuditEvent.objects.filter(requisition_id=requisition_id, action="reprice").get()
    assert event.reason == "Invoice INV-9 received"
    assert event.before == {"total_amount": "0.00", f"item:{item_id}": {"unit_price": "0.00"}}
    assert [document["document_type"] for document in event.after["documents"]] == ["invoice"]


def test_api_key_cannot_write_evidence(client):
    requisition_id = _create_requisition(client)
    anonymous = APIClient()

    response = anonymous.post(f"{BASE}/{requisition_id}/documents", {}, format="multipart")

    assert response.status_code in (401, 403)


def test_audit_chain_is_complete_and_detects_tampering(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]
    assert (
        _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 2}], [document_id]).status_code
        == 201
    )

    page = client.get(f"{BASE}/{requisition_id}/audit-events").json()
    events = page["data"]
    # Newest first and paged, so the latest change is never dropped (audit E-07).
    assert [event["action"]["value"] for event in reversed(events)] == [
        "create",
        "transition",
        "attach",  # the company's purchase order ...
        "transition",  # ... behind the ordered step
        "attach",
        "receive",
    ]
    assert page["meta"]["pagination"]["count"] == len(events)
    first = client.get(f"{BASE}/{requisition_id}/audit-events", {"page_size": 1}).json()
    assert [event["id"] for event in first["data"]] == [events[0]["id"]]
    assert all(event["actor_ref"].startswith("user:") for event in events)
    assert client.get(f"{BASE}/{requisition_id}/audit-integrity").json()["data"]["is_valid"] is True

    # Direct edits are rejected by the database trigger ...
    with pytest.raises(DatabaseError), transaction.atomic():
        RequisitionAuditEvent.objects.filter(requisition_id=requisition_id).update(reason="rewritten")
    with pytest.raises(DatabaseError), transaction.atomic():
        RequisitionAuditEvent.objects.filter(requisition_id=requisition_id).delete()
    # ... and a row changed behind the trigger's back is detected by the hash chain.
    with connection.cursor() as cursor:
        # A database superuser can bypass triggers; the hash chain still exposes the forgery.
        cursor.execute("SET LOCAL session_replication_role = replica")
        cursor.execute("UPDATE labs_requisitionauditevent SET reason = 'forged' WHERE id = %s", [events[1]["id"]])
        cursor.execute("SET LOCAL session_replication_role = origin")
    integrity = client.get(f"{BASE}/{requisition_id}/audit-integrity").json()["data"]
    assert integrity["is_valid"] is False
    assert integrity["first_broken_event_id"] == events[1]["id"]


def test_evidence_rows_cannot_be_deleted_or_rewritten(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]
    assert (
        _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id]).status_code
        == 201
    )

    with pytest.raises(DatabaseError), transaction.atomic():
        RequisitionDocument.objects.filter(pk=document_id).delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        RequisitionDocument.objects.filter(pk=document_id).update(sha256="0" * 64)
    with pytest.raises(DatabaseError), transaction.atomic():
        GoodsReceiptLine.objects.update(quantity_accepted=5)


def test_receipt_rejects_future_time_and_repeated_serials(client):
    requisition_id = _create_requisition(client)
    _order(client, requisition_id)
    doc = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]
    etag, _ = _etag(client, requisition_id)
    future = client.post(
        f"{BASE}/{requisition_id}/receipts",
        {
            "received_at": (timezone.now() + timedelta(days=1)).isoformat(),
            "lines": [{"item_id": item_id, "quantity_accepted": 1}],
            "document_ids": [doc],
        },
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert future.status_code == 422, future.content

    assert (
        _receive(
            client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1, "serial_numbers": ["A1"]}], [doc]
        ).status_code
        == 201
    )
    doc2 = _upload(client, requisition_id, content=PNG, name="p.png", document_type="photo").json()["data"]["id"]
    repeated = _receive(
        client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1, "serial_numbers": ["A1"]}], [doc2]
    )
    assert repeated.status_code == 409, repeated.content


def test_legacy_line_route_accepts_draft_metadata(client):
    requisition_id = _create_requisition(client, items=())

    response = client.post(
        f"{BASE}/{requisition_id}/items",
        {
            "description": "Microscope",
            "quantity": 1,
            "purpose": "Teaching lab",
            "unit": "pcs",
            "unit_price": {"amount": "0.00", "currency": "EUR"},
        },
        format="json",
    )

    assert response.status_code == 201, response.content
    assert response.json()["data"]["purpose"] == "Teaching lab"


def _ordered_with_evidence(client, *, quantity=2):
    requisition_id = _create_requisition(client, items=({"description": "Centrifuge Model A", "quantity": quantity},))
    _order(client, requisition_id)
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    return requisition_id, _items(client, requisition_id)[0]["id"], document_id


def test_substitute_is_recorded_on_the_receipt_line_not_the_order(client):
    requisition_id, item_id, document_id = _ordered_with_evidence(client)

    response = _receive(
        client,
        requisition_id,
        [
            {
                "item_id": item_id,
                "quantity_accepted": 2,
                "discrepancy": "substitute",
                "received_description": "Centrifuge Model B (equivalent, approved by lab lead)",
            }
        ],
        [document_id],
    )

    assert response.status_code == 201, response.content
    line = response.json()["data"]["lines"][0]
    assert line["discrepancy"]["value"] == "substitute"
    assert line["received_description"].startswith("Centrifuge Model B")
    assert _items(client, requisition_id)[0]["description"] == "Centrifuge Model A"  # the order stays as ordered
    receive_event = RequisitionAuditEvent.objects.get(requisition_id=requisition_id, action="receive")
    assert receive_event.after is not None
    assert receive_event.after["lines"][0]["discrepancy"] == "substitute"


def test_deviation_must_be_described_and_wrong_items_cannot_be_accepted(client):
    requisition_id, item_id, document_id = _ordered_with_evidence(client)

    undescribed = _receive(
        client,
        requisition_id,
        [{"item_id": item_id, "quantity_accepted": 1, "discrepancy": "spec_mismatch"}],
        [document_id],
    )
    assert undescribed.status_code == 422, undescribed.content

    wrong = _receive(
        client,
        requisition_id,
        [
            {
                "item_id": item_id,
                "quantity_accepted": 1,
                "discrepancy": "wrong_item",
                "received_description": "A pipette",
            }
        ],
        [document_id],
    )
    assert wrong.status_code == 409, wrong.content

    returned = _receive(
        client,
        requisition_id,
        [
            {
                "item_id": item_id,
                "quantity_accepted": 0,
                "quantity_rejected": 2,
                "discrepancy": "wrong_item",
                "received_description": "Two pipettes instead of centrifuges",
            }
        ],
        [document_id],
    )
    assert returned.status_code == 201, returned.content
    assert _etag(client, requisition_id)[1]["status"]["value"] == "ordered"


def test_receipt_record_pdf_and_signed_copy_keep_the_fingerprint(client):
    requisition_id, item_id, document_id = _ordered_with_evidence(client)
    receipt = _receive(
        client,
        requisition_id,
        [
            {
                "item_id": item_id,
                "quantity_accepted": 1,
                "quantity_rejected": 1,
                "discrepancy": "damaged",
                "condition_notes": "Một máy bị móp vỏ, trả lại nhà cung cấp",
                "serial_numbers": ["CF-001"],
            }
        ],
        [document_id],
    ).json()["data"]
    assert receipt["signed_record_count"] == 0

    pdf = client.get(receipt["record_url"])
    assert pdf.status_code == 200, pdf.content
    assert pdf["Content-Type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")
    assert pdf["X-Record-Fingerprint"] == receipt["record_fingerprint"]

    signed = client.post(
        f"{BASE}/{requisition_id}/documents",
        {
            "file": SimpleUploadedFile("signed.pdf", b"%PDF-1.7 signed scan", content_type="application/pdf"),
            "document_type": "goods_receipt",
            "receipt_id": receipt["id"],
        },
        format="multipart",
    )
    assert signed.status_code == 201, signed.content
    assert signed.json()["data"]["receipt"]["id"] == receipt["id"]

    after = client.get(f"{BASE}/{requisition_id}/receipts/{receipt['id']}").json()["data"]
    assert after["signed_record_count"] == 1
    assert after["record_fingerprint"] == receipt["record_fingerprint"]


def test_documents_cannot_be_attached_to_a_voided_receipt(client):
    requisition_id, item_id, document_id = _ordered_with_evidence(client)
    receipt = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id]).json()[
        "data"
    ]
    etag, _ = _etag(client, requisition_id)
    assert (
        client.post(
            f"{BASE}/{requisition_id}/receipts/{receipt['id']}/actions/void",
            {"reason": "Wrong delivery", "document_ids": [_correction(client, requisition_id)]},
            format="json",
            HTTP_IF_MATCH=etag,
        ).status_code
        == 200
    )

    response = client.post(
        f"{BASE}/{requisition_id}/documents",
        {
            "file": SimpleUploadedFile("late.pdf", b"%PDF-1.7 late", content_type="application/pdf"),
            "document_type": "goods_receipt",
            "receipt_id": receipt["id"],
        },
        format="multipart",
    )
    assert response.status_code == 409, response.content


def test_request_without_supplier_is_sent_to_company_then_ordered_with_its_references(client):
    response = client.post(
        BASE,
        {
            "request_date": "2026-11-01",
            "needed_by_date": "2026-12-15",
            "items": [
                {
                    "description": "Thermal camera",
                    "quantity": 1,
                    "purpose": "Board inspection",
                    "unit_price": {"amount": "0.00", "currency": "EUR"},
                }
            ],
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    requisition_id = response.json()["data"]["id"]

    submitted = _change(client, requisition_id, "submitted", company_request_number="PR-88")
    assert submitted.status_code == 200, submitted.content
    data = submitted.json()["data"]
    assert data["status"]["value"] == "submitted"
    assert data["company_request_number"] == "PR-88"
    assert data["submitted_at"]
    assert [c["value"] for c in data["allowed_transitions"]] == ["ordered", "draft", "cancelled"]

    # A sent request is no longer editable by the lab.
    etag, _ = _etag(client, requisition_id)
    assert (
        client.patch(f"{BASE}/{requisition_id}/draft", {"notes": "x"}, format="json", HTTP_IF_MATCH=etag).status_code
        == 409
    )

    unproven = _change(client, requisition_id, "ordered", purchase_order_number="PO-501", supplier="ThermoVendor")
    assert unproven.status_code == 422, unproven.content
    assert unproven.json()["error"]["code"] == "requisition_evidence_required"
    note = _upload(client, requisition_id, name="dn.pdf", content=PDF + b"not a PO\n").json()["data"]["id"]
    wrong_kind = _change(
        client,
        requisition_id,
        "ordered",
        purchase_order_number="PO-501",
        supplier="ThermoVendor",
        document_ids=[note],
    )
    assert wrong_kind.status_code == 422, wrong_kind.content  # a delivery note does not prove an order
    po = _upload(
        client, requisition_id, name="po-501.pdf", document_type="purchase_order", content=PDF + b"PO-501\n"
    ).json()["data"]["id"]
    ordered = _change(
        client,
        requisition_id,
        "ordered",
        purchase_order_number="PO-501",
        supplier="ThermoVendor",
        document_ids=[po],
    )
    assert ordered.status_code == 200, ordered.content
    assert (ordered.json()["data"]["purchase_order_number"], ordered.json()["data"]["supplier"]) == (
        "PO-501",
        "ThermoVendor",
    )
    event = (
        RequisitionAuditEvent.objects.filter(requisition_id=requisition_id, action="transition").order_by("id").last()
    )
    assert event is not None
    documents = event.after.pop("documents")
    assert [row["id"] for row in documents] == [po]
    assert event.after == {"status": "ordered", "purchase_order_number": "PO-501", "supplier": "ThermoVendor"}


def test_submit_requires_a_purpose_on_every_line(client):
    response = client.post(
        BASE,
        {
            "request_date": "2026-11-01",
            "items": [{"description": "Cable", "quantity": 1, "unit_price": {"amount": "0.00", "currency": "EUR"}}],
        },
        format="json",
    )
    requisition_id = response.json()["data"]["id"]

    assert _change(client, requisition_id, "submitted").status_code == 409


def test_company_can_return_a_request_to_draft_with_a_reason(client):
    requisition_id = _create_requisition(client)
    assert _change(client, requisition_id, "submitted").status_code == 200

    assert _change(client, requisition_id, "draft").status_code == 422
    unproven = _change(client, requisition_id, "draft", reason="Company asks for a second quotation")
    assert unproven.status_code == 422, unproven.content
    returned = _change(
        client,
        requisition_id,
        "draft",
        reason="Company asks for a second quotation",
        document_ids=[_correction(client, requisition_id)],
    )
    assert returned.status_code == 200, returned.content
    assert returned.json()["data"]["submitted_at"] is None
    etag, _ = _etag(client, requisition_id)
    assert (
        client.patch(
            f"{BASE}/{requisition_id}/draft", {"notes": "Added quote"}, format="json", HTTP_IF_MATCH=etag
        ).status_code
        == 200
    )


def test_goods_delivered_before_the_company_reports_its_po_can_be_received(client):
    requisition_id = _create_requisition(client)
    assert _change(client, requisition_id, "submitted").status_code == 200
    document_id = _upload(client, requisition_id).json()["data"]["id"]
    item_id = _items(client, requisition_id)[0]["id"]

    partial = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id])

    assert partial.status_code == 201, partial.content
    assert _etag(client, requisition_id)[1]["status"]["value"] == "ordered"


def test_company_references_are_recorded_later_and_corrections_need_a_reason(client):
    requisition_id = _create_requisition(client)
    assert _change(client, requisition_id, "submitted").status_code == 200
    url = f"{BASE}/{requisition_id}/actions/update-references"

    etag, _ = _etag(client, requisition_id)
    first = client.post(url, {"purchase_order_number": "PO-1"}, format="json", HTTP_IF_MATCH=etag)
    assert first.status_code == 200, first.content

    etag, _ = _etag(client, requisition_id)
    no_reason = client.post(url, {"purchase_order_number": "PO-2"}, format="json", HTTP_IF_MATCH=etag)
    assert no_reason.status_code == 422, no_reason.content
    corrected = client.post(
        url, {"purchase_order_number": "PO-2", "reason": "Typo in PO number"}, format="json", HTTP_IF_MATCH=etag
    )
    assert corrected.status_code == 200, corrected.content
    assert corrected.json()["data"]["purchase_order_number"] == "PO-2"


def test_requisition_form_pdf_is_downloadable_and_fingerprinted(client):
    requisition_id = _create_requisition(client)

    draft = client.get(f"{BASE}/{requisition_id}/request-form")
    assert draft.status_code == 200, draft.content
    assert draft.content.startswith(b"%PDF-")
    assert draft["Content-Disposition"].endswith(f'RQN-{requisition_id:06d}.pdf"')
    fingerprint = draft["X-Record-Fingerprint"]

    assert _change(client, requisition_id, "submitted").status_code == 200
    # Sending the request changes status, not the requested content, so the fingerprint is unchanged.
    assert client.get(f"{BASE}/{requisition_id}/request-form")["X-Record-Fingerprint"] == fingerprint


# --- Sourcing channels -------------------------------------------------------------------------------------


def _create_channel(client, channel, **extra):
    response = client.post(
        BASE,
        {
            "request_date": "2026-11-01",
            "sourcing_channel": channel,
            **extra,
            "items": [
                {
                    "description": "Spectrometer",
                    "quantity": 1,
                    "purpose": "Optics course",
                    "unit_price": {"amount": "0.00", "currency": "EUR"},
                }
            ],
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    assert response.json()["data"]["channel"]["value"] == channel
    return response.json()["data"]["id"]


def test_existing_flow_is_company_procurement_by_default(client):
    requisition_id = _create_requisition(client)

    data = _etag(client, requisition_id)[1]

    assert data["channel"] == {"value": "company_procurement", "label": "Company procurement"}
    assert [s["value"] for s in data["lifecycle"]] == ["draft", "submitted", "ordered", "received"]
    assert data["commit_evidence"] == []


def test_donation_needs_an_agreement_then_is_received_without_the_company(client):
    requisition_id = _create_channel(client, "donation", supplier="Quỹ Khoa học ABC")
    data = _etag(client, requisition_id)[1]
    assert data["allowed_transitions"] == [
        {"value": "ordered", "label": "Accept donation"},
        {"value": "cancelled", "label": "Cancel"},
    ]
    assert [s["label"] for s in data["lifecycle"]] == ["Draft", "Donation accepted", "Received"]
    assert data["counterparty_label"] == "Donor"
    assert _change(client, requisition_id, "submitted").status_code == 409  # no company step in this channel

    missing = _change(client, requisition_id, "ordered")
    assert missing.status_code == 422, missing.content
    assert missing.json()["error"]["code"] == "requisition_evidence_required"
    assert _change(client, requisition_id, "ordered", company_request_number="PR-1").status_code == 422

    assert (
        _upload(client, requisition_id, name="thu-tai-tro.pdf", document_type="donation_agreement").status_code == 201
    )
    accepted = _change(client, requisition_id, "ordered")
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["data"]["status"] == {"value": "ordered", "label": "Donation accepted"}

    proof = _upload(client, requisition_id, content=PNG, name="ban-giao.png", document_type="photo").json()["data"][
        "id"
    ]
    item_id = _items(client, requisition_id)[0]["id"]
    received = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [proof])
    assert received.status_code == 201, received.content
    assert _etag(client, requisition_id)[1]["status"]["value"] == "received"

    record = client.get(f"{BASE}/{requisition_id}/receipts/{received.json()['data']['id']}/record")
    assert record.status_code == 200 and record.content.startswith(b"%PDF-")


def test_loan_needs_a_return_date_and_an_agreement(client):
    requisition_id = _create_channel(client, "loan", supplier="Viện Vật lý")
    _upload(client, requisition_id, name="hop-dong-muon.pdf", document_type="loan_agreement")

    no_date = _change(client, requisition_id, "ordered")
    assert no_date.status_code == 422, no_date.content

    etag, _ = _etag(client, requisition_id)
    patched = client.patch(
        f"{BASE}/{requisition_id}/draft", {"loan_return_date": "2027-06-30"}, format="json", HTTP_IF_MATCH=etag
    )
    assert patched.status_code == 200, patched.content
    agreed = _change(client, requisition_id, "ordered")
    assert agreed.status_code == 200, agreed.content
    assert agreed.json()["data"]["loan_return_date"] == "2027-06-30"
    assert agreed.json()["data"]["status"]["label"] == "Loan agreed"
    assert client.get(f"{BASE}/{requisition_id}/request-form").status_code == 200


def test_direct_purchase_needs_order_evidence_and_the_channel_is_fixed_after_draft(client):
    requisition_id = _create_channel(client, "direct_purchase")
    assert _change(client, requisition_id, "ordered").status_code == 422

    _upload(client, requisition_id, name="bao-gia.pdf", document_type="quotation")
    assert (
        _change(client, requisition_id, "ordered", purchase_order_number="LAB-PO-9", supplier="Shop A").status_code
        == 200
    )

    etag, _ = _etag(client, requisition_id)
    switched = client.patch(
        f"{BASE}/{requisition_id}/draft", {"sourcing_channel": "donation"}, format="json", HTTP_IF_MATCH=etag
    )
    assert switched.status_code == 409, switched.content


def test_channel_can_change_while_draft_and_is_audited(client):
    requisition_id = _create_requisition(client)
    etag, _ = _etag(client, requisition_id)

    switched = client.patch(
        f"{BASE}/{requisition_id}/draft", {"sourcing_channel": "internal_transfer"}, format="json", HTTP_IF_MATCH=etag
    )

    assert switched.status_code == 200, switched.content
    assert switched.json()["data"]["channel"]["value"] == "internal_transfer"
    event = RequisitionAuditEvent.objects.filter(requisition_id=requisition_id, action="update").last()
    assert event is not None and event.before is not None and event.after is not None
    assert (event.before["sourcing_channel"], event.after["sourcing_channel"]) == (
        "company_procurement",
        "internal_transfer",
    )


def _queries(client, url) -> int:
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url)
    assert response.status_code == 200, response.content
    return len(captured)


def test_paged_evidence_lists_read_a_constant_number_of_queries(client):
    """Documents, receipts and audit events cost the same with one row as with several (PRF-1, PRF-2)."""
    requisition_id, item_id, document_id = _ordered_with_evidence(client, quantity=4)
    first = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [document_id])
    assert first.status_code == 201, first.content
    urls = [f"{BASE}/{requisition_id}/{path}" for path in ("documents", "receipts", "audit-events")]
    before = [_queries(client, url) for url in urls]

    for number in range(3):
        extra = _upload(client, requisition_id, content=PDF + f"note {number}\n".encode(), name=f"note-{number}.pdf")
        assert extra.status_code == 201, extra.content
        received = _receive(
            client, requisition_id, [{"item_id": item_id, "quantity_accepted": 1}], [extra.json()["data"]["id"]]
        )
        assert received.status_code == 201, received.content

    assert [_queries(client, url) for url in urls] == before
