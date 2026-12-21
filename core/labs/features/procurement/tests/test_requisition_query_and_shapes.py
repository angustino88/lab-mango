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


def test_a_time_without_an_offset_is_refused(client):
    requisition = client.post(ROOT, BODY, format="json").json()["data"]
    body = {"transaction_type": "payment", "total": {"amount": "1.00", "currency": "EUR"}}
    naive = client.post(
        f"{ROOT}/{requisition['id']}/transactions", {**body, "settled_at": "2026-12-02T09:00:00"}, format="json"
    )
    assert naive.status_code in (400, 422), naive.content
    assert "settled_at" in _fields(naive)
