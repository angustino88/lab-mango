"""Register filters and summary, awaiting delivery, closing short deliveries, releasing allocations, one delivery
for several requisitions, loan returns, order amendments, approval with segregation of duties and notifications."""

import itertools
import json
from datetime import timedelta
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import Bench, GoodsReceipt, RequisitionApproval, RequisitionAuditEvent, RequisitionDocument
from core.users.models import User
from core.websocket.models import Notification, TeamsMessage
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db

BASE = "/api/labs/requisitions"
OUTSTANDING = "/api/labs/requisition-lines/outstanding"
PDF = b"%PDF-1.7\n% evidence\n"


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.STORAGES = {**settings.STORAGES, "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}


def _client(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture
def admin():
    return grant_labs_role(User.objects.create_user(username="fulfil-admin", display_name="Fulfil Admin"), "admin")


@pytest.fixture
def client(admin):
    return _client(admin)


def _create(client, *, items=(("Oscilloscope", 3),), supplier="Acme", channel=None, **extra) -> int:
    payload: dict[str, Any] = {
        "supplier": supplier,
        "request_date": "2026-11-01",
        "items": [
            {
                "description": description,
                "quantity": quantity,
                "purpose": "Teaching lab",
                "unit_price": {"amount": "10.00", "currency": "EUR"},
            }
            for description, quantity in items
        ],
        **extra,
    }
    if channel:
        payload["sourcing_channel"] = channel
    response = client.post(BASE, payload, format="json")
    assert response.status_code == 201, response.content
    return response.json()["data"]["id"]


def _share(client, requisition_id, user, role):
    response = client.put(f"{BASE}/{requisition_id}/collaborators/{user.pk}", {"role": role}, format="json")
    assert response.status_code in (200, 201), response.content


def _detail(client, requisition_id):
    response = client.get(f"{BASE}/{requisition_id}")
    assert response.status_code == 200, response.content
    return response["ETag"], response.json()["data"]


def _change(client, requisition_id, to_status, **extra):
    etag, _ = _detail(client, requisition_id)
    return client.post(
        f"{BASE}/{requisition_id}/actions/change-status",
        {"to_status": to_status, **extra},
        format="json",
        HTTP_IF_MATCH=etag,
    )


def _order(client, requisition_id):
    assert _change(client, requisition_id, "submitted").status_code == 200
    po = _upload(client, requisition_id, document_type="purchase_order", name="po.pdf")
    response = _change(client, requisition_id, "ordered", purchase_order_number="PO-1", document_ids=[po])
    assert response.status_code == 200, response.content


_UNIQUE = itertools.count()


def _upload(client, requisition_id, *, document_type="delivery_note", name="note.pdf", content=None) -> int:
    # Every upload gets distinct bytes: identical files are rejected as duplicates within a requisition.
    content = content or PDF + f"{next(_UNIQUE)}\n".encode()
    response = client.post(
        f"{BASE}/{requisition_id}/documents",
        {"file": SimpleUploadedFile(name, content, content_type="application/pdf"), "document_type": document_type},
        format="multipart",
    )
    assert response.status_code == 201, response.content
    return response.json()["data"]["id"]


def _items(client, requisition_id):
    return client.get(f"{BASE}/{requisition_id}/items").json()["data"]


def _receive(client, requisition_id, quantities: dict[int, int], *, document_id=None):
    etag, _ = _detail(client, requisition_id)
    document_id = document_id or _upload(client, requisition_id, name=f"dn-{timezone.now().timestamp()}.pdf")
    return client.post(
        f"{BASE}/{requisition_id}/receipts",
        {
            "received_at": timezone.now().isoformat(),
            "lines": [{"item_id": item_id, "quantity_accepted": qty} for item_id, qty in quantities.items()],
            "document_ids": [document_id],
        },
        format="json",
        HTTP_IF_MATCH=etag,
    )


def _correction(client, requisition_id) -> int:
    """A correction record: every reversal (void, release, cancel, return) must cite one."""
    return _upload(client, requisition_id, document_type="correction", name="correction.pdf")


def _void(client, requisition_id, receipt_id, reason):
    document_id = _correction(client, requisition_id)
    etag = _detail(client, requisition_id)[0]
    return client.post(
        f"{BASE}/{requisition_id}/receipts/{receipt_id}/actions/void",
        {"reason": reason, "document_ids": [document_id]},
        format="json",
        HTTP_IF_MATCH=etag,
    )


def _post(client, requisition_id, action, payload, *, etag=None):
    etag = etag or _detail(client, requisition_id)[0]
    return client.post(f"{BASE}/{requisition_id}/actions/{action}", payload, format="json", HTTP_IF_MATCH=etag)


# --- Register: server-side filters, summary, overdue --------------------------------------------------------


def test_register_filters_on_the_server_and_summarizes_every_page(client):
    late = _create(client, supplier="Late Supplies", needed_by_date="2026-01-10")
    ordered = _create(client, supplier="Beta Optics", items=(("Laser diode", 2),))
    _create(client, supplier="Gamma", items=(("Spectrometer", 1),))
    _order(client, late)
    _order(client, ordered)

    by_status = client.get(BASE, {"status": "ordered", "page_size": 1})
    assert by_status.status_code == 200, by_status.content
    assert len(by_status.json()["data"]) == 1
    assert {row["id"] for row in client.get(BASE, {"status": "ordered"}).json()["data"]} == {late, ordered}

    assert [row["id"] for row in client.get(BASE, {"q": "laser"}).json()["data"]] == [ordered]
    assert [row["id"] for row in client.get(BASE, {"q": f"RQN-{late:06d}"}).json()["data"]] == [late]

    overdue = client.get(BASE, {"overdue": "true"}).json()["data"]
    assert [row["id"] for row in overdue] == [late]
    assert overdue[0]["is_overdue"] is True
    assert _detail(client, late)[1]["is_overdue"] is True

    summary = client.get(f"{BASE}/summary").json()["data"]
    assert summary["total_count"] == 3
    counts = {row["status"]["value"]: row["count"] for row in summary["status_counts"]}
    assert counts["ordered"] == 2 and counts["draft"] == 1 and counts["returned"] == 0
    assert summary["overdue_count"] == 1
    assert summary["awaiting_delivery_count"] == 2
    assert summary["supplier_count"] == 3
    assert summary["line_count"] == 3
    assert summary["estimated_totals"] == [{"amount": "60.00", "currency": "EUR"}]
    assert client.get(f"{BASE}/summary", {"q": "beta"}).json()["data"]["total_count"] == 1


def test_register_filters_by_request_and_needed_by_day_ranges(client):
    early = _create(client, supplier="Early", request_date="2026-10-05", needed_by_date="2026-11-30")
    mid = _create(client, supplier="Mid", request_date="2026-11-01", needed_by_date="2026-12-15")
    undated = _create(client, supplier="Undated", request_date="2026-11-20")

    def ids(**params):
        response = client.get(BASE, params)
        assert response.status_code == 200, response.content
        return {row["id"] for row in response.json()["data"]}

    # Half-open windows (QRY-5): _gte is the first day kept, _lt the first day left out.
    assert ids(request_date_gte="2026-11-01") == {mid, undated}
    assert ids(request_date_lt="2026-11-02") == {early, mid}
    assert ids(request_date_gte="2026-11-01", request_date_lt="2026-11-02") == {mid}
    assert ids(request_date_lt="2026-11-01") == {early}  # the end day itself is left out
    # A requisition without a needed-by date is outside any needed-by window.
    assert ids(needed_by_date_gte="2026-11-30") == {early, mid}
    assert ids(needed_by_date_lt="2026-12-15") == {early}
    assert ids(request_date_gte="2026-11-01", needed_by_date_gte="2026-12-01") == {mid}
    # The window combines with the other filters, and the count covers every page.
    paged = client.get(BASE, {"request_date_gte": "2026-10-01", "q": "mid", "page_size": 1})
    assert paged.json()["meta"]["pagination"]["count"] == 1


@pytest.mark.parametrize(
    "url, params, field",
    [
        (BASE, {"needed_by_date_gte": "2026-12-02", "needed_by_date_lt": "2026-12-01"}, "needed_by_date_lt"),
        (BASE, {"needed_by_date_gte": "2026-12-02", "needed_by_date_lt": "2026-12-02"}, "needed_by_date_lt"),
        (BASE, {"request_date_gte": "2026-12-02", "request_date_lt": "2026-12-02"}, "request_date_lt"),
        (BASE, {"request_date_gte": "yesterday"}, "request_date_gte"),
        (BASE, {"request_date_gte": "2026-12-01T00:00:00Z"}, "request_date_gte"),  # a date column takes days
        (BASE, {"needed_by_date_lt": ""}, "needed_by_date_lt"),
        (BASE, {"request_date_gte": ""}, "request_date_gte"),
        (
            OUTSTANDING,
            {"needed_by_date_gte": "2026-12-02", "needed_by_date_lt": "2026-12-01"},
            "needed_by_date_lt",
        ),
        (OUTSTANDING, {"needed_by_date_gte": ""}, "needed_by_date_gte"),
    ],
)
def test_registers_reject_bad_day_windows(client, url, params, field):
    response = client.get(url, params)
    assert response.status_code == 400, response.content
    assert field in response.content.decode()


def test_outstanding_lines_filter_by_needed_by_day_range(client):
    soon = _create(client, items=(("Probe", 2),), needed_by_date="2026-12-01")
    later = _create(client, items=(("Cable", 1),), needed_by_date="2026-12-20")
    undated = _create(client, items=(("Fuse", 1),))
    for requisition_id in (soon, later, undated):
        _order(client, requisition_id)

    def requisitions(**params):
        response = client.get("/api/labs/requisition-lines/outstanding", params)
        assert response.status_code == 200, response.content
        return [row["requisition"]["id"] for row in response.json()["data"]]

    assert requisitions(needed_by_date_gte="2026-12-01", needed_by_date_lt="2026-12-02") == [soon]
    assert requisitions(needed_by_date_gte="2026-12-02") == [later]
    assert requisitions(needed_by_date_lt="2027-01-01") == [soon, later]
    assert requisitions(needed_by_date_lt="2026-12-20") == [soon]  # the end day itself is left out


@pytest.mark.parametrize(
    "url, old_name",
    [
        (BASE, "request_date_after"),
        (BASE, "request_date_before"),
        (BASE, "needed_by_date_after"),
        (BASE, "needed_by_date_before"),
        (OUTSTANDING, "needed_by_date_after"),
        (OUTSTANDING, "needed_by_date_before"),
    ],
)
def test_removed_day_window_names_are_unknown_parameters(client, url, old_name):
    response = client.get(url, {old_name: "2026-12-01"})
    assert response.status_code == 400, response.content
    error = response.json()["error"]
    assert error["code"] == "invalid_query"
    assert [detail["field"] for detail in error["details"]] == [old_name]


def test_outstanding_lines_list_what_is_still_expected(client):
    requisition_id = _create(client, items=(("Probe", 4), ("Cable", 1)), needed_by_date="2026-02-01")
    _order(client, requisition_id)
    probe, cable = (item["id"] for item in _items(client, requisition_id))
    assert _receive(client, requisition_id, {probe: 1, cable: 1}).status_code == 201

    response = client.get("/api/labs/requisition-lines/outstanding")
    assert response.status_code == 200, response.content
    rows = response.json()["data"]
    assert [row["id"] for row in rows] == [probe]
    row = rows[0]
    assert row["quantity_outstanding"] == 3 and row["quantity_accepted"] == 1
    assert row["requisition"]["id"] == requisition_id
    assert row["requisition_etag"] == _detail(client, requisition_id)[0]
    assert row["days_late"] > 0
    assert client.get("/api/labs/requisition-lines/outstanding", {"q": "nothing-like-this"}).json()["data"] == []


# --- Close the remaining quantity ---------------------------------------------------------------------------


def _notice(client, requisition_id, name="notice.pdf") -> int:
    return _upload(client, requisition_id, document_type="supplier_notice", name=name)


def test_close_remaining_settles_a_short_delivery_and_a_void_reopens_it(client):
    requisition_id = _create(client, items=(("Probe", 4),))
    _order(client, requisition_id)
    (probe,) = (item["id"] for item in _items(client, requisition_id))
    notice = _notice(client, requisition_id)
    close = {"reason": "Last unit back-ordered for a year", "reason_code": "short_delivery", "document_ids": [notice]}

    nothing = _post(client, requisition_id, "close-remaining", close)
    assert nothing.status_code == 409, nothing.content  # nothing received and every line closed: cancel instead

    receipt = _receive(client, requisition_id, {probe: 3}).json()["data"]
    assert _detail(client, requisition_id)[1]["can_close_remaining"] is True
    assert _post(client, requisition_id, "close-remaining", {**close, "reason": "x"}).status_code == 422
    # The supplier's or company's document is required, and a delivery proof is not one.
    assert _post(client, requisition_id, "close-remaining", {**close, "document_ids": []}).status_code == 422
    delivery_note = _upload(client, requisition_id, name="dn.pdf")
    wrong = _post(client, requisition_id, "close-remaining", {**close, "document_ids": [delivery_note]})
    assert wrong.status_code == 422, wrong.content
    assert _post(client, requisition_id, "close-remaining", {**close, "reason_code": "nope"}).status_code == 422

    closed = _post(client, requisition_id, "close-remaining", close)
    assert closed.status_code == 200, closed.content
    data = closed.json()["data"]
    assert data["status"]["value"] == "received"
    assert data["receiving"]["closed_quantity"] == 1 and data["receiving"]["outstanding_quantity"] == 0
    line = _items(client, requisition_id)[0]
    assert (line["quantity_closed"], line["close_reason"]["value"]) == (1, "short_delivery")
    event = RequisitionAuditEvent.objects.get(requisition_id=requisition_id, action="close")
    assert event.after[f"item:{probe}"]["close_reason"] == "short_delivery"
    assert [document["id"] for document in event.after["documents"]] == [notice]

    voided = _void(client, requisition_id, receipt["id"], "Counted the wrong box")
    assert voided.status_code == 200, voided.content
    again = _detail(client, requisition_id)[1]
    assert again["status"]["value"] == "ordered"
    assert again["receiving"]["outstanding_quantity"] == 3


def test_one_line_closes_before_anything_arrives_with_its_reason(client):
    requisition_id = _create(client, items=(("Probe", 2), ("Rare lens", 1)))
    _order(client, requisition_id)
    probe, lens = (item["id"] for item in _items(client, requisition_id))
    payload = {
        "reason": "Vendor letter: lens out of stock",
        "reason_code": "out_of_stock",
        "item_ids": [lens],
        "document_ids": [_notice(client, requisition_id)],
    }

    closed = _post(client, requisition_id, "close-remaining", payload)

    assert closed.status_code == 200, closed.content
    assert closed.json()["data"]["status"]["value"] == "ordered"  # the probe is still expected
    lines = {line["id"]: line for line in _items(client, requisition_id)}
    assert (lines[lens]["quantity_outstanding"], lines[lens]["close_reason"]["value"]) == (0, "out_of_stock")
    assert (lines[probe]["quantity_outstanding"], lines[probe]["close_reason"]) == (2, None)
    # Closing the last open line of a requisition that received nothing is a cancellation, not a closure.
    last = _post(client, requisition_id, "close-remaining", {**payload, "item_ids": [probe]})
    assert last.status_code == 409, last.content


def _replace(client, requisition_id, item_id, payload, *, etag=None):
    etag = etag or _detail(client, requisition_id)[0]
    return client.post(
        f"{BASE}/{requisition_id}/items/{item_id}/actions/replace", payload, format="json", HTTP_IF_MATCH=etag
    )


def test_a_line_that_cannot_be_supplied_is_replaced_and_linked(client):
    requisition_id = _create(client, items=(("Probe", 3),))
    _order(client, requisition_id)
    (probe,) = (item["id"] for item in _items(client, requisition_id))
    _receive(client, requisition_id, {probe: 1})
    payload = {
        "reason_code": "discontinued",
        "reason": "Vendor notice: model P1 discontinued, P2 offered",
        "replacement": {
            "description": "Probe P2",
            "quantity": 2,
            "purpose": "Course kit",
            "unit_price": {"amount": "12.00", "currency": "EUR"},
        },
        "document_ids": [_notice(client, requisition_id)],
    }
    assert _replace(client, requisition_id, probe, {**payload, "document_ids": []}).status_code == 422
    assert _replace(client, requisition_id, probe, {**payload, "reason_code": "short_delivery"}).status_code == 422
    no_purpose = {**payload, "replacement": {**payload["replacement"], "purpose": None}}
    assert _replace(client, requisition_id, probe, no_purpose).status_code == 422

    replaced = _replace(client, requisition_id, probe, payload)

    assert replaced.status_code == 200, replaced.content
    data = replaced.json()["data"]
    assert data["amendment_number"] == 1 and data["status"]["value"] == "ordered"
    assert data["receiving"]["outstanding_quantity"] == 2
    lines = {line["description"]: line for line in _items(client, requisition_id)}
    original, new = lines["Probe"], lines["Probe P2"]
    assert (original["quantity_accepted"], original["quantity_closed"], original["close_reason"]["value"]) == (
        1,
        2,
        "discontinued",
    )
    assert original["replaced_by"] == [new["id"]] and new["replaces_id"] == probe
    assert new["replaced_by"] == [] and original["replaces_id"] is None
    event = RequisitionAuditEvent.objects.get(requisition_id=requisition_id, action="replace")
    assert event.after[f"item:{probe}"]["replaced_by"] == new["id"]
    assert event.after[f"item:{new['id']}"]["replaces"] == probe
    # Nothing left to replace on the original; another requisition's line is not found; stale ETag is refused.
    assert _replace(client, requisition_id, probe, payload).status_code == 409
    other = _create(client)
    _order(client, other)
    assert _replace(client, requisition_id, _items(client, other)[0]["id"], payload).status_code == 404
    stale = _replace(client, requisition_id, new["id"], payload, etag='"stale"')
    assert stale.status_code in (409, 412)


# --- Release an allocation ----------------------------------------------------------------------------------


def test_released_allocation_is_audited_and_unblocks_the_void(client, admin):
    requisition_id = _create(client, items=(("Bench", 1),))
    _order(client, requisition_id)
    (item_id,) = (item["id"] for item in _items(client, requisition_id))
    receipt = _receive(client, requisition_id, {item_id: 1}).json()["data"]
    bench = Bench.objects.create(name="Bench R", sku="BENCH-R", creator=admin)
    allocation = client.post(
        f"/api/labs/requisition-items/{item_id}/resources",
        {
            "resource_kind": "bench",
            "resource_id": bench.pk,
            "acquisition_price": {"amount": "5.00", "currency": "EUR"},
        },
        format="json",
    )
    assert allocation.status_code == 201, allocation.content
    allocation_id = allocation.json()["data"]["id"]
    release_url = f"/api/labs/requisition-items/{item_id}/resources/{allocation_id}/actions/release"

    correction = _correction(client, requisition_id)
    assert client.post(release_url, {"reason": "no", "document_ids": [correction]}, format="json").status_code in (
        400,
        422,
    )
    unproven = client.post(release_url, {"reason": "Registered against the wrong line"}, format="json")
    assert unproven.status_code == 422, unproven.content
    delivery_note = _upload(client, requisition_id, name="wrong-kind.pdf")
    wrong_kind = client.post(
        release_url, {"reason": "Registered against the wrong line", "document_ids": [delivery_note]}, format="json"
    )
    assert wrong_kind.status_code == 422, wrong_kind.content
    released = client.post(
        release_url, {"reason": "Registered against the wrong line", "document_ids": [correction]}, format="json"
    )
    assert released.status_code == 204, released.content
    event = RequisitionAuditEvent.objects.get(requisition_id=requisition_id, action="release")
    assert event.before["resource_id"] == bench.pk
    assert event.after["removed"] is True and [row["id"] for row in event.after["documents"]] == [correction]
    again = client.post(release_url, {"reason": "Registered twice", "document_ids": [correction]}, format="json")
    assert again.status_code == 404

    voided = _void(client, requisition_id, receipt["id"], "Wrong receipt")
    assert voided.status_code == 200, voided.content


# --- One delivery, several requisitions --------------------------------------------------------------------


def _delivery_part(client, requisition_id, quantity, *, etag=None):
    item_id = _items(client, requisition_id)[0]["id"]
    return {
        "requisition_id": requisition_id,
        "if_match": etag or _detail(client, requisition_id)[0],
        "lines": [{"item_id": item_id, "quantity_accepted": quantity}],
    }


DELIVERY_URL = "/api/labs/goods-receipts/actions/record-delivery"


def _deliver(client, parts, *, proof=PDF + b"shared delivery note\n", document_type="delivery_note", delivery=None):
    """One multipart call: the delivery as JSON text and its proof of delivery, sent once."""
    header = {"received_at": timezone.now().isoformat(), "delivery_note_number": "DN-900", "carrier": "DHL"}
    return client.post(
        DELIVERY_URL,
        {
            "delivery": delivery if delivery is not None else json.dumps({**header, "parts": parts}),
            "file": SimpleUploadedFile("delivery-note.pdf", proof, content_type="application/pdf"),
            "document_type": document_type,
        },
        format="multipart",
    )


def _stored_files(tmp_path):
    return sorted(path.name for path in tmp_path.rglob("*") if path.is_file())


def test_one_delivery_records_a_receipt_on_each_requisition_atomically(client, tmp_path):
    first = _create(client, items=(("Probe", 2),))
    second = _create(client, items=(("Cable", 5),))
    _order(client, first)
    _order(client, second)
    files_before = _stored_files(tmp_path)

    stale = _deliver(client, [_delivery_part(client, first, 2), _delivery_part(client, second, 5, etag='"stale"')])
    assert stale.status_code == 412, stale.content
    assert f"RQN-{second:06d}" in stale.json()["error"]["message"]
    # All or nothing, evidence included: no receipt, no document and no stored file is left behind.
    assert not GoodsReceipt.objects.filter(requisition_id__in=[first, second]).exists()
    assert (
        not RequisitionDocument.objects.filter(requisition_id__in=[first, second])
        .exclude(document_type="purchase_order")
        .exists()
    )
    assert _stored_files(tmp_path) == files_before

    recorded = _deliver(client, [_delivery_part(client, first, 2), _delivery_part(client, second, 3)])
    assert recorded.status_code == 201, recorded.content
    receipts = recorded.json()["data"]
    assert [receipt["requisition"]["id"] for receipt in receipts] == [first, second]
    assert all(receipt["delivery_note_number"] == "DN-900" for receipt in receipts)
    assert f"RQN-{first:06d}" in receipts[0]["notes"]
    assert _detail(client, first)[1]["status"]["value"] == "received"
    assert _detail(client, second)[1]["receiving"]["outstanding_quantity"] == 2
    # The proof was sent once and filed on each requisition, linked to that requisition's receipt.
    for requisition_id, receipt in zip((first, second), receipts, strict=True):
        (proof,) = RequisitionDocument.objects.filter(requisition_id=requisition_id).exclude(
            document_type="purchase_order"
        )
        assert proof.receipt_id == receipt["id"]
        assert proof.document_type == "delivery_note" and proof.reference_number == "DN-900"

    duplicate = _deliver(client, [_delivery_part(client, second, 1), _delivery_part(client, second, 1)])
    assert duplicate.status_code == 422, duplicate.content


def test_a_delivery_reuses_a_proof_left_by_an_earlier_attempt_and_checks_its_input(client):
    requisition_id = _create(client, items=(("Probe", 4),))
    _order(client, requisition_id)
    proof = PDF + b"left behind\n"
    left = _upload(client, requisition_id, name="dn.pdf", content=proof)

    recorded = _deliver(client, [_delivery_part(client, requisition_id, 1)], proof=proof)
    assert recorded.status_code == 201, recorded.content
    delivered = RequisitionDocument.objects.filter(requisition_id=requisition_id).exclude(
        document_type="purchase_order"
    )
    assert list(delivered.values_list("pk", flat=True)) == [left]

    # A file already used by a receipt is a second delivery with the same note: refused, as an upload would be.
    again = _deliver(client, [_delivery_part(client, requisition_id, 1)], proof=proof)
    assert again.status_code == 409, again.content
    wrong_type = _deliver(client, [_delivery_part(client, requisition_id, 1)], document_type="quotation")
    assert wrong_type.status_code == 422, wrong_type.content
    not_json = _deliver(client, [], delivery="{not json")
    assert not_json.status_code == 422, not_json.content
    no_parts = _deliver(client, [])
    assert no_parts.status_code == 422, no_parts.content
    assert GoodsReceipt.objects.filter(requisition_id=requisition_id).count() == 1


# --- Loan return --------------------------------------------------------------------------------------------


def _received_loan(client, admin):
    requisition_id = _create(client, items=(("Thermal camera", 1),), channel="loan", loan_return_date="2026-01-31")
    _upload(client, requisition_id, document_type="loan_agreement", name="agreement.pdf")
    assert _change(client, requisition_id, "ordered").status_code == 200
    (item_id,) = (item["id"] for item in _items(client, requisition_id))
    assert _receive(client, requisition_id, {item_id: 1}).status_code == 201
    return requisition_id, item_id


def test_loan_return_needs_the_return_record_and_no_registered_resources(client, admin):
    requisition_id, item_id = _received_loan(client, admin)
    data = _detail(client, requisition_id)[1]
    assert data["can_record_return"] is True
    assert data["is_overdue"] is True  # kept past its return date

    bench = Bench.objects.create(name="Loan bench", sku="LOAN-B", creator=admin)
    allocation = client.post(
        f"/api/labs/requisition-items/{item_id}/resources",
        {
            "resource_kind": "bench",
            "resource_id": bench.pk,
            "acquisition_price": {"amount": "0.00", "currency": "EUR"},
        },
        format="json",
    ).json()["data"]
    photo = _upload(client, requisition_id, document_type="photo", name="photo.pdf")
    payload = {"returned_at": timezone.now().isoformat(), "document_ids": [photo]}
    assert _post(client, requisition_id, "record-return", payload).status_code == 409  # resource still registered

    client.post(
        f"/api/labs/requisition-items/{item_id}/resources/{allocation['id']}/actions/release",
        {"reason": "Equipment goes back to the lender", "document_ids": [_correction(client, requisition_id)]},
        format="json",
    )
    no_record = _post(client, requisition_id, "record-return", payload)
    assert no_record.status_code == 422, no_record.content
    assert no_record.json()["error"]["code"] == "requisition_evidence_required"

    record = _upload(client, requisition_id, document_type="return_record", name="handback.pdf")
    returned = _post(client, requisition_id, "record-return", {**payload, "document_ids": [record]})
    assert returned.status_code == 200, returned.content
    data = returned.json()["data"]
    assert data["status"] == {"value": "returned", "label": "Returned to lender"}
    assert data["returned_at"] is not None and data["is_overdue"] is False
    receipt_id = GoodsReceipt.objects.get(requisition_id=requisition_id).pk
    blocked = _void(client, requisition_id, receipt_id, "Too late now")
    assert blocked.status_code == 409


def test_only_loans_are_returned(client):
    requisition_id = _create(client, items=(("Probe", 1),))
    _order(client, requisition_id)
    (item_id,) = (item["id"] for item in _items(client, requisition_id))
    _receive(client, requisition_id, {item_id: 1})
    record = _upload(client, requisition_id, document_type="return_record", name="r.pdf")
    response = _post(
        client, requisition_id, "record-return", {"returned_at": timezone.now().isoformat(), "document_ids": [record]}
    )
    assert response.status_code == 409


# --- Order amendment ----------------------------------------------------------------------------------------


def test_amendment_changes_quantities_adds_lines_and_recomputes_receiving(client):
    requisition_id = _create(client, items=(("Probe", 2),))
    _order(client, requisition_id)
    (probe,) = (item["id"] for item in _items(client, requisition_id))
    _receive(client, requisition_id, {probe: 2})
    assert _detail(client, requisition_id)[1]["status"]["value"] == "received"

    change_order = _upload(client, requisition_id, document_type="order_amendment", name="co3.pdf")
    too_low = _post(
        client,
        requisition_id,
        "amend-order",
        {"reason": "Vendor short", "lines": [{"item_id": probe, "quantity": 1}], "document_ids": [change_order]},
    )
    assert too_low.status_code == 409, too_low.content
    empty = _post(client, requisition_id, "amend-order", {"reason": "Nothing at all", "document_ids": [change_order]})
    assert empty.status_code == 422
    unproven = _post(
        client, requisition_id, "amend-order", {"reason": "No paper", "lines": [{"item_id": probe, "quantity": 4}]}
    )
    assert unproven.status_code == 422, unproven.content

    amended = _post(
        client,
        requisition_id,
        "amend-order",
        {
            "reason": "Change order CO-3: two more probes and a case",
            "lines": [{"item_id": probe, "quantity": 4}],
            "new_lines": [
                {
                    "description": "Carry case",
                    "quantity": 1,
                    "purpose": "Transport",
                    "unit_price": {"amount": "25.00", "currency": "EUR"},
                }
            ],
            "document_ids": [change_order],
        },
    )
    assert amended.status_code == 200, amended.content
    data = amended.json()["data"]
    assert data["amendment_number"] == 1
    assert data["status"]["value"] == "ordered"
    assert data["receiving"]["outstanding_quantity"] == 3
    assert {item["description"]: item["quantity"] for item in _items(client, requisition_id)} == {
        "Probe": 4,
        "Carry case": 1,
    }
    event = RequisitionAuditEvent.objects.get(requisition_id=requisition_id, action="amend")
    assert event.reason.startswith("Change order CO-3")

    draft = _create(client)
    assert _post(client, draft, "amend-order", {"reason": "Not yet", "document_ids": [1]}).status_code == 409


# --- Approval -----------------------------------------------------------------------------------------------


@pytest.fixture
def owner():
    return grant_labs_role(User.objects.create_user(username="rq-owner", display_name="Owner"), "coord")


@pytest.fixture
def approver():
    return grant_labs_role(User.objects.create_user(username="rq-approver", display_name="Approver"), "admin")


def test_approval_is_required_when_configured_and_enforces_segregation_of_duties(settings, owner, approver, admin):
    settings.PROCUREMENT_APPROVAL_REQUIRED = True
    owner_client, approver_client = _client(owner), _client(approver)
    requisition_id = _create(owner_client)

    blocked = _change(owner_client, requisition_id, "submitted")
    assert blocked.status_code == 409, blocked.content
    data = _detail(owner_client, requisition_id)[1]
    assert data["approval"]["status"]["value"] == "not_requested"
    assert data["approval"]["is_required"] is True and data["approval"]["can_request"] is True

    requested = _post(
        owner_client,
        requisition_id,
        "request-approval",
        {"note": "Needed for the January course", "approver_ids": [approver.pk]},
    )
    assert requested.status_code == 200, requested.content
    assert requested.json()["data"]["approval"]["status"]["value"] == "pending"
    assert Notification.objects.filter(target_user=approver, message__contains="approval requested").exists()
    assert not Notification.objects.filter(target_user=owner).exists()

    # The owner cannot approve their own request, and an invited editor cannot approve either.
    assert _post(owner_client, requisition_id, "approve", {}).status_code == 403
    admin_client = _client(admin)
    invited = owner_client.put(f"{BASE}/{requisition_id}/collaborators/{admin.pk}", {"role": "editor"}, format="json")
    assert invited.status_code in (200, 201), invited.content
    assert Notification.objects.filter(target_user=admin, message__contains="invited as editor").exists()
    assert _post(admin_client, requisition_id, "approve", {}).status_code == 403
    assert _detail(approver_client, requisition_id)[1]["approval"]["can_decide"] is True

    assert _post(approver_client, requisition_id, "reject", {"reason": ""}).status_code == 422
    approved = _post(approver_client, requisition_id, "approve", {})
    assert approved.status_code == 200, approved.content
    assert approved.json()["data"]["approval"]["status"]["value"] == "approved"
    assert Notification.objects.filter(target_user=owner, message__contains="approved").exists()

    # Editing the draft makes the approval stale; it must be requested again.
    etag, _ = _detail(owner_client, requisition_id)
    patched = owner_client.patch(
        f"{BASE}/{requisition_id}/draft", {"notes": "One more detail"}, format="json", HTTP_IF_MATCH=etag
    )
    assert patched.status_code == 200, patched.content
    assert _detail(owner_client, requisition_id)[1]["approval"]["status"]["value"] == "stale"
    assert _change(owner_client, requisition_id, "submitted").status_code == 409

    assert _post(owner_client, requisition_id, "request-approval", {"approver_ids": [approver.pk]}).status_code == 200
    assert _post(approver_client, requisition_id, "approve", {}).status_code == 200
    sent = _change(owner_client, requisition_id, "submitted")
    assert sent.status_code == 200, sent.content
    assert sent.json()["data"]["approval"]["status"]["value"] == "approved"
    assert RequisitionAuditEvent.objects.filter(requisition_id=requisition_id, action="approval").count() == 4


def test_approval_names_the_requester_the_approvers_and_who_decided(owner, approver, admin):
    owner_client = _client(owner)
    requisition_id = _create(owner_client)
    owner_ref = {"id": owner.pk, "username": "rq-owner", "display_name": "Owner"}
    approver_ref = {"id": approver.pk, "username": "rq-approver", "display_name": "Approver"}

    not_requested = _detail(owner_client, requisition_id)[1]["approval"]
    assert (not_requested["requested_by"], not_requested["approvers"], not_requested["decided_by"]) == (None, [], None)

    asked = [approver.pk, admin.pk]
    requested = _post(owner_client, requisition_id, "request-approval", {"approver_ids": asked})
    assert requested.status_code == 200, requested.content
    pending = requested.json()["data"]["approval"]
    assert pending["requested_by"] == owner_ref
    assert {person["username"] for person in pending["approvers"]} == {"rq-approver", admin.username}
    assert approver_ref in pending["approvers"]
    assert pending["decided_by"] is None

    approved = _post(_client(approver), requisition_id, "approve", {})
    assert approved.status_code == 200, approved.content
    assert approved.json()["data"]["approval"]["decided_by"] == approver_ref


def test_approval_is_optional_by_default_and_a_pending_request_is_withdrawn_on_commit(owner, approver):
    owner_client = _client(owner)
    requisition_id = _create(owner_client)
    assert _post(owner_client, requisition_id, "request-approval", {"approver_ids": [approver.pk]}).status_code == 200

    sent = _change(owner_client, requisition_id, "submitted")
    assert sent.status_code == 200, sent.content
    assert sent.json()["data"]["approval"]["status"]["value"] == "not_requested"
    assert _post(_client(approver), requisition_id, "approve", {}).status_code == 409


def test_only_the_chosen_approvers_are_asked_and_may_decide(owner, approver, admin):
    owner_client = _client(owner)
    other = grant_labs_role(User.objects.create_user(username="rq-other", display_name="Other Approver"), "admin")
    viewer = grant_labs_role(User.objects.create_user(username="rq-viewer", display_name="Viewer"), "coord")
    requisition_id = _create(owner_client)
    invited = owner_client.put(f"{BASE}/{requisition_id}/collaborators/{admin.pk}", {"role": "editor"}, format="json")
    assert invited.status_code in (200, 201), invited.content
    shared = owner_client.put(f"{BASE}/{requisition_id}/collaborators/{viewer.pk}", {"role": "viewer"}, format="json")
    assert shared.status_code in (200, 201), shared.content

    # Candidates: approval holders who neither own nor edit the draft; only draft editors may list them.
    listed = owner_client.get(f"{BASE}/{requisition_id}/approver-candidates")
    assert listed.status_code == 200, listed.content
    assert {row["id"] for row in listed.json()["data"]} == {approver.pk, other.pk}
    # Searching for part of an email finds nobody; the name still finds them (audit E-01).
    User.objects.filter(pk=other.pk).update(email="zq-private-mailbox@example.org")
    search = f"{BASE}/{requisition_id}/approver-candidates"
    assert owner_client.get(search, {"q": "private-mailbox"}).json()["data"] == []
    assert [row["id"] for row in owner_client.get(search, {"q": "Other Approver"}).json()["data"]] == [other.pk]
    assert _client(viewer).get(f"{BASE}/{requisition_id}/approver-candidates").status_code == 403

    # An approver must be chosen, and must be eligible (the editor admin is not).
    assert _post(owner_client, requisition_id, "request-approval", {}).status_code == 422
    rejected = _post(owner_client, requisition_id, "request-approval", {"approver_ids": [admin.pk]})
    assert rejected.status_code == 422, rejected.content
    assert rejected.json()["error"]["code"] == "requisition_approver_rejected"

    requested = _post(owner_client, requisition_id, "request-approval", {"approver_ids": [approver.pk]})
    assert requested.status_code == 200, requested.content
    assert [p["id"] for p in requested.json()["data"]["approval"]["approvers"]] == [approver.pk]
    assert Notification.objects.filter(target_user=approver, message__contains="approval requested").exists()
    assert not Notification.objects.filter(target_user=other, message__contains="approval requested").exists()
    assert _detail(_client(other), requisition_id)[1]["approval"]["can_decide"] is False
    assert _post(_client(other), requisition_id, "approve", {}).status_code == 403

    # Asking again replaces the pending request: now only the other approver may decide.
    again = _post(owner_client, requisition_id, "request-approval", {"approver_ids": [other.pk]})
    assert again.status_code == 200, again.content
    assert RequisitionApproval.objects.filter(requisition_id=requisition_id, decision="withdrawn").count() == 1
    assert _post(_client(approver), requisition_id, "approve", {}).status_code == 403
    approved = _post(_client(other), requisition_id, "approve", {})
    assert approved.status_code == 200, approved.content

    # The decision reaches everyone on the requisition, not only the requester.
    for person in (owner, admin, viewer):
        assert Notification.objects.filter(target_user=person, message__contains="approved").exists(), person
    assert not Notification.objects.filter(target_user=other, message__contains="approved").exists()


# --- Notifications ------------------------------------------------------------------------------------------


def test_followers_hear_about_deliveries_and_returns_but_not_their_own_actions(client, owner, admin):
    owner_client = _client(owner)
    requisition_id = _create(owner_client, items=(("Probe", 2),))
    _order(owner_client, requisition_id)
    # The admin acts for the company here, so the owner shares the requisition with them as an editor.
    _share(owner_client, requisition_id, admin, "editor")
    (item_id,) = (item["id"] for item in _items(client, requisition_id))

    assert _receive(client, requisition_id, {item_id: 1}).status_code == 201
    received = Notification.objects.get(target_user=owner, message__contains="goods received")
    assert received.action_path == f"/requisitions?open={requisition_id}"
    # Only the invitation reaches the admin: their own delivery does not notify them.
    assert not Notification.objects.filter(target_user=admin).exclude(message__contains="invited as").exists()

    cancel_from = _create(owner_client)
    _share(owner_client, cancel_from, admin, "editor")
    assert _change(owner_client, cancel_from, "submitted").status_code == 200
    returned = _change(
        client,
        cancel_from,
        "draft",
        reason="Please add the vendor quotation",
        document_ids=[_correction(client, cancel_from)],
    )
    assert returned.status_code == 200, returned.content
    assert Notification.objects.filter(target_user=owner, message__contains="returned to draft").exists()
    assert Notification.objects.get(target_user=owner, message__contains="returned to draft").expiry_date > (
        timezone.now() + timedelta(days=7)
    )


def test_no_path_grows_a_requisition_past_the_line_limit(client, monkeypatch):
    from core.labs.features.procurement.application import commands

    monkeypatch.setattr(commands, "MAX_REQUISITION_LINES", 2)
    requisition_id = _create(client, items=(("Probe", 1), ("Lens", 1)))
    added = client.post(
        f"{BASE}/{requisition_id}/items/draft",
        {"description": "Third", "quantity": 1, "purpose": "Lab", "unit_price": {"amount": "1.00", "currency": "EUR"}},
        format="json",
    )
    assert added.status_code == 422, added.content
    _order(client, requisition_id)
    probe = _items(client, requisition_id)[0]["id"]
    line = {
        "description": "Probe P2",
        "quantity": 1,
        "purpose": "Lab",
        "unit_price": {"amount": "1.00", "currency": "EUR"},
    }
    notice = _notice(client, requisition_id)
    replaced = _replace(
        client,
        requisition_id,
        probe,
        {"reason_code": "out_of_stock", "reason": "Vendor notice", "replacement": line, "document_ids": [notice]},
    )
    assert replaced.status_code == 422, replaced.content
    amended = _post(
        client,
        requisition_id,
        "amend-order",
        {"reason": "Change order", "new_lines": [line], "document_ids": [notice]},
    )
    assert amended.status_code == 422, amended.content
    assert len(_items(client, requisition_id)) == 2


def test_duplicate_starts_a_new_draft_from_the_lines_as_they_stand(client, owner):
    requisition_id = _create(client, items=(("Probe", 3), ("Lens", 1)), supplier="Acme")
    _order(client, requisition_id)
    probe = _items(client, requisition_id)[0]["id"]
    _replace(
        client,
        requisition_id,
        probe,
        {
            "reason_code": "discontinued",
            "reason": "Vendor notice: P1 discontinued",
            "replacement": {
                "description": "Probe P2",
                "quantity": 3,
                "purpose": "Course kit",
                "unit_price": {"amount": "9.50", "currency": "EUR"},
            },
            "document_ids": [_notice(client, requisition_id)],
        },
    )

    copied = client.post(f"{BASE}/{requisition_id}/actions/duplicate", {"request_date": "2026-12-20"}, format="json")

    assert copied.status_code == 201, copied.content
    new_id = copied.json()["data"]["id"]
    assert new_id != requisition_id
    detail = _detail(client, new_id)[1]
    assert detail["status"]["value"] == "draft" and detail["supplier"] == "Acme"
    assert detail["purchase_order_number"] in ("", None)
    lines = {line["description"]: line for line in _items(client, new_id)}
    assert set(lines) == {"Lens", "Probe P2"}  # the replaced line is left out
    assert lines["Probe P2"]["unit_price"]["amount"] == "9.50"
    assert all(line["quantity_closed"] == 0 and line["replaces_id"] is None for line in lines.values())
    event = RequisitionAuditEvent.objects.get(requisition_id=new_id, action="create")
    assert event.after["duplicated_from"] == requisition_id
    # Someone who cannot read the source cannot copy it.
    stranger = _client(owner)
    assert stranger.post(f"{BASE}/{requisition_id}/actions/duplicate", {}, format="json").status_code == 404


def test_requisition_events_also_send_teams_cards_without_typed_reasons(client, owner, approver, admin, teams_on):
    owner_client = _client(owner)
    requisition_id = _create(owner_client)
    requested = _post(
        owner_client,
        requisition_id,
        "request-approval",
        {"approver_ids": [approver.pk], "note": "Urgent: budget code 42"},
    )
    assert requested.status_code == 200, requested.content

    card = TeamsMessage.objects.get(event_type="procurement.approval_requested")
    assert (card.audience, card.recipient_id) == ("user", approver.pk)
    assert card.body["title"] == f"RQN-{requisition_id:06d}: approval requested"
    assert card.body["data"]["requisition"] == f"RQN-{requisition_id:06d}"
    assert card.body["data"]["supplier"] == "Acme"
    assert card.body["link"] == f"https://mango.example.com/requisitions?open={requisition_id}"
    assert "budget code 42" not in json.dumps(card.body)

    assert _post(_client(approver), requisition_id, "approve", {}).status_code == 200
    approved = TeamsMessage.objects.filter(event_type="procurement.approved")
    assert owner.pk in set(approved.values_list("recipient_id", flat=True))
    assert approver.pk not in set(approved.values_list("recipient_id", flat=True))  # never the actor
    assert approved.first().body["tone"] == "success"
