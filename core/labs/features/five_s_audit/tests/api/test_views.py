"""HTTP tests: the flag, the full direct-entry and paper flows, visibility, error envelopes and query budgets."""

from __future__ import annotations

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.five_s_audit.tests.factories import (
    jpeg_bytes,
    make_room,
    make_station,
    make_user,
    photo_upload,
    seed_template,
)

pytestmark = pytest.mark.django_db
BASE = "/api/labs/five-s"


@pytest.fixture(autouse=True)
def seeded(db):
    return seed_template()


def client_for(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def start(client, target, kind="room", entry_mode="live"):
    response = client.post(
        f"{BASE}/audits",
        {"template_id": seed_template(kind).pk, "entry_mode": entry_mode, "target_type": kind, "target_id": target.pk},
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response


def complete(client, audit):
    """Score every check 5 and add the overview photo and the photo the "always" check needs."""
    for answer in audit["answers"]:
        response = client.put(
            f"{BASE}/audits/{audit['id']}/answers/{answer['id']}",
            {"score": 5, "is_not_applicable": False},
            format="json",
        )
        assert response.status_code == 200, response.json()
    overview = client.post(
        f"{BASE}/audits/{audit['id']}/photos",
        {"file": photo_upload(color=(9, 9, 9)), "kind": "overview"},
        format="multipart",
    )
    assert overview.status_code == 201, overview.json()
    always = next(a for a in audit["answers"] if a["photo_rule"]["value"] == "always")
    evidence = client.post(
        f"{BASE}/audits/{audit['id']}/photos",
        {"file": photo_upload(color=(40, 9, 9)), "answer_id": always["id"]},
        format="multipart",
    )
    assert evidence.status_code == 201, evidence.json()


def test_templates_list_the_seeded_published_checklists(operator):
    response = client_for(operator).get(f"{BASE}/templates")
    assert response.status_code == 200
    by_code = {t["code"]: t for t in response.json()["data"]}
    bench, seeded = by_code["ee-lab-bench"], by_code["ee-lab-room"]
    assert bench["published_version"]["check_count"] == 16
    assert [t["value"] for t in bench["target_types"]] == ["station", "bench"]
    assert seeded["published_version"]["check_count"] == 20
    assert [t["value"] for t in seeded["target_types"]] == ["room"]

    version = client_for(operator).get(f"{BASE}/templates/{seeded['id']}/versions/1")
    assert version.status_code == 200
    assert [c["pillar"]["value"] for c in version.json()["data"]["checks"]][::4] == [
        "sort",
        "set_in_order",
        "shine",
        "standardize",
        "sustain",
    ]


def test_direct_entry_flow_start_answer_photo_submit_review_report(operator):
    owner = make_user("member")
    room = make_room(owner=owner)
    client = client_for(operator)

    created = start(client, room)
    assert created["Location"].endswith(f"{BASE}/audits/{created.json()['data']['id']}")
    audit = created.json()["data"]
    assert audit["status"]["value"] == "in_progress"
    assert audit["target"] == {"id": room.pk, "uid": str(room.uid), "name": room.name, "type": "room"}
    assert audit["capabilities"] == {
        "can_start": False,
        "can_enter": True,
        "can_review": False,
        "can_cancel": True,
        "can_raise_fix": True,
        "can_set_reference_photo": False,
    }
    complete(client, audit)

    submitted = client.post(f"{BASE}/audits/{audit['id']}/actions/submit", {}, format="json")
    assert submitted.status_code == 200, submitted.json()
    body = submitted.json()["data"]
    assert body["total_pct"] == 100 and body["band"]["value"] == "good"
    assert body["pillar_pct"]["shine"] == 100

    reviewed = client_for(owner).post(
        f"{BASE}/audits/{audit['id']}/actions/review", {"decision": "approve"}, format="json"
    )
    assert reviewed.status_code == 200, reviewed.json()
    assert reviewed.json()["data"]["status"]["value"] == "reviewed"

    report = client_for(owner).get(f"{BASE}/audits/{audit['id']}/report")
    assert report.status_code == 200
    assert report.json()["data"]["audit"]["id"] == audit["id"]
    assert report.json()["data"]["previous_audit"] is None


def test_paper_flow_sheet_print_photo_numbers_and_assignment(operator):
    station = make_station(room=make_room())
    client = client_for(operator)
    audit = start(client, station, kind="station", entry_mode="paper").json()["data"]
    assert audit["conducted_date"] is None

    sheet = client.get(f"{BASE}/audits/{audit['id']}/sheet")
    assert sheet.status_code == 200
    assert len(sheet.json()["data"]["audit"]["answers"]) == 16
    assert sheet.json()["data"]["audit"]["sheet_printed_at"] is None  # reading the sheet changes nothing
    printed = client.post(f"{BASE}/audits/{audit['id']}/actions/mark-printed", {}, format="json")
    assert printed.json()["data"]["sheet_printed_at"] is not None

    upload = client.post(
        f"{BASE}/audits/{audit['id']}/photos",
        {"file": photo_upload(jpeg_bytes(color=(1, 2, 3))), "original_filename": "C:\\DCIM\\IMG_1.JPG"},
        format="multipart",
    )
    assert upload.status_code == 201, upload.json()
    photo = upload.json()["data"]
    assert photo["sequence"] == 1 and photo["original_filename"] == "IMG_1.JPG"
    assert upload["Location"].endswith(f"{BASE}/photos/{photo['id']}")

    answer = audit["answers"][2]
    assigned = client.patch(f"{BASE}/photos/{photo['id']}", {"answer_id": answer["id"]}, format="json")
    assert assigned.status_code == 200 and assigned.json()["data"]["answer_id"] == answer["id"]

    walk = client.patch(f"{BASE}/audits/{audit['id']}", {"conducted_date": str(timezone.localdate())}, format="json")
    assert walk.status_code == 200 and walk.json()["data"]["conducted_date"] == str(timezone.localdate())


def test_error_envelopes_name_the_problem(operator):
    room = make_room()
    client = client_for(operator)
    audit = start(client, room).json()["data"]

    again = client.post(
        f"{BASE}/audits",
        {"template_id": seed_template().pk, "entry_mode": "live", "target_type": "room", "target_id": room.pk},
        format="json",
    )
    assert again.status_code == 409
    error = again.json()["error"]
    assert error["code"] == "five_s_audit_open"
    assert error["details"] == [{"field": "open_audit_id", "code": "invalid", "message": str(audit["id"])}]

    missing = client.post(f"{BASE}/audits/{audit['id']}/actions/submit", {}, format="json")
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "answers_missing"
    assert {d["code"] for d in missing.json()["error"]["details"]} == {"answer_missing"}

    bad = client.put(
        f"{BASE}/audits/{audit['id']}/answers/{audit['answers'][0]['id']}",
        {"score": 3, "is_not_applicable": True},
        format="json",
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_failed"

    pdf = client.post(
        f"{BASE}/audits/{audit['id']}/photos",
        {"file": photo_upload(b"%PDF-1.7" * 100, name="x.jpg")},
        format="multipart",
    )
    assert pdf.status_code == 415 and pdf.json()["error"]["code"] == "unsupported_media_type"

    both = client.post(
        f"{BASE}/audits",
        {"template_id": seed_template().pk, "entry_mode": "live", "target_uid": str(room.uid), "target_id": room.pk},
        format="json",
    )
    assert both.status_code == 422


def test_members_see_only_their_own_targets(operator, member):
    own = make_room(owner=member)
    other = make_room()
    start(client_for(operator), own)
    hidden = start(client_for(operator), other).json()["data"]
    mine = client_for(member)

    listed = mine.get(f"{BASE}/audits")
    assert [row["target"]["id"] for row in listed.json()["data"]] == [own.pk]
    assert mine.get(f"{BASE}/audits/{hidden['id']}").status_code == 404
    refused = mine.post(
        f"{BASE}/audits",
        {"template_id": seed_template().pk, "entry_mode": "live", "target_type": "room", "target_id": make_room().pk},
        format="json",
    )
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "permission_denied"
    overview = mine.get(f"{BASE}/overview")
    assert [row["target"]["id"] for row in overview.json()["data"]] == [own.pk]


def test_users_without_a_labs_role_get_nothing():
    response = client_for(make_user()).get(f"{BASE}/audits")
    assert response.status_code == 403


def test_list_and_detail_query_budgets(operator, django_assert_max_num_queries):
    client = client_for(operator)
    for _ in range(3):
        audit = start(client, make_room()).json()["data"]
    with django_assert_max_num_queries(12):
        assert client.get(f"{BASE}/audits").status_code == 200
    with django_assert_max_num_queries(14):
        assert client.get(f"{BASE}/audits/{audit['id']}").status_code == 200
    with django_assert_max_num_queries(16):
        assert client.get(f"{BASE}/overview").status_code == 200


def test_overview_shows_latest_and_previous_scores(operator):
    room = make_room()
    client = client_for(operator)
    for _ in range(2):
        audit = start(client, room).json()["data"]
        complete(client, audit)
        assert client.post(f"{BASE}/audits/{audit['id']}/actions/submit", {}, format="json").status_code == 200
    open_audit = start(client, room, entry_mode="paper").json()["data"]

    rows = client.get(f"{BASE}/overview").json()["data"]
    row = next(r for r in rows if r["target"]["id"] == room.pk)
    assert row["latest_total_pct"] == 100 and row["previous_total_pct"] == 100
    assert row["audit_count"] == 2
    assert row["open_audit_id"] == open_audit["id"]
    assert row["open_audit_entry_mode"]["value"] == "paper"
    assert open_audit["previous_audit_id"] == row["latest_audit_id"]


def test_printing_a_scheduled_sheet_starts_it(admin, operator):
    from core.labs.features.five_s_audit import application
    from core.labs.models.auditing.five_s import FiveSAudit

    room = make_room()
    created = client_for(admin).post(
        f"{BASE}/schedules",
        {
            "target_type": "room",
            "target_id": room.pk,
            "template_id": seed_template().pk,
            "cadence": "weekly",
            "start_date": timezone.localdate().isoformat(),
            "rotation_user_ids": [operator.pk],
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    application.tick_schedules()
    audit = FiveSAudit.objects.get(target_room=room)
    client = client_for(operator)
    assert client.get(f"{BASE}/audits/{audit.pk}").json()["data"]["capabilities"]["can_start"] is True

    printed = client.post(f"{BASE}/audits/{audit.pk}/actions/mark-printed", {}, format="json")

    assert printed.status_code == 200, printed.json()
    data = printed.json()["data"]
    assert (data["status"]["value"], data["capabilities"]["can_start"], data["capabilities"]["can_enter"]) == (
        "in_progress",
        False,
        True,
    )


def test_an_arrow_drawn_up_and_left_is_saved(operator):
    client = client_for(operator)
    audit = start(client, make_room()).json()["data"]
    photo = client.post(f"{BASE}/audits/{audit['id']}/photos", {"file": photo_upload()}, format="multipart").json()
    arrow = {"type": "arrow", "x": 0.7, "y": 0.6, "w": -0.5, "h": -0.25, "color": "#ff3b30"}

    saved = client.patch(f"{BASE}/photos/{photo['data']['id']}", {"markup": [arrow]}, format="json")

    assert saved.status_code == 200, saved.json()
    assert saved.json()["data"]["markup"] == [arrow]


def test_switching_off_a_scheduled_checklist_names_the_problem(admin, operator):
    from core.labs.features.five_s_audit.tests.application.test_schedules import schedule

    schedule(admin, make_room(), rotation=[operator])
    response = client_for(admin).patch(f"{BASE}/templates/{seed_template().pk}", {"is_active": False}, format="json")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "template_in_use"


def test_overview_query_budget_does_not_grow_with_targets(operator, django_assert_max_num_queries):
    client = client_for(operator)
    for _ in range(3):
        start(client, make_room())
        start(client, make_station(make_room()), kind="station")
    with django_assert_max_num_queries(8):
        assert client.get(f"{BASE}/overview").status_code == 200
