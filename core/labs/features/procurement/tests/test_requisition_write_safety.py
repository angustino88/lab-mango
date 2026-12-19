"""Write safety on procurement: retried creates replay (E-05), settlements stay within what is owed, JSON-only
bodies (E-02), and the collaborator search is limited to people who can share the requisition (E-01)."""

import uuid

import pytest
from rest_framework.test import APIClient

from core.labs.models import Requisition, RequisitionIdempotencyRecord, RequisitionTransaction
from core.users.models import User
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db

ROOT = "/api/labs/requisitions"
BODY = {"supplier": "Acme", "request_date": "2026-12-01", "total": {"amount": "5.00", "currency": "EUR"}}


def person(username, role="coord"):
    return grant_labs_role(User.objects.create_user(username=username), role)


def api(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def create(client, **headers):
    return client.post(ROOT, BODY, format="json", **headers)


def settle(client, rid, kind, amount, **headers):
    body = {
        "transaction_type": kind,
        "total": {"amount": amount, "currency": "EUR"},
        "settled_at": "2026-12-02T09:00:00+07:00",
    }
    return client.post(f"{ROOT}/{rid}/transactions", body, format="json", **headers)


class TestIdempotentCreates:
    def test_a_retried_create_replays_the_first_response(self):
        client = api(person("retry-owner"))
        key = str(uuid.uuid4())
        first = create(client, HTTP_IDEMPOTENCY_KEY=key)
        assert first.status_code == 201, first.content
        again = create(client, HTTP_IDEMPOTENCY_KEY=key)
        assert again.status_code == 201, again.content
        assert again.json() == first.json()
        assert again["Idempotency-Replayed"] == "true"
        assert again["Location"] == first["Location"]
        assert Requisition.objects.filter(supplier="Acme").count() == 1

    def test_the_same_key_with_another_body_is_refused(self):
        client = api(person("reuse-owner"))
        key = str(uuid.uuid4())
        assert create(client, HTTP_IDEMPOTENCY_KEY=key).status_code == 201
        other = client.post(ROOT, {**BODY, "supplier": "Other"}, format="json", HTTP_IDEMPOTENCY_KEY=key)
        assert other.status_code == 422, other.content
        assert other.json()["error"]["code"] == "idempotency_key_reuse"
        assert not Requisition.objects.filter(supplier="Other").exists()

    def test_keys_are_scoped_to_the_caller(self):
        key = str(uuid.uuid4())
        assert create(api(person("scope-one")), HTTP_IDEMPOTENCY_KEY=key).status_code == 201
        second = create(api(person("scope-two")), HTTP_IDEMPOTENCY_KEY=key)
        assert second.status_code == 201, second.content
        assert "Idempotency-Replayed" not in second
        assert Requisition.objects.filter(supplier="Acme").count() == 2

    def test_a_malformed_key_is_a_bad_request(self):
        response = create(api(person("bad-key")), HTTP_IDEMPOTENCY_KEY="not-a-uuid")
        assert response.status_code == 400, response.content
        assert response.json()["error"]["code"] == "invalid_idempotency_key"
        assert not Requisition.objects.exists()

    def test_without_a_key_each_create_is_new(self):
        client = api(person("no-key"))
        assert create(client).status_code == 201
        assert create(client).status_code == 201
        assert Requisition.objects.count() == 2
        assert not RequisitionIdempotencyRecord.objects.exists()

    def test_a_failed_create_is_not_stored_and_can_be_retried(self):
        client = api(person("fail-retry"))
        key = str(uuid.uuid4())
        rejected = client.post(
            ROOT, {**BODY, "total": {"amount": "-1.00", "currency": "EUR"}}, format="json", HTTP_IDEMPOTENCY_KEY=key
        )
        assert rejected.status_code in (400, 422), rejected.content
        assert not RequisitionIdempotencyRecord.objects.exists()

    def test_a_retried_payment_is_recorded_once(self):
        client = api(person("pay-retry"))
        rid = create(client).json()["data"]["id"]
        key = str(uuid.uuid4())
        assert settle(client, rid, "payment", "2.00", HTTP_IDEMPOTENCY_KEY=key).status_code == 201
        again = settle(client, rid, "payment", "2.00", HTTP_IDEMPOTENCY_KEY=key)
        assert again.status_code == 201, again.content
        assert again["Idempotency-Replayed"] == "true"
        assert RequisitionTransaction.objects.filter(requisition_id=rid).count() == 1


class TestSettlementLimits:
    def test_payments_stop_at_the_requisition_total(self):
        client = api(person("cap-owner"))
        rid = create(client).json()["data"]["id"]
        assert settle(client, rid, "payment", "3.00").status_code == 201
        assert settle(client, rid, "payment", "2.00").status_code == 201
        over = settle(client, rid, "payment", "0.01")
        assert over.status_code == 422, over.content
        error = over.json()["error"]
        assert error["code"] == "settlement_exceeds_balance"
        assert [d["code"] for d in error["details"]] == ["payment_exceeds_amount_due"]
        assert RequisitionTransaction.objects.filter(requisition_id=rid).count() == 2

    def test_refunds_stop_at_what_was_paid(self):
        client = api(person("refund-owner"))
        rid = create(client).json()["data"]["id"]
        assert settle(client, rid, "refund", "0.01").status_code == 422
        assert settle(client, rid, "payment", "4.00").status_code == 201
        over = settle(client, rid, "refund", "4.01")
        assert over.status_code == 422, over.content
        assert [d["code"] for d in over.json()["error"]["details"]] == ["refund_exceeds_amount_paid"]
        assert settle(client, rid, "refund", "4.00").status_code == 201
        # Money refunded can be paid again.
        assert settle(client, rid, "payment", "5.00").status_code == 201


class TestRequestBodies:
    def test_a_form_body_is_refused(self):
        response = api(person("form-owner")).post(ROOT, {"supplier": "Acme"})
        assert response.status_code == 415, response.content
        assert not Requisition.objects.exists()


class TestCollaboratorCandidates:
    def test_only_people_who_can_share_may_search_candidates(self):
        owner, editor = person("cand-owner"), person("cand-editor")
        rid = create(api(owner)).json()["data"]["id"]
        put = api(owner).put(f"{ROOT}/{rid}/collaborators/{editor.pk}", {"role": "editor"}, format="json")
        assert put.status_code == 200, put.content

        allowed = api(owner).get(f"{ROOT}/{rid}/collaborator-candidates")
        assert allowed.status_code == 200, allowed.content
        assert allowed["Cache-Control"] == "private, no-store"

        refused = api(editor).get(f"{ROOT}/{rid}/collaborator-candidates")
        assert refused.status_code == 403, refused.content

    def test_a_missing_requisition_is_not_found(self):
        response = api(person("cand-missing")).get(f"{ROOT}/999999/collaborator-candidates")
        assert response.status_code == 404, response.content


class TestRegisterSummaryWindows:
    def test_summary_counts_match_a_date_filtered_list(self):
        client = api(person("window-owner"))
        for day in ("2026-12-01", "2026-12-05", "2026-12-09"):
            response = client.post(ROOT, {**BODY, "request_date": day}, format="json")
            assert response.status_code == 201, response.content
        window = {"request_date_after": "2026-12-02", "request_date_before": "2026-12-09"}

        listed = client.get(ROOT, window)
        assert listed.status_code == 200, listed.content
        summary = client.get(f"{ROOT}/summary", window)
        assert summary.status_code == 200, summary.content
        assert summary.json()["data"]["total_count"] == len(listed.json()["data"]) == 1
        assert client.get(f"{ROOT}/summary").json()["data"]["total_count"] == 3

    def test_a_reversed_window_is_refused_with_a_field_code(self):
        client = api(person("window-reversed"))
        response = client.get(
            f"{ROOT}/summary", {"request_date_after": "2026-12-09", "request_date_before": "2026-12-02"}
        )
        assert response.status_code == 400, response.content
        details = response.json()["error"]["details"]
        assert {(d["field"], d["code"]) for d in details} == {("request_date_before", "invalid_range")}


class TestRegisterQueryBudget:
    def test_the_list_query_count_does_not_grow_with_rows(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        client = api(person("budget-owner"))
        create(client)

        def count():
            with CaptureQueriesContext(connection) as captured:
                assert client.get(ROOT).status_code == 200
            return len(captured)

        one = count()
        for _ in range(4):
            response = create(client)
            assert response.status_code == 201
            rid = response.json()["data"]["id"]
            line = {"description": "Trays", "quantity": 1, "unit_price": {"amount": "1.00", "currency": "EUR"}}
            assert client.post(f"{ROOT}/{rid}/items/draft", line, format="json").status_code == 201
        assert count() == one
