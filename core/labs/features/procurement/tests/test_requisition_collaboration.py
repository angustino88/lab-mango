"""Ownership and sharing: requisitions are private to their creator and the people it is shared with; only the
creator and invited editors change a draft. Administrators (auditors) read every requisition, read only."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.db import connections, transaction
from rest_framework.test import APIClient

from core.labs.models import RequisitionAuditEvent, RequisitionCollaborator
from core.users.models import User
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db

ROOT = "/api/labs/requisitions"
LINE = {"description": "Sample trays", "quantity": 2, "unit_price": {"amount": "2.50", "currency": "EUR"}}


def person(username, role="coord", **extra):
    user = User.objects.create_user(username=username, **extra)
    return grant_labs_role(user, role) if role else user


def api(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def create(client):
    response = client.post(
        ROOT,
        {"supplier": "Acme", "request_date": "2026-12-01", "total": {"amount": "5.00", "currency": "EUR"}},
        format="json",
    )
    assert response.status_code == 201, response.content
    return response.json()["data"]["id"]


def detail(client, rid):
    response = client.get(f"{ROOT}/{rid}")
    assert response.status_code == 200, response.content
    return response


def add_line(client, rid, expected=201):
    response = client.post(f"{ROOT}/{rid}/items/draft", LINE, format="json")
    assert response.status_code == expected, response.content
    return response


def invite(client, rid, user, role, expected=200):
    response = client.put(f"{ROOT}/{rid}/collaborators/{user.pk}", {"role": role}, format="json")
    assert response.status_code == expected, response.content
    return response


def patch_header(client, rid, etag, expected):
    response = client.patch(f"{ROOT}/{rid}/draft", {"supplier": "Renamed"}, format="json", HTTP_IF_MATCH=etag)
    assert response.status_code == expected, response.content
    return response


def test_creator_owns_the_draft_other_coordinators_cannot_see_it_and_admins_only_read_it():
    owner, other = person("owner"), person("other", "admin")
    rid = create(api(owner))

    mine = detail(api(owner), rid).json()["data"]
    assert mine["owner"] == {"id": owner.pk, "name": "owner"}
    assert mine["access"] == {
        "role": {"value": "owner", "label": "Owner"},
        "can_edit_draft": True,
        "can_manage_collaborators": True,
        "can_read": True,
        "can_act": True,
        "can_receive": True,
    }

    # Another coordinator does not know it exists.
    stranger = person("stranger")
    assert api(stranger).get(f"{ROOT}/{rid}").status_code == 404
    assert api(stranger).get(ROOT).json()["data"] == []

    response = detail(api(other), rid)
    assert response.json()["data"]["access"] == {
        "role": {"value": "auditor", "label": "Auditor"},
        "can_edit_draft": False,
        "can_manage_collaborators": False,
        "can_read": True,
        "can_act": False,
        "can_receive": False,
    }
    patch_header(api(other), rid, response["ETag"], 403)
    denied = add_line(api(other), rid, 403)
    assert denied.json()["error"]["code"] == "requisition_draft_access_denied"
    assert api(other).post(f"{ROOT}/{rid}/items", LINE, format="json").status_code == 403
    invite(api(other), rid, person("third"), "editor", 403)


def test_invited_editor_edits_viewer_reads_and_revocation_takes_effect():
    owner, editor, viewer = person("lead"), person("editor"), person("viewer", "admin")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    invite(api(owner), rid, viewer, "viewer")

    line = add_line(api(editor), rid).json()["data"]
    assert line["version"] == 1
    add_line(api(viewer), rid, 403)
    listed = api(owner).get(f"{ROOT}/{rid}/collaborators").json()["data"]
    assert [(row["user"]["name"], row["role"]["value"]) for row in listed["collaborators"]] == [
        ("editor", "editor"),
        ("viewer", "viewer"),
    ]
    assert listed["access"]["can_manage_collaborators"] is True

    shared = api(editor).get(ROOT, {"shared_with_me": "true"}).json()["data"]
    assert [row["id"] for row in shared] == [rid]
    assert api(owner).get(ROOT, {"shared_with_me": "true"}).json()["data"] == []

    invite(api(owner), rid, editor, "viewer")
    add_line(api(editor), rid, 403)
    assert api(owner).delete(f"{ROOT}/{rid}/collaborators/{editor.pk}").status_code == 204
    # Once removed, the requisition is invisible to them again.
    assert api(editor).get(f"{ROOT}/{rid}").status_code == 404
    # A collaborator may leave on their own.
    assert api(viewer).delete(f"{ROOT}/{rid}/collaborators/{viewer.pk}").status_code == 204
    assert not RequisitionCollaborator.objects.filter(requisition_id=rid).exists()

    access_events = RequisitionAuditEvent.objects.filter(requisition_id=rid, action="access").order_by("id")
    assert [(event.before or {}).get("role") for event in access_events] == [None, None, "editor", "viewer", "viewer"]
    assert api(owner).get(f"{ROOT}/{rid}/audit-integrity").json()["data"]["is_valid"] is True


def test_only_active_coordinators_and_administrators_can_be_invited():
    owner = person("buyer")
    rid = create(api(owner))
    member = person("member", "member")
    inactive = person("gone", is_active=False)

    for target in (member, inactive, owner):
        response = invite(api(owner), rid, target, "editor", 422)
        assert response.json()["error"]["code"] == "requisition_collaborator_rejected"
    assert api(owner).put(f"{ROOT}/{rid}/collaborators/999999", {"role": "editor"}, format="json").status_code == 422
    assert api(owner).put(f"{ROOT}/{rid}/collaborators/{member.pk}", {"role": "owner"}, format="json").status_code in (
        400,
        422,
    )
    # Members have no finance access at all, so they cannot reach the collaboration routes.
    assert api(member).get(f"{ROOT}/{rid}/collaborators").status_code == 403

    candidates = api(owner).get(f"{ROOT}/{rid}/collaborator-candidates", {"q": "coord"}).json()["data"]
    assert candidates == []
    person("coord-one", display_name="Coordinator One")
    names = [row["username"] for row in api(owner).get(f"{ROOT}/{rid}/collaborator-candidates").json()["data"]]
    assert "coord-one" in names and "buyer" not in names and "member" not in names and "gone" not in names


def test_repeated_invitation_is_a_no_op():
    owner, editor = person("repeat-owner"), person("repeat-editor")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    invite(api(owner), rid, editor, "editor")
    assert RequisitionCollaborator.objects.filter(requisition_id=rid).count() == 1
    assert RequisitionAuditEvent.objects.filter(requisition_id=rid, action="access").count() == 1


def test_a_requisition_whose_creator_left_is_handed_over_by_an_administrator():
    owner, successor, admin = person("leaver"), person("successor"), person("auditor", "admin")
    rid = create(api(owner))
    owner.is_active = False
    owner.save(update_fields=["is_active"])

    # Nobody else sees it, except administrators, who may share it with a new owner.
    assert api(successor).get(f"{ROOT}/{rid}").status_code == 404
    data = detail(api(admin), rid).json()["data"]
    assert data["owner"] is None
    assert data["access"]["can_edit_draft"] is False and data["access"]["can_manage_collaborators"] is True
    add_line(api(admin), rid, 403)
    invite(api(admin), rid, successor, "editor")
    add_line(api(successor), rid)


def test_sending_a_draft_needs_draft_access_but_later_steps_do_not():
    owner, other, editor = person("sender"), person("bystander"), person("helper")
    rid = create(api(owner))
    response = api(other).post(
        f"{ROOT}/{rid}/actions/change-status",
        {"to_status": "cancelled", "reason": "Not needed any more"},
        format="json",
        HTTP_IF_MATCH=detail(api(owner), rid)["ETag"],
    )
    assert response.status_code == 404, response.content  # not shared with them: it does not exist for them

    invite(api(owner), rid, editor, "editor")
    response = api(editor).post(
        f"{ROOT}/{rid}/actions/change-status",
        {"to_status": "cancelled", "reason": "Not needed any more"},
        format="json",
        HTTP_IF_MATCH=detail(api(editor), rid)["ETag"],
    )
    assert response.status_code == 200, response.content


def test_draft_line_writes_reject_a_wildcard_and_stale_versions():
    owner, editor = person("etag-owner"), person("etag-editor")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    line = add_line(api(owner), rid).json()["data"]
    url = f"{ROOT}/{rid}/items/{line['id']}"
    etag = f'"item-{line["id"]}-v{line["version"]}"'

    assert api(editor).patch(url, {"quantity": 3}, format="json", HTTP_IF_MATCH="*").status_code == 428
    assert api(editor).delete(url, HTTP_IF_MATCH="*").status_code == 428
    patch_header(api(owner), rid, "*", 428)
    assert api(editor).patch(url, {"quantity": 3}, format="json", HTTP_IF_MATCH=etag).status_code == 200
    # The owner still holds the old version: the save is refused instead of overwriting the editor's change.
    assert api(owner).patch(url, {"quantity": 4}, format="json", HTTP_IF_MATCH=etag).status_code == 412
    listed = api(owner).get(f"{ROOT}/{rid}/items").json()["data"]
    assert [(row["quantity"], row["version"]) for row in listed] == [(3, 2)]
    # The unpaginated line list (used for the Excel export) returns the same lines.
    every_line = api(owner).get(f"{ROOT}/{rid}/items/draft")
    assert every_line.status_code == 200, every_line.content
    assert [(row["quantity"], row["version"]) for row in every_line.json()["data"]] == [(3, 2)]


def test_presence_reports_who_has_the_requisition_open():
    owner, editor = person("present-owner"), person("present-editor")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "viewer")
    first = api(owner).post(f"{ROOT}/{rid}/actions/report-presence").json()["data"]
    assert [row["name"] for row in first["online"]] == ["present-owner"]
    second = api(editor).post(f"{ROOT}/{rid}/actions/report-presence").json()["data"]
    assert [row["name"] for row in second["online"]] == ["present-editor", "present-owner"]
    assert second["version"] == detail(api(owner), rid).json()["data"]["version"]
    assert api(owner).post(f"{ROOT}/999999/actions/report-presence").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_a_waiting_editor_rechecks_access_after_revocation(monkeypatch):
    from core.labs.features.procurement.application import commands

    owner, editor = person("revoker"), person("waiting-editor")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    reached = Event()
    check = commands.require_draft_editor

    # The view's access check reads committed state before the command; the command rechecks under the row lock.
    def access_after_lock(*args, **kwargs):
        reached.set()
        return check(*args, **kwargs)

    def add():
        try:
            return add_line(api(editor), rid, 403)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            assert api(owner).delete(f"{ROOT}/{rid}/collaborators/{editor.pk}").status_code == 204
            monkeypatch.setattr(commands, "require_draft_editor", access_after_lock)
            pending = pool.submit(add)
            # The editor's request blocks on the row lock held by the revocation until it commits.
            assert not reached.wait(timeout=1)
        pending.result(timeout=10)

    assert api(owner).get(f"{ROOT}/{rid}/items").json()["data"] == []


def test_draft_discussion_is_private_and_retry_safe():
    owner, viewer, stranger = person("comment_owner"), person("comment_viewer"), person("comment_stranger")
    client = api(owner)
    rid = create(client)
    invite(client, rid, viewer, "viewer")
    url = f"{ROOT}/{rid}/comments"
    data = {"body": "Check quantity", "client_id": "0512bdf6-fe63-4303-9134-8db4a5789f13", "mentions": [viewer.pk]}
    assert api(stranger).get(url).status_code == 404
    assert api(viewer).post(url, data, format="json").status_code == 403
    assert client.post(url, {**data, "mentions": [stranger.pk]}, format="json").status_code == 422
    before = detail(client, rid).json()["data"]["version"]
    first = client.post(url, data, format="json")
    assert first.status_code == 200, first.content
    assert client.post(url, data, format="json").json()["data"]["id"] == first.json()["data"]["id"]
    assert client.post(url, {**data, "body": "Changed"}, format="json").status_code == 409
    assert len(api(viewer).get(url).json()["data"]) == 1
    assert detail(client, rid).json()["data"]["version"] == before


def test_comments_cannot_reference_another_requisitions_lines():
    client = api(person("line_owner"))
    rid = create(client)
    other_id = create(client)
    line = add_line(client, other_id).json()["data"]
    data = {"body": "Check", "client_id": "61f630da-e030-454b-8c14-2f520b494e8b", "item_id": line["id"]}
    assert client.post(f"{ROOT}/{rid}/comments", data, format="json").status_code == 404
    assert client.post(f"{ROOT}/{other_id}/comments", data, format="json").status_code == 200
