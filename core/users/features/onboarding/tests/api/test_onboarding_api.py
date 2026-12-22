"""HTTP contract of the caller's Get Started guide."""

import pytest
from django.test import Client

from core.users.models import UserOnboardingTrack

BASE = "/api/users/me/onboarding"


def track(response, key):
    return next(item for item in response.json()["data"]["tracks"] if item["track_key"]["value"] == key)


def test_member_sees_only_the_member_track(member_client, django_assert_max_num_queries):
    with django_assert_max_num_queries(8):
        response = member_client.get(BASE)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["is_new_user"] is True
    assert [item["track_key"]["value"] for item in data["tracks"]] == ["member_v1"]
    assert data["tracks"][0]["status"] == {"value": "not_started", "label": "Not started"}


def test_coordinator_also_sees_the_coordinator_track(coordinator_client):
    response = coordinator_client.get(BASE)
    keys = [item["track_key"]["value"] for item in response.json()["data"]["tracks"]]
    assert keys[:2] == ["member_v1", "coord_v1"]


def test_complete_step_then_read_back(member_client, member):
    response = member_client.post(
        f"{BASE}/tracks/member_v1/actions/complete-step", {"step_key": "dashboard"}, content_type="application/json"
    )

    assert response.status_code == 200
    assert response.json()["data"]["completed_steps"] == ["dashboard"]
    assert track(member_client.get(BASE), "member_v1")["status"]["value"] == "in_progress"
    assert UserOnboardingTrack.objects.get(user=member).completed_steps == ["dashboard"]


def test_complete_step_validation(member_client):
    url = f"{BASE}/tracks/member_v1/actions/complete-step"
    bad_key = member_client.post(url, {"step_key": "Not A Key"}, content_type="application/json")
    unknown_field = member_client.post(url, {"step_key": "a", "extra": 1}, content_type="application/json")
    missing = member_client.post(url, {}, content_type="application/json")

    assert bad_key.status_code == 422
    assert bad_key.json()["error"]["code"] == "onboarding_step_invalid"
    assert unknown_field.status_code == 422
    assert missing.status_code == 422


@pytest.mark.parametrize("verb", ["complete", "dismiss", "reset", "acknowledge-rules"])
def test_track_actions_answer_with_the_track(member_client, verb):
    response = member_client.post(f"{BASE}/tracks/member_v1/actions/{verb}", {}, content_type="application/json")
    assert response.status_code == 200
    assert response.json()["data"]["track_key"]["value"] == "member_v1"


def test_track_actions_refuse_unknown_fields(member_client):
    response = member_client.post(
        f"{BASE}/tracks/member_v1/actions/complete", {"status": "completed"}, content_type="application/json"
    )
    assert response.status_code == 422


def test_closed_or_unknown_track_is_not_found(member_client):
    closed = member_client.post(f"{BASE}/tracks/coord_v1/actions/complete", {}, content_type="application/json")
    unknown = member_client.post(f"{BASE}/tracks/nope/actions/complete", {}, content_type="application/json")

    assert closed.status_code == 404
    assert closed.json()["error"]["code"] == "onboarding_track_not_found"
    assert unknown.status_code == 404


def test_signed_out_callers_are_refused(db):
    assert Client().get(BASE).status_code == 401
    assert (
        Client().post(f"{BASE}/tracks/member_v1/actions/complete", {}, content_type="application/json").status_code
        == 401
    )


def test_unknown_query_key_is_refused(member_client):
    assert member_client.get(f"{BASE}?page=2").status_code == 400


def test_actions_refuse_unknown_query_keys(member_client):
    response = member_client.post(
        f"{BASE}/tracks/member_v1/actions/complete-step?x=1", {"step_key": "a"}, content_type="application/json"
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_query"


@pytest.mark.parametrize("verb", ["complete", "dismiss", "reset", "acknowledge-rules"])
def test_track_actions_accept_a_request_with_no_body(member_client, verb):
    """The generated web client sends these actions without a body or content type."""
    response = member_client.generic("POST", f"{BASE}/tracks/member_v1/actions/{verb}")

    assert response.status_code == 200
