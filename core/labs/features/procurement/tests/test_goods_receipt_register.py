"""Receiving Management: goods receipts across all requisitions (GET /api/labs/goods-receipts)."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from core.labs.features.procurement.tests.test_receiving_workflow import (
    BASE,
    PDF,
    _correction,
    _etag,
    _ordered_with_evidence,
    _receive,
)
from core.users.models import User
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db

REGISTER = "/api/labs/goods-receipts"


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }


@pytest.fixture
def client(admin):
    result = APIClient()
    result.force_authenticate(admin)
    return result


@pytest.fixture
def admin():
    return grant_labs_role(
        User.objects.create_user(username="receiving-admin", display_name="Receiving Admin"), "admin"
    )


def _received(client, *, quantity=1):
    requisition_id, item_id, document_id = _ordered_with_evidence(client, quantity=quantity)
    response = _receive(client, requisition_id, [{"item_id": item_id, "quantity_accepted": quantity}], [document_id])
    assert response.status_code == 201, response.content
    return requisition_id, response.json()["data"]


def _numbers(response):
    assert response.status_code == 200, response.content
    return [row["receipt_number"] for row in response.json()["data"]]


def test_register_lists_receipts_of_every_requisition_newest_first_with_their_requisition(client):
    first_id, first = _received(client)
    second_id, second = _received(client)

    response = client.get(REGISTER)

    assert _numbers(response) == [second["receipt_number"], first["receipt_number"]]
    row = response.json()["data"][0]
    assert row["receipt_number"] == f"GRN-{second_id:06d}-01"
    assert row["requisition"] == {"id": second_id, "name": f"RQN-{second_id:06d} · Acme Instruments"}
    assert response.json()["meta"]["pagination"]["count"] == 2


def test_register_filters_by_state(client):
    _, kept = _received(client)
    voided_requisition_id, voided = _received(client)
    response = client.post(
        f"{BASE}/{voided_requisition_id}/receipts/{voided['id']}/actions/void",
        {"reason": "Counted twice", "document_ids": [_correction(client, voided_requisition_id)]},
        format="json",
        HTTP_IF_MATCH=_etag(client, voided_requisition_id)[0],
    )
    assert response.status_code == 200, response.content

    assert _numbers(client.get(REGISTER, {"state": "active"})) == [kept["receipt_number"]]
    assert _numbers(client.get(REGISTER, {"state": "voided"})) == [voided["receipt_number"]]


def test_awaiting_signature_excludes_receipts_with_a_signed_record(client):
    signed_requisition_id, signed = _received(client)
    _, unsigned = _received(client)
    attach = client.post(
        f"{BASE}/{signed_requisition_id}/documents",
        {
            "file": SimpleUploadedFile("signed-copy.pdf", PDF + b"%signed-copy", content_type="application/pdf"),
            "document_type": "goods_receipt",
            "receipt_id": signed["id"],
        },
        format="multipart",
    )
    assert attach.status_code == 201, attach.content

    assert _numbers(client.get(REGISTER, {"state": "awaiting_signature"})) == [unsigned["receipt_number"]]


def test_search_matches_requisition_and_receipt_numbers_and_supplier(client):
    requisition_id, receipt = _received(client)
    _received(client)

    assert _numbers(client.get(REGISTER, {"q": f"RQN-{requisition_id:06d}"})) == [receipt["receipt_number"]]
    assert _numbers(client.get(REGISTER, {"q": receipt["receipt_number"]})) == [receipt["receipt_number"]]
    assert len(_numbers(client.get(REGISTER, {"q": "acme"}))) == 2
    assert _numbers(client.get(REGISTER, {"q": "no such supplier"})) == []


def _received_at(client, at):
    requisition_id, item_id, document_id = _ordered_with_evidence(client, quantity=1)
    response = client.post(
        f"{BASE}/{requisition_id}/receipts",
        {"received_at": at, "lines": [{"item_id": item_id, "quantity_accepted": 1}], "document_ids": [document_id]},
        format="json",
        HTTP_IF_MATCH=_etag(client, requisition_id)[0],
    )
    assert response.status_code == 201, response.content
    return response.json()["data"]


def test_register_filters_by_received_day_in_the_server_time_zone(client, settings):
    settings.TIME_ZONE = "Asia/Ho_Chi_Minh"
    late_evening = _received_at(client, "2026-12-10T23:30:00+07:00")  # 16:30 UTC, 10 Dec in Ho Chi Minh City
    next_morning = _received_at(client, "2026-12-10T17:30:00Z")  # 00:30 on 11 Dec in Ho Chi Minh City
    week_later = _received_at(client, "2026-12-17T09:00:00+07:00")

    def numbers(**params):
        return set(_numbers(client.get(REGISTER, params)))

    # Half-open window (QRY-5): _lt is the first day left out. Dates are midnight in the server time zone.
    assert numbers(received_at_gte="2026-12-10", received_at_lt="2026-12-11") == {late_evening["receipt_number"]}
    assert numbers(received_at_gte="2026-12-11") == {next_morning["receipt_number"], week_later["receipt_number"]}
    assert numbers(received_at_lt="2026-12-12") == {late_evening["receipt_number"], next_morning["receipt_number"]}
    assert numbers(received_at_gte="2026-12-12", received_at_lt="2026-12-17") == set()
    # An offset-aware datetime is an instant: 17:00Z on 10 Dec keeps only the receipt at 17:30Z.
    assert numbers(received_at_gte="2026-12-10T17:00:00Z", received_at_lt="2026-12-11T00:00:00Z") == {
        next_morning["receipt_number"]
    }
    counted = client.get(REGISTER, {"received_at_gte": "2026-12-11", "page_size": 1})
    assert counted.json()["meta"]["pagination"]["count"] == 2


def test_received_at_gte_includes_the_instant_and_received_at_lt_excludes_it(client):
    receipt = _received_at(client, "2026-12-10T17:30:00Z")["receipt_number"]

    def numbers(**params):
        return set(_numbers(client.get(REGISTER, params)))

    assert numbers(received_at_gte="2026-12-10T17:30:00Z") == {receipt}  # >=: the start bound is included
    assert numbers(received_at_lt="2026-12-10T17:30:00Z") == set()  # <: the end bound is excluded
    assert numbers(received_at_lt="2026-12-10T17:30:00.000001Z") == {receipt}


@pytest.mark.parametrize("old_name", ["received_at_after", "received_at_before"])
def test_removed_received_at_names_are_unknown_parameters(client, old_name):
    response = client.get(REGISTER, {old_name: "2026-12-10"})
    assert response.status_code == 400, response.content
    error = response.json()["error"]
    assert error["code"] == "invalid_query"
    assert [detail["field"] for detail in error["details"]] == [old_name]


@pytest.mark.parametrize(
    "params, field",
    [
        ({"received_at_gte": "2026-12-11", "received_at_lt": "2026-12-10"}, "received_at_lt"),
        ({"received_at_gte": "2026-12-11", "received_at_lt": "2026-12-11"}, "received_at_lt"),
        ({"received_at_gte": "11/12/2026"}, "received_at_gte"),
        ({"received_at_lt": "2026-12-11T09:00:00"}, "received_at_lt"),  # no offset
        ({"received_at_gte": ""}, "received_at_gte"),
    ],
)
def test_received_window_rejects_bad_bounds(client, params, field):
    response = client.get(REGISTER, params)
    assert response.status_code == 400, response.content
    assert field in response.content.decode()


def test_unknown_state_and_unknown_filters_are_rejected(client):
    assert client.get(REGISTER, {"state": "lost"}).status_code == 400
    assert client.get(REGISTER, {"colour": "red"}).status_code == 400


def test_plain_user_cannot_read_the_register(user):
    api = APIClient()
    api.force_authenticate(user)
    assert api.get(REGISTER).status_code == 403


def test_register_query_count_does_not_grow_with_receipts(client, django_assert_max_num_queries):
    for _ in range(3):
        _received(client)
    with django_assert_max_num_queries(12) as captured:
        assert len(_numbers(client.get(REGISTER))) == 3
    three = len(captured.captured_queries)
    for _ in range(3):
        _received(client)
    with django_assert_max_num_queries(three):
        assert len(_numbers(client.get(REGISTER))) == 6
