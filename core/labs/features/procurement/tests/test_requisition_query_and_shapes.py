"""Strict query parameters (audit E-21, QRY-7) and aware times on writes (E-20)."""

import pytest
from rest_framework.test import APIClient

from core.users.models import User
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db

ROOT = "/api/labs/requisitions"
BODY = {"supplier": "Acme", "request_date": "2026-12-01", "total": {"amount": "5.00", "currency": "EUR"}}


@pytest.fixture
def client():
    api = APIClient()
    api.force_authenticate(grant_labs_role(User.objects.create_user(username="query-owner"), "coord"))
    return api


def _fields(response):
    return [detail["field"] for detail in response.json()["error"]["details"]]


@pytest.mark.parametrize(
    ("path", "params"),
    [
        (ROOT, {"colour": "red"}),
        ("/api/labs/requisition-priorities", {"colour": "red"}),
        ("/api/labs/requisitions/source-people", {"q": "query", "colour": "red"}),
    ],
)
def test_an_undeclared_query_parameter_is_refused(client, path, params):
    response = client.get(path, params)
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "invalid_query" and _fields(response) == ["colour"]


def test_search_text_is_one_to_two_hundred_characters(client):
    assert client.get(ROOT, {"q": "x" * 200}).status_code == 200
    too_long = client.get(ROOT, {"q": "x" * 201})
    assert too_long.status_code == 400 and _fields(too_long) == ["q"]


def test_paging_parameters_are_accepted_on_paged_lists(client):
    response = client.get(ROOT, {"page": 1, "page_size": 5})
    assert response.status_code == 200, response.content
    assert "pagination" in response.json()["meta"]


@pytest.mark.parametrize(
    ("path", "field", "extra"),
    [
        (
            "{root}/{id}/transactions",
            "settled_at",
            {"transaction_type": "payment", "total": {"amount": "1.00", "currency": "EUR"}},
        ),
        (
            "{root}/{id}/receipts",
            "received_at",
            {"lines": [{"item_id": 1, "quantity_accepted": 1}], "document_ids": [1]},
        ),
        ("/api/labs/goods-receipts/actions/record-delivery", "received_at", {}),
        ("{root}/{id}/actions/record-return", "returned_at", {"document_ids": [1]}),
    ],
)
def test_a_time_without_an_offset_is_refused(client, path, field, extra):
    """TYP-7: a date-time without a UTC offset is a 422 naming the field, on every write that takes one (E-20)."""
    created = client.post(ROOT, BODY, format="json")
    requisition_id = created.json()["data"]["id"]
    url = path.format(root=ROOT, id=requisition_id)
    naive = client.post(
        url,
        {**extra, field: "2026-12-02T09:00:00"},
        format="multipart" if "record-delivery" in path else "json",
        HTTP_IF_MATCH=client.get(f"{ROOT}/{requisition_id}")["ETag"],
    )
    assert naive.status_code == 422, naive.content
    assert field in _fields(naive)
