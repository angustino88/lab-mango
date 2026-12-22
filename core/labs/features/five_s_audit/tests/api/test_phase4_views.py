"""HTTP tests for phase 4: checklist editor, reference photos, hints on answers and Support Desk tickets."""

from __future__ import annotations

import pytest

from core.labs.features.five_s_audit.tests.api.test_views import BASE, client_for, start
from core.labs.features.five_s_audit.tests.factories import make_room, make_user, photo_upload, seed_template
from core.service_desk.tests.conftest import service_desk_setup  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded(db):
    return seed_template()


def test_checklist_editor_flow(admin, operator):
    created = client_for(admin).post(
        f"{BASE}/templates", {"code": "cleanroom", "name": "Cleanroom", "target_types": ["room"]}, format="json"
    )
    assert created.status_code == 201, created.json()
    template = created.json()["data"]
    assert created["Location"].endswith(f"/api/labs/five-s/templates/{template['id']}")
    assert (
        client_for(operator)
        .post(f"{BASE}/templates", {"code": "other", "name": "Other", "target_types": ["room"]}, format="json")
        .status_code
        == 403
    )

    detail = client_for(admin).get(f"{BASE}/templates/{template['id']}").json()["data"]
    draft_id = detail["versions"][0]["id"]
    assert detail["versions"][0]["status"]["value"] == "draft"

    checks = [
        {"pillar": "sort", "prompt": "Nothing unused on the bench", "weight": 2},
        {"pillar": "shine", "prompt": "Floor is clean", "photo_rule": "always", "auto_source": "trend"},
    ]
    patched = client_for(admin).patch(
        f"{BASE}/template-versions/{draft_id}", {"checks": checks, "is_overview_photo_required": False}, format="json"
    )
    assert patched.status_code == 200, patched.json()
    assert len(patched.json()["data"]["checks"]) == 2

    published = client_for(admin).post(f"{BASE}/template-versions/{draft_id}/actions/publish", {}, format="json")
    assert published.status_code == 200, published.json()
    assert published.json()["data"]["status"]["value"] == "published"

    locked = client_for(admin).patch(f"{BASE}/template-versions/{draft_id}", {"checks": checks}, format="json")
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "five_s_template_version_locked"

    draft = client_for(admin).post(f"{BASE}/templates/{template['id']}/versions", {}, format="json")
    assert draft.status_code == 201, draft.json()
    assert draft.json()["data"]["version"] == 2
    again = client_for(admin).post(f"{BASE}/templates/{template['id']}/versions", {}, format="json")
    assert again.status_code == 409

    retired = client_for(admin).post(
        f"{BASE}/template-versions/{draft.json()['data']['id']}/actions/retire", {}, format="json"
    )
    assert retired.json()["data"]["status"]["value"] == "retired"


def test_draft_and_inactive_checklists_are_listed_for_managers_only(admin, operator):
    client_for(admin).post(
        f"{BASE}/templates", {"code": "off-one", "name": "Off", "target_types": ["bench"]}, format="json"
    )
    codes = [row["code"] for row in client_for(admin).get(f"{BASE}/templates?include_inactive=true").json()["data"]]
    assert "off-one" in codes
    codes = [row["code"] for row in client_for(operator).get(f"{BASE}/templates").json()["data"]]
    assert "off-one" not in codes


def test_reference_photo_put_get_and_on_the_audit(admin, operator):
    room = make_room()
    url = f"{BASE}/targets/room/{room.pk}/reference-photo"
    assert client_for(operator).get(url).json()["data"] == {"reference_photo": None}

    refused = client_for(operator).put(url, {"file": photo_upload()}, format="multipart")
    assert refused.status_code == 403

    saved = client_for(admin).put(url, {"file": photo_upload(), "caption": "Tidy"}, format="multipart")
    assert saved.status_code == 200, saved.json()
    photo = saved.json()["data"]["reference_photo"]
    assert photo["caption"] == "Tidy"
    assert photo["file_url"]

    assert client_for(operator).get(url).json()["data"]["reference_photo"]["id"] == photo["id"]
    assert client_for(make_user("member")).get(url).status_code == 403
    assert client_for(operator).get(f"{BASE}/targets/kitchen/{room.pk}/reference-photo").status_code == 404

    audit = start(client_for(operator), room).json()["data"]
    assert audit["reference_photo"]["id"] == photo["id"]
    assert audit["capabilities"]["can_set_reference_photo"] is False
    assert (
        client_for(admin).get(f"{BASE}/audits/{audit['id']}").json()["data"]["capabilities"]["can_set_reference_photo"]
    )


@pytest.mark.usefixtures("every_hint_on_the_room_checklist")
def test_answers_carry_their_hint(operator):
    audit = start(client_for(operator), make_room()).json()["data"]
    hinted = [a for a in audit["answers"] if a["hint"]]
    assert {a["hint"] for a in hinted} >= {"No earlier scores for this place.", "No earlier audit of this place."}


def test_raise_ticket_for_managers(service_desk_setup, admin, operator):  # noqa: F811
    room = make_room()
    audit = start(client_for(admin), room).json()["data"]
    owner = make_user("member", username="ticket-owner")
    fix = client_for(admin).post(
        f"{BASE}/audits/{audit['id']}/fixes",
        {
            "answer_id": audit["answers"][0]["id"],
            "title": "Fix the lamp",
            "owner_id": owner.pk,
            "due_date": "2030-01-31",
        },
        format="json",
    )
    assert fix.status_code == 201, fix.json()
    fix_id = fix.json()["data"]["id"]
    assert fix.json()["data"]["capabilities"]["can_raise_ticket"] is True

    url = f"{BASE}/fixes/{fix_id}/actions/raise-ticket"
    assert client_for(operator).post(url, {}, format="json").status_code == 403
    raised = client_for(admin).post(url, {}, format="json")
    assert raised.status_code == 200, raised.json()
    assert raised.json()["data"]["ticket_key"]
    assert raised.json()["data"]["capabilities"]["can_raise_ticket"] is False
