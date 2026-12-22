"""HTTP tests for fixes: raise, list, detail, after photo, complete, verify, reopen, cancel and visibility."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from core.labs.features.five_s_audit.tests.api.test_views import BASE, client_for, start
from core.labs.features.five_s_audit.tests.factories import make_room, make_user, photo_upload, seed_template

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded(db):
    return seed_template()


def raise_fix(client, audit, owner, **values):
    body = {
        "answer_id": audit["answers"][0]["id"],
        "title": "Label the cable drawer",
        "owner_id": owner.pk,
        "due_date": (timezone.localdate() + timedelta(days=7)).isoformat(),
        **values,
    }
    return client.post(f"{BASE}/audits/{audit['id']}/fixes", body, format="json")


def test_fix_flow_raise_after_photo_complete_verify(operator):
    owner = make_user("member", username="fixer")
    auditor = client_for(operator)
    fixer = client_for(owner)
    audit = start(auditor, make_room()).json()["data"]
    assert audit["capabilities"]["can_raise_fix"] is True

    raised = raise_fix(auditor, audit, owner)
    assert raised.status_code == 201, raised.json()
    fix = raised.json()["data"]
    assert raised["Location"].endswith(f"/api/labs/five-s/fixes/{fix['id']}")
    assert fix["status"] == {"value": "open", "label": "Open"}
    assert fix["owner"]["id"] == owner.pk
    assert fix["target"]["type"] == "room"
    assert fix["is_overdue"] is False
    assert [e["event"]["value"] for e in fix["events"]] == ["raised"]

    listed = fixer.get(f"{BASE}/fixes", {"is_mine": "true"})
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()["data"]] == [fix["id"]]
    assert listed.json()["data"][0]["capabilities"]["can_complete"] is True

    early = fixer.post(f"{BASE}/fixes/{fix['id']}/actions/complete", {}, format="json")
    assert early.status_code == 422
    assert early.json()["error"]["code"] == "after_photo_required"

    photo = fixer.post(
        f"{BASE}/audits/{audit['id']}/photos",
        {"file": photo_upload(color=(1, 200, 1)), "kind": "after", "fix_id": str(fix["id"])},
        format="multipart",
    )
    assert photo.status_code == 201, photo.json()
    assert photo.json()["data"]["fix_id"] == fix["id"]

    done = fixer.post(f"{BASE}/fixes/{fix['id']}/actions/complete", {"note": "Done"}, format="json")
    assert done.status_code == 200, done.json()
    assert done.json()["data"]["status"]["value"] == "done"
    assert len(done.json()["data"]["after_photos"]) == 1

    verified = auditor.post(f"{BASE}/fixes/{fix['id']}/actions/verify", {}, format="json")
    assert verified.status_code == 200, verified.json()
    assert verified.json()["data"]["status"]["value"] == "verified"

    reopened = auditor.post(f"{BASE}/fixes/{fix['id']}/actions/reopen", {"comment": "Fell off"}, format="json")
    assert reopened.status_code == 200
    assert reopened.json()["data"]["reopened_count"] == 1


def test_fix_errors_name_the_problem(operator):
    owner = make_user("member", username="fixer")
    client = client_for(operator)
    audit = start(client, make_room()).json()["data"]

    past = raise_fix(client, audit, owner, due_date=(timezone.localdate() - timedelta(days=1)).isoformat())
    assert past.status_code == 422
    missing_owner = raise_fix(client, audit, owner, owner_id=999999)
    assert missing_owner.status_code == 422

    fix = raise_fix(client, audit, owner).json()["data"]
    no_comment = client.post(f"{BASE}/fixes/{fix['id']}/actions/cancel", {}, format="json")
    assert no_comment.status_code in (400, 422)
    verify_open = client.post(f"{BASE}/fixes/{fix['id']}/actions/verify", {}, format="json")
    assert verify_open.status_code == 409
    assert verify_open.json()["error"]["code"] == "invalid_status_transition"

    cancelled = client.post(f"{BASE}/fixes/{fix['id']}/actions/cancel", {"comment": "Duplicate"}, format="json")
    assert cancelled.status_code == 200
    edit = client.patch(f"{BASE}/fixes/{fix['id']}", {"title": "New"}, format="json")
    assert edit.status_code == 409
    assert edit.json()["error"]["code"] == "five_s_fix_closed"


def test_strangers_do_not_see_fixes(operator):
    owner = make_user("member", username="fixer")
    stranger = make_user("member", username="stranger")
    client = client_for(operator)
    audit = start(client, make_room()).json()["data"]
    fix = raise_fix(client, audit, owner).json()["data"]

    assert client_for(stranger).get(f"{BASE}/fixes").json()["data"] == []
    assert client_for(stranger).get(f"{BASE}/fixes/{fix['id']}").status_code == 404
    assert client_for(owner).get(f"{BASE}/fixes/{fix['id']}").status_code == 200


def test_a_fix_says_whether_the_caller_may_open_its_audit(operator):
    owner = make_user("member", username="fixer")
    client = client_for(operator)
    audit = start(client, make_room()).json()["data"]
    fix = raise_fix(client, audit, owner).json()["data"]

    def may_open(caller):
        return caller.get(f"{BASE}/fixes/{fix['id']}").json()["data"]["capabilities"]["can_read_audit"]

    assert may_open(client) is True
    assert may_open(client_for(owner)) is False
    assert client_for(owner).get(f"{BASE}/audits/{audit['id']}").status_code == 404


def test_overdue_filter(operator):
    owner = make_user("member", username="fixer")
    client = client_for(operator)
    audit = start(client, make_room()).json()["data"]
    fix = raise_fix(client, audit, owner).json()["data"]
    from core.labs.models.auditing.five_s import FiveSFix

    FiveSFix.objects.filter(pk=fix["id"]).update(due_date=timezone.localdate() - timedelta(days=1))

    overdue = client.get(f"{BASE}/fixes", {"is_overdue": "true"}).json()["data"]
    assert [row["id"] for row in overdue] == [fix["id"]]
    assert overdue[0]["is_overdue"] is True


def test_fix_list_query_budget(operator, django_assert_max_num_queries):
    owner = make_user("member", username="fixer")
    client = client_for(operator)
    for index in range(3):
        audit = start(client, make_room(name=f"Room {index}")).json()["data"]
        raise_fix(client, audit, owner)
    with django_assert_max_num_queries(12):
        response = client.get(f"{BASE}/fixes")
    assert response.status_code == 200
    assert len(response.json()["data"]) == 3
