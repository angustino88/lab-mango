"""The sheet's batch endpoint and ETags echoed from compressed responses."""

import pytest

from core.labs.features.procurement.tests.test_requisition_collaboration import (
    LINE,
    ROOT,
    add_line,
    api,
    create,
    invite,
    person,
)
from core.labs.models import RequisitionAuditEvent, RequisitionItem

pytestmark = pytest.mark.django_db


@pytest.fixture
def published(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "core.labs.features.procurement.application.live.publish_requisition_event",
        lambda requisition_id, data: sent.append(data),
    )
    return sent


def apply(client, rid, body, expected=200):
    response = client.post(f"{ROOT}/{rid}/actions/apply-line-changes", body, format="json")
    assert response.status_code == expected, response.content
    return response.json()


def test_an_etag_weakened_by_gzip_still_matches_its_version():
    owner = person("gzip-owner")
    rid = create(api(owner))
    line = add_line(api(owner), rid).json()["data"]
    read = api(owner).get(f"{ROOT}/{rid}/items/{line['id']}", HTTP_ACCEPT_ENCODING="gzip")
    assert read.status_code == 200
    assert read["ETag"].startswith('W/"item-'), read["ETag"]  # GZipMiddleware weakens it

    saved = api(owner).patch(
        f"{ROOT}/{rid}/items/{line['id']}", {"quantity": 3}, format="json", HTTP_IF_MATCH=read["ETag"]
    )
    assert saved.status_code == 200, saved.content
    stale = api(owner).patch(
        f"{ROOT}/{rid}/items/{line['id']}", {"quantity": 4}, format="json", HTTP_IF_MATCH=read["ETag"]
    )
    assert stale.status_code == 412, stale.content


def test_batch_applies_fresh_lines_and_returns_conflicts_for_stale_ones(published, django_capture_on_commit_callbacks):
    owner, editor = person("batch-owner"), person("batch-editor")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    first = add_line(api(owner), rid).json()["data"]
    second = add_line(api(owner), rid).json()["data"]
    gone = add_line(api(owner), rid).json()["data"]
    # Someone else saves the second line meanwhile.
    api(owner).patch(
        f"{ROOT}/{rid}/items/{second['id']}",
        {"notes": "theirs"},
        format="json",
        HTTP_IF_MATCH=f'"item-{second["id"]}-v1"',
    )
    published.clear()

    with django_capture_on_commit_callbacks(execute=True):
        body = apply(
            api(editor),
            rid,
            {
                "updates": [
                    {
                        "item_id": first["id"],
                        "version": 1,
                        "quantity": 9,
                        "unit_price": {"amount": "1.25", "currency": "EUR"},
                    },
                    {"item_id": second["id"], "version": 1, "notes": "mine"},
                ],
                "deletes": [{"item_id": gone["id"], "version": 1}],
                "creates": [{**LINE, "description": "Pasted line"}],
            },
        )["data"]

    assert [(row["id"], row["quantity"], row["unit_price"]["amount"]) for row in body["updated"]] == [
        (first["id"], 9, "1.25")
    ]
    assert [row["description"] for row in body["created"]] == ["Pasted line"]
    assert body["deleted"] == [gone["id"]]
    assert body["conflicts"] == [
        {
            "item_id": second["id"],
            "reason": {"value": "changed", "label": "Changed by someone else"},
            "current": body["conflicts"][0]["current"],
        }
    ]
    assert body["conflicts"][0]["current"]["notes"] == "theirs"
    assert RequisitionItem.objects.get(pk=second["id"]).notes == "theirs"  # never overwritten

    changes = [data for data in published if data["type"] == "requisition.changed"]
    assert len(changes) == 1  # one message for the whole batch
    assert changes[0]["action"] == "batch"
    assert sorted(changes[0]["item_ids"]) == sorted([first["id"], gone["id"], body["created"][0]["id"]])
    assert RequisitionAuditEvent.objects.filter(requisition_id=rid).count() >= 7  # one per line, as one by one


def test_batch_rejects_invalid_values_without_keeping_anything():
    owner = person("batch-invalid")
    rid = create(api(owner))
    line = add_line(api(owner), rid).json()["data"]
    body = apply(
        api(owner),
        rid,
        {
            "updates": [{"item_id": line["id"], "version": 1, "quantity": 5}],
            "creates": [{**LINE, "description": "x" * 300}],
        },
        expected=422,
    )
    assert body["error"]["code"] == "validation_failed"
    assert RequisitionItem.objects.get(pk=line["id"]).quantity == LINE["quantity"]


def test_batch_needs_draft_access_and_bounded_input():
    owner, other = person("batch-boss"), person("batch-outsider")
    rid = create(api(owner))
    line = add_line(api(owner), rid).json()["data"]
    apply(api(other), rid, {"updates": [{"item_id": line["id"], "version": 1, "quantity": 2}]}, expected=404)
    apply(api(owner), rid, {}, expected=422)
    apply(
        api(owner),
        rid,
        {
            "updates": [
                {"item_id": line["id"], "version": 1, "quantity": 2},
                {"item_id": line["id"], "version": 1, "quantity": 3},
            ]
        },
        expected=422,
    )
    apply(api(owner), rid, {"deletes": [{"item_id": line["id"], "version": 1}] * 201}, expected=422)
