"""id_min / user_id on GET /api/notifications behave as the OpenAPI contract documents (QRY-1..3)."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import path
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from core.websocket.features.list_notifications.api import NotificationListCreateView
from core.websocket.models import Notification

ROOT = "/api/notifications"


@pytest.fixture
def caller(db):
    return get_user_model().objects.create_user(username="notification-caller")


@pytest.fixture
def other(db):
    return get_user_model().objects.create_user(username="notification-other")


@pytest.fixture
def client(caller):
    result = APIClient()
    result.force_authenticate(caller)
    return result


@pytest.fixture
def notifications(caller, other):
    future = timezone.now() + timedelta(days=1)
    broadcast = Notification.objects.create(message="broadcast", expiry_date=future)
    own = Notification.objects.create(message="own", expiry_date=future, target_user=caller)
    Notification.objects.create(message="other", expiry_date=future, target_user=other)
    expired = Notification.objects.create(message="expired", expiry_date=future, target_user=caller)
    Notification.objects.filter(pk=expired.pk).update(expiry_date=timezone.now() - timedelta(days=1))
    return broadcast, own


def _ids(response):
    assert response.status_code == 200, response.data
    return {row["id"] for row in response.data["data"]}


@pytest.mark.django_db
def test_without_filters_lists_visible_unexpired_notifications(client, notifications):
    broadcast, own = notifications
    assert _ids(client.get(ROOT)) == {broadcast.pk, own.pk}


@pytest.mark.django_db
def test_id_min_includes_the_bound_and_returns_newer_ids(client, notifications):
    broadcast, own = notifications
    assert _ids(client.get(ROOT, {"id_min": broadcast.pk})) == {broadcast.pk, own.pk}
    assert _ids(client.get(ROOT, {"id_min": own.pk})) == {own.pk}
    assert _ids(client.get(ROOT, {"id_min": own.pk + 1})) == set()


@pytest.mark.django_db
def test_user_id_returns_only_own_targeted_notifications(client, caller, notifications):
    _broadcast, own = notifications
    assert _ids(client.get(ROOT, {"user_id": caller.pk})) == {own.pk}


@pytest.mark.django_db
def test_user_id_of_another_user_returns_an_empty_page(client, other, notifications):
    response = client.get(ROOT, {"user_id": other.pk})
    assert _ids(response) == set()
    assert response.data["meta"]["pagination"]["count"] == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("query", "field", "message"),
    [
        ("id_min=abc", "id_min", "Enter a non-negative integer."),
        ("id_min=-1", "id_min", "Enter a non-negative integer."),
        ("id_min=", "id_min", "Enter a non-negative integer."),
        ("id_min=%C2%B2", "id_min", "Enter a non-negative integer."),  # "²" used to raise a 500
        (f"id_min={2**63}", "id_min", "Enter a non-negative integer."),
        ("user_id=abc", "user_id", "Enter a non-negative integer."),
        ("user_id=1.5", "user_id", "Enter a non-negative integer."),
        ("sinse=1", "sinse", "Unknown query parameter."),
        ("id_min=1&id_min=2", "id_min", "This parameter must not be repeated."),
        ("since=1", "since", "Unknown query parameter."),  # the old name is gone (QRY-5)
    ],
)
def test_malformed_unknown_or_repeated_parameters_are_rejected(client, notifications, query, field, message):
    response = client.get(f"{ROOT}?{query}")
    assert response.status_code == 400, response.data
    error = response.data["error"]
    assert error["code"] == "invalid_query"
    assert error["details"] == [{"field": field, "code": "invalid_query", "message": message}]
    assert error["request_id"]


@pytest.mark.django_db
def test_largest_id_is_accepted(client, notifications):
    assert _ids(client.get(ROOT, {"id_min": 2**63 - 1})) == set()


@pytest.mark.django_db
def test_paging_validation_is_unchanged(client, notifications):
    assert client.get(ROOT, {"page_size": 101}).status_code == 400
    assert client.get(ROOT, {"page": 99}).status_code == 404


def test_id_min_and_user_id_are_documented():
    document = SchemaGenerator(patterns=[path("notifications", NotificationListCreateView.as_view())]).get_schema(
        public=True
    )
    parameters = {item["name"]: item for item in document["paths"]["/notifications"]["get"]["parameters"]}
    for name in ("id_min", "user_id"):
        assert parameters[name]["in"] == "query"
        assert not parameters[name].get("required", False)
        assert parameters[name]["schema"] == {"type": "integer", "minimum": 0}
        assert parameters[name]["description"]
