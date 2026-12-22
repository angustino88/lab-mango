"""HTTP tests for schedules, trends, the start action of a scheduled audit and the overview's due columns."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from core.labs.features.five_s_audit import application
from core.labs.features.five_s_audit.tests.api.test_views import BASE, client_for
from core.labs.features.five_s_audit.tests.factories import make_room, make_user, seed_template
from core.labs.models.auditing.five_s import FiveSAudit

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded(db):
    return seed_template()


def create(client, room, **values):
    body = {
        "target_type": "room",
        "target_id": room.pk,
        "template_id": seed_template().pk,
        "cadence": "monthly",
        "start_date": timezone.localdate().isoformat(),
        **values,
    }
    return client.post(f"{BASE}/schedules", body, format="json")


def test_schedule_crud_for_managers_only(admin, operator):
    room = make_room()
    assert create(client_for(operator), room).status_code == 403

    created = create(client_for(admin), room, rotation_user_ids=[operator.pk], lead_days=3)
    assert created.status_code == 201, created.json()
    schedule = created.json()["data"]
    assert created["Location"].endswith(f"/api/labs/five-s/schedules/{schedule['id']}")
    assert schedule["cadence"] == {"value": "monthly", "label": "Monthly"}
    assert [u["id"] for u in schedule["rotation"]] == [operator.pk]
    assert schedule["target"]["type"] == "room"

    duplicate = create(client_for(admin), room)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "five_s_schedule_exists"

    listed = client_for(admin).get(f"{BASE}/schedules")
    assert [row["id"] for row in listed.json()["data"]] == [schedule["id"]]
    assert client_for(operator).get(f"{BASE}/schedules").status_code == 403

    patched = client_for(admin).patch(f"{BASE}/schedules/{schedule['id']}", {"cadence": "weekly"}, format="json")
    assert patched.status_code == 200
    assert patched.json()["data"]["cadence"]["value"] == "weekly"

    assert client_for(admin).delete(f"{BASE}/schedules/{schedule['id']}").status_code == 204
    inactive = client_for(admin).get(f"{BASE}/schedules/{schedule['id']}").json()["data"]
    assert inactive["is_active"] is False


def test_scheduled_audit_start_action_and_overview_due_columns(admin, operator):
    room = make_room()
    create(client_for(admin), room, rotation_user_ids=[operator.pk])
    application.tick_schedules()
    audit = FiveSAudit.objects.get(target_room=room)

    overview = client_for(operator).get(f"{BASE}/overview").json()["data"]
    row = next(r for r in overview if r["target"]["id"] == room.pk)
    assert row["open_audit_status"]["value"] == "scheduled"
    assert row["open_audit_due_date"] == audit.due_date.isoformat()
    assert row["next_due_date"] is not None
    assert row["is_audit_overdue"] is False

    started = client_for(operator).post(
        f"{BASE}/audits/{audit.pk}/actions/start", {"entry_mode": "live"}, format="json"
    )
    assert started.status_code == 200, started.json()
    assert started.json()["data"]["status"]["value"] == "in_progress"
    assert started.json()["data"]["entry_mode"]["value"] == "live"


def test_overdue_filter_puts_late_audits_first(admin, operator):
    late_room = make_room(name="Late room")
    create(client_for(admin), late_room, rotation_user_ids=[operator.pk])
    application.tick_schedules()
    FiveSAudit.objects.filter(target_room=late_room).update(due_date=timezone.localdate() - timedelta(days=3))

    rows = client_for(operator).get(f"{BASE}/overview", {"is_overdue": "true"}).json()["data"]
    assert [r["target"]["id"] for r in rows] == [late_room.pk]
    assert rows[0]["is_audit_overdue"] is True


def test_trends_for_operators_and_owners_only(operator):
    owner = make_user("member", username="owner")
    room = make_room(owner=owner)
    stranger = make_user("member", username="stranger")
    params = {"target_type": "room", "target_id": room.pk}

    assert client_for(operator).get(f"{BASE}/trends", params).status_code == 200
    assert client_for(owner).get(f"{BASE}/trends", params).json()["data"] == []
    assert client_for(stranger).get(f"{BASE}/trends", params).status_code == 403
    assert client_for(operator).get(f"{BASE}/trends", {"target_type": "room"}).status_code in (400, 422)
