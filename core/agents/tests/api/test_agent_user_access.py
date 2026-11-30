"""POST /agent/users/actions/check-access: is the person signing in on this computer a lab operator?"""

import json
from itertools import count

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from rest_framework.test import APIClient

from core.agents.tests.api.test_agent_request_signature import _clear_nonce_cache, enrolled  # noqa: F401
from core.agents.tests.signing import signed_headers
from core.users.models import URSGroup

PATH = "/agent/users/actions/check-access"
_URS_IDS = count(9_100)


def check_access(identity, key, payload):
    body = json.dumps(payload).encode()
    client = APIClient()
    client.credentials(**signed_headers(key, identity.agent_uid, body, method="POST", path=PATH))
    return client.post(PATH, data=body, content_type="application/json")


def make_user(username, *, role=None, is_active=True):
    user = get_user_model().objects.create_user(username=username, password="unused", is_active=is_active)
    if role is not None:
        group = Group.objects.create(name=f"{username}-group")
        URSGroup.objects.create(group=group, urs_group_id=next(_URS_IDS), labs_role=role)
        user.groups.add(group)
    return user


@pytest.mark.parametrize(("role", "is_operator"), [("admin", True), ("coord", True), ("member", False), (None, False)])
def test_operator_flag_follows_the_users_role(enrolled, role, is_operator):  # noqa: F811
    identity, key, _ = enrolled
    make_user("person", role=role)

    response = check_access(identity, key, {"username": "person"})

    assert response.status_code == 200, response.json()
    assert response.json()["data"] == {
        "username": "person",
        "is_known": True,
        "is_active": True,
        "is_lab_operator": is_operator,
    }


def test_username_matches_case_insensitively(enrolled):  # noqa: F811
    identity, key, _ = enrolled
    make_user("Operator", role="coord")

    data = check_access(identity, key, {"username": "operator"}).json()["data"]

    assert data["username"] == "Operator" and data["is_lab_operator"] is True


def test_deactivated_operator_holds_nothing(enrolled):  # noqa: F811
    identity, key, _ = enrolled
    make_user("gone", role="admin", is_active=False)

    data = check_access(identity, key, {"username": "gone"}).json()["data"]

    assert data == {"username": "gone", "is_known": True, "is_active": False, "is_lab_operator": False}


def test_unknown_username(enrolled):  # noqa: F811
    identity, key, _ = enrolled

    data = check_access(identity, key, {"username": "nobody"}).json()["data"]

    assert data == {"username": "nobody", "is_known": False, "is_active": False, "is_lab_operator": False}


def test_superuser_is_an_operator(enrolled):  # noqa: F811
    identity, key, _ = enrolled
    get_user_model().objects.create_superuser(username="root", password="unused")

    assert check_access(identity, key, {"username": "root"}).json()["data"]["is_lab_operator"] is True


@pytest.mark.parametrize(
    "payload", [{}, {"username": ""}, {"username": "x" * 151}, {"username": "a", "role": "admin"}]
)
def test_invalid_requests_are_rejected(enrolled, payload):  # noqa: F811
    identity, key, _ = enrolled

    assert check_access(identity, key, payload).status_code == 422


@pytest.mark.django_db
def test_unsigned_request_is_rejected():
    assert APIClient().post(PATH, data={"username": "person"}, format="json").status_code == 401
