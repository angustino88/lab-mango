"""MECH-IDEMPOTENCY (resp RW-6, req WRT-8): the shared Idempotency-Key mechanism, through a synthetic view."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group
from django.db import close_old_connections, connection, transaction
from django.test import override_settings
from django.urls import path
from django.utils import timezone
from freezegun import freeze_time
from rest_framework import exceptions, serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.test import APIClient

from core.common.api.command_views import CommandAPIView
from core.common.api.idempotency import (
    IdempotencyKeyUnsupported,
    contract_idempotency_mode,
    purge_expired_idempotency_records,
    request_credential,
    retention,
    run_idempotent,
)
from core.common.api.operations import operation
from core.common.db.idempotency import try_claim_operation
from core.common.domain.errors import Conflict, NotFound
from core.common.models import IdempotencyRecord

pytestmark = pytest.mark.django_db

CALLS: list[str] = []
DENIED: set[str] = set()


class _GroupSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(max_length=150)


def _create_group(*, actor, name: str) -> Group:
    CALLS.append(name)
    group = Group.objects.create(name=name)
    if name.startswith("conflict"):
        raise Conflict("Synthetic conflict.", code="synthetic_conflict")
    if name.startswith("crash"):
        raise RuntimeError("synthetic crash")
    if name.startswith("missing"):
        raise Group.DoesNotExist("synthetic lookup miss")
    if name.startswith("throttled"):
        raise exceptions.Throttled(wait=5)
    return group


def _authorize(request) -> None:
    if request.user.username in DENIED:
        raise NotFound("Synthetic target not visible.")


class _RequiredKeyView(CommandAPIView):
    permission_classes = [IsAuthenticated]
    post_contract = operation(
        "SyntheticGroupCreate", _GroupSerializer, request=_GroupSerializer, created=True, idempotency="required"
    )

    def handle_post(self, request):
        return self.idempotent(lambda: self._write(_create_group), authorize=lambda: _authorize(request))


class _NoKeyContractView(_RequiredKeyView):
    post_contract = operation("SyntheticGroupCreateNoKey", _GroupSerializer, request=_GroupSerializer, created=True)


class _OptionalKeyView(_RequiredKeyView):
    post_contract = operation(
        "SyntheticGroupCreateOptional",
        _GroupSerializer,
        request=_GroupSerializer,
        created=True,
        idempotency="optional",
    )


urlpatterns = [
    path("synthetic/groups", _RequiredKeyView.as_view()),
    path("synthetic/optional-groups", _OptionalKeyView.as_view()),
    path("synthetic/no-key-groups", _NoKeyContractView.as_view()),
]


@pytest.fixture(autouse=True)
def _urls():
    CALLS.clear()
    DENIED.clear()
    with override_settings(ROOT_URLCONF=__name__):
        yield


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(username="idem-user", password="x")


@pytest.fixture
def client(user):
    api = APIClient(raise_request_exception=False)
    api.force_authenticate(user)
    return api


def _post(client, body, key=None, path="/synthetic/groups"):
    headers = {} if key is None else {"HTTP_IDEMPOTENCY_KEY": key}
    return client.post(path, body, format="json", **headers)


def test_first_request_runs_and_is_stored(client, user):
    key = str(uuid.uuid4())
    response = _post(client, {"name": "a"}, key)

    assert response.status_code == 201
    assert "Idempotency-Replayed" not in response
    record = IdempotencyRecord.objects.get()
    assert (record.credential, record.key, record.status_code) == (f"user:{user.pk}", key, 201)
    assert record.response_location == response["Location"]


def test_replay_returns_first_outcome_without_running_again(client):
    key = str(uuid.uuid4())
    first = _post(client, {"name": "a"}, key)
    second = _post(client, {"name": "a"}, key)

    assert second.status_code == 201
    assert second["Idempotency-Replayed"] == "true"
    assert second.json() == first.json()
    assert second["Location"] == first["Location"]
    assert CALLS == ["a"]
    assert Group.objects.count() == 1


def test_key_is_normalized_so_case_does_not_create_a_second_write(client):
    key = str(uuid.uuid4())
    _post(client, {"name": "a"}, key)
    replay = _post(client, {"name": "a"}, key.upper())

    assert replay["Idempotency-Replayed"] == "true"
    assert CALLS == ["a"]


def test_same_key_different_body_is_422(client):
    key = str(uuid.uuid4())
    _post(client, {"name": "a"}, key)
    response = _post(client, {"name": "b"}, key)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "idempotency_key_reuse"
    assert CALLS == ["a"]


def test_same_key_other_path_is_422(client):
    key = str(uuid.uuid4())
    _post(client, {"name": "a"}, key)
    response = _post(client, {"name": "a"}, key, path="/synthetic/optional-groups")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "idempotency_key_reuse"


def test_keys_are_scoped_per_credential(client, django_user_model):
    key = str(uuid.uuid4())
    _post(client, {"name": "a"}, key)
    other = APIClient()
    other.force_authenticate(django_user_model.objects.create_user(username="other", password="x"))

    response = _post(other, {"name": "a2"}, key)

    assert response.status_code == 201
    assert "Idempotency-Replayed" not in response
    assert CALLS == ["a", "a2"]


def test_missing_required_key_is_400(client):
    response = _post(client, {"name": "a"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "idempotency_key_required"
    assert CALLS == []


@pytest.mark.parametrize(
    "key",
    ["not-a-uuid", "a" * 65, f"{uuid.uuid4()},{uuid.uuid4()}", f"urn:uuid:{uuid.uuid4()}", uuid.uuid4().hex],
)
def test_invalid_key_is_400(client, key):
    response = _post(client, {"name": "a"}, key)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_idempotency_key"
    assert CALLS == []


def test_optional_key_absent_runs_every_time(client):
    _post(client, {"name": "a"}, path="/synthetic/optional-groups")
    _post(client, {"name": "b"}, path="/synthetic/optional-groups")

    assert CALLS == ["a", "b"]
    assert not IdempotencyRecord.objects.exists()


def test_validation_problem_is_stored_and_replayed(client):
    key = str(uuid.uuid4())
    first = _post(client, {"name": ""}, key)
    second = _post(client, {"name": ""}, key)

    assert first.status_code == 422
    assert second.status_code == 422
    assert second["Idempotency-Replayed"] == "true"
    assert second.json()["error"]["code"] == first.json()["error"]["code"]


def test_raised_conflict_rolls_back_writes_and_is_replayed(client):
    key = str(uuid.uuid4())
    first = _post(client, {"name": "conflict"}, key)
    second = _post(client, {"name": "conflict"}, key)

    assert first.status_code == 409
    assert first.json()["error"]["code"] == "synthetic_conflict"
    assert second.status_code == 409
    assert second["Idempotency-Replayed"] == "true"
    assert Group.objects.count() == 0
    assert CALLS == ["conflict"]


def test_replayed_error_carries_the_current_request_id(client):
    key = str(uuid.uuid4())
    _post(client, {"name": "conflict"}, key)
    second = client.post(
        "/synthetic/groups",
        {"name": "conflict"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
        HTTP_X_REQUEST_ID="0123456789abcdef0123456789abcdef",
    )

    assert second.json()["error"]["request_id"] == "0123456789abcdef0123456789abcdef"


def test_server_error_is_not_stored_so_the_key_can_be_retried(client):
    key = str(uuid.uuid4())
    first = _post(client, {"name": "crash"}, key)
    second = _post(client, {"name": "crash"}, key)

    assert first.status_code == 500
    assert second.status_code == 500
    assert CALLS == ["crash", "crash"]
    assert not IdempotencyRecord.objects.exists()
    assert Group.objects.count() == 0


def test_expired_record_is_ignored_and_replaced(client):
    key = str(uuid.uuid4())
    with freeze_time(timezone.now() - timedelta(hours=25)):
        _post(client, {"name": "a"}, key)
    Group.objects.all().delete()

    response = _post(client, {"name": "b"}, key)

    assert response.status_code == 201
    assert "Idempotency-Replayed" not in response
    assert CALLS == ["a", "b"]
    stored = IdempotencyRecord.objects.get().response_body
    assert stored is not None
    assert stored["data"]["name"] == "b"


def test_purge_deletes_only_expired_records(client):
    with freeze_time(timezone.now() - timedelta(hours=25)):
        _post(client, {"name": "old"}, str(uuid.uuid4()))
    _post(client, {"name": "new"}, str(uuid.uuid4()))

    assert purge_expired_idempotency_records(batch_size=1) == 1
    assert purge_expired_idempotency_records() == 0
    assert list(IdempotencyRecord.objects.values_list("response_body__data__name", flat=True)) == ["new"]


def test_caller_without_credential_is_400():
    class _Anonymous:
        is_authenticated = False

    class _Request:
        META = {"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())}
        user = _Anonymous()

    with pytest.raises(IdempotencyKeyUnsupported):
        run_idempotent(_Request(), Response, mode="required", render_error=lambda error: None)


def test_contract_declares_header_and_problems():
    contract = _RequiredKeyView.post_contract

    assert contract_idempotency_mode(contract) == "required"
    assert contract_idempotency_mode(_OptionalKeyView.post_contract) == "optional"
    assert contract_idempotency_mode(operation("NoKey", _GroupSerializer, request=_GroupSerializer)) is None
    assert contract.responses.get("bad_request") is not None
    assert contract.responses.get("validation_error") is not None


@pytest.mark.django_db(transaction=True)
def test_same_key_while_first_runs_is_409(user):
    key = str(uuid.uuid4())
    holding = threading.Event()
    release = threading.Event()

    def hold_lock():
        close_old_connections()
        try:
            with transaction.atomic():
                assert try_claim_operation(f"idempotency\0user:{user.pk}\0{key}".encode())
                holding.set()
                release.wait(timeout=10)
        finally:
            connection.close()

    holder = threading.Thread(target=hold_lock)
    holder.start()
    try:
        assert holding.wait(timeout=10)
        api = APIClient()
        api.force_authenticate(user)
        response = _post(api, {"name": "a"}, key)
    finally:
        release.set()
        holder.join(timeout=10)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "request_in_progress"
    assert CALLS == []


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_key_runs_the_write_once(user):
    key = str(uuid.uuid4())
    barrier = threading.Barrier(2)
    statuses: list[int] = []
    replayed: list[bool] = []

    def send():
        close_old_connections()
        try:
            api = APIClient()
            api.force_authenticate(user)
            barrier.wait(timeout=10)
            response = _post(api, {"name": "a"}, key)
            statuses.append(response.status_code)
            replayed.append(response.get("Idempotency-Replayed") == "true")
        finally:
            connection.close()

    threads = [threading.Thread(target=send) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(statuses) in ([201, 201], [201, 409])
    if statuses == [201, 201]:
        assert sorted(replayed) == [False, True]
    assert Group.objects.count() == 1
    assert IdempotencyRecord.objects.count() == 1


def test_database_refuses_a_second_record_for_the_same_key(user):
    from django.db import IntegrityError

    fields = {
        "credential": f"user:{user.pk}",
        "key": str(uuid.uuid4()),
        "method": "POST",
        "path": "/x",
        "request_fingerprint": "0" * 64,
        "status_code": 201,
        "expires_at": timezone.now() + timedelta(hours=1),
    }
    IdempotencyRecord.objects.create(**fields)
    with pytest.raises(IntegrityError), transaction.atomic():
        IdempotencyRecord.objects.create(**fields)


def test_database_refuses_a_server_error_record(user):
    from django.db import IntegrityError

    with pytest.raises(IntegrityError), transaction.atomic():
        IdempotencyRecord.objects.create(
            credential=f"user:{user.pk}",
            key=str(uuid.uuid4()),
            method="POST",
            path="/x",
            request_fingerprint="0" * 64,
            status_code=500,
            expires_at=timezone.now() + timedelta(hours=1),
        )


def test_authorize_runs_before_the_lookup_and_on_replay(client, user):
    key = str(uuid.uuid4())
    assert _post(client, {"name": "a"}, key).status_code == 201
    DENIED.add(user.username)

    replay = _post(client, {"name": "a"}, key)

    assert replay.status_code == 404
    assert "Idempotency-Replayed" not in replay
    assert CALLS == ["a"]


@pytest.mark.parametrize("key", [None, "not-a-uuid"])
def test_object_authorization_answers_before_the_key_check(client, user, key):
    """req CHK-1: object authorization (step 3) wins over a missing or malformed key (step 4)."""
    DENIED.add(user.username)
    assert _post(client, {"name": "a"}, key).status_code == 404
    assert CALLS == []


def test_refused_authorization_is_not_stored(client, user):
    key = str(uuid.uuid4())
    DENIED.add(user.username)
    assert _post(client, {"name": "a"}, key).status_code == 404
    DENIED.clear()

    response = _post(client, {"name": "a"}, key)

    assert response.status_code == 201
    assert "Idempotency-Replayed" not in response


def test_lookup_miss_raised_by_the_write_is_stored_and_replayed(client):
    key = str(uuid.uuid4())
    first = _post(client, {"name": "missing"}, key)
    second = _post(client, {"name": "missing"}, key)

    assert first.status_code == 404
    assert second.status_code == 404
    assert second["Idempotency-Replayed"] == "true"
    assert Group.objects.count() == 0
    assert CALLS == ["missing"]


def test_rate_limited_outcome_is_not_stored(client):
    key = str(uuid.uuid4())
    first = _post(client, {"name": "throttled"}, key)
    second = _post(client, {"name": "throttled"}, key)

    assert first.status_code == 429
    assert "Idempotency-Replayed" not in second
    assert CALLS == ["throttled", "throttled"]
    assert not IdempotencyRecord.objects.exists()


def test_query_string_is_part_of_the_request(client):
    key = str(uuid.uuid4())
    _post(client, {"name": "a"}, key, path="/synthetic/groups?x=1")
    response = _post(client, {"name": "a"}, key, path="/synthetic/groups?x=2")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "idempotency_key_reuse"


def test_idempotent_on_a_contract_without_the_header_is_a_configuration_error(client):
    response = _post(client, {"name": "a"}, str(uuid.uuid4()), path="/synthetic/no-key-groups")

    assert response.status_code == 500
    assert CALLS == []


def test_principal_declared_credential_and_override():
    class _Principal:
        is_authenticated = True
        idempotency_credential = "agent:1234"

    class _NotAUser:
        is_authenticated = True
        pk = 7

    class _Request:
        def __init__(self, principal):
            self.user = principal

    assert request_credential(_Request(_Principal())) == "agent:1234"
    assert request_credential(_Request(_NotAUser())) is None


def test_credential_override_scopes_the_key(client, user):
    key = str(uuid.uuid4())
    response = client.post("/synthetic/groups", {"name": "a"}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert response.status_code == 201

    class _Request:
        META = {"HTTP_IDEMPOTENCY_KEY": key}
        method = "POST"
        path = "/synthetic/groups"
        data = {"name": "a"}
        user = user

        def get_full_path(self):
            return self.path

    calls: list[int] = []

    def handler() -> Response:
        calls.append(1)
        return Response({"ok": True}, status=200)

    outcome = run_idempotent(
        _Request(),
        handler,
        mode="required",
        render_error=lambda error: None,
        credential="agent:override",
    )

    assert outcome.status_code == 200
    assert calls == [1]
    assert set(IdempotencyRecord.objects.values_list("credential", flat=True)) == {f"user:{user.pk}", "agent:override"}


def test_retention_must_be_positive(settings):
    from django.core.exceptions import ImproperlyConfigured

    settings.IDEMPOTENCY_KEY_RETENTION_HOURS = 0
    with pytest.raises(ImproperlyConfigured):
        retention()


def test_parameter_is_documented_with_its_required_flag():
    required = [p for p in _RequiredKeyView.post_contract.parameters if p.name == "Idempotency-Key"]
    optional = [p for p in _OptionalKeyView.post_contract.parameters if p.name == "Idempotency-Key"]

    assert [p.required for p in required] == [True]
    assert [p.required for p in optional] == [False]
    assert required[0].location == "header"


def test_purge_is_scheduled_and_registered():
    from django.conf import settings as django_settings

    from config.celery_app import app

    entry = django_settings.CELERY_BEAT_SCHEDULE["common-purge-expired-idempotency-records"]
    assert entry["task"] == "common.purge_expired_idempotency_records"
    app.loader.import_default_modules()
    assert "common.purge_expired_idempotency_records" in app.tasks
