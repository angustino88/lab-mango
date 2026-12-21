"""The project default parser: JSON objects only (req SAF-3, SAF-4, BDY-2, BDY-3, BDY-4, BDY-5)."""

import json

import pytest
from django.test import override_settings
from django.utils.module_loading import import_string
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView

from core.common.api.strict_json import StandardJSONParser, StrictObjectJSONParser


class Echo(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = []

    def post(self, request):
        return Response({"keys": sorted(request.data)})


def _post(body: bytes, content_type: str = "application/json"):
    request = APIRequestFactory().generic("POST", "/echo", body, content_type=content_type)
    return Echo.as_view()(request)


def test_default_parser_is_the_standard_json_parser():
    assert Echo().get_parsers()[0].__class__ is StandardJSONParser
    assert len(Echo().get_parsers()) == 1


def test_json_object_is_accepted():
    response = _post(b'{"name": "x"}')
    assert response.status_code == 200
    assert response.data == {"keys": ["name"]}


@pytest.mark.parametrize(
    "content_type,body",
    [
        ("application/x-www-form-urlencoded", b"name=x"),
        (
            "multipart/form-data; boundary=zz",
            b'--zz\r\nContent-Disposition: form-data; name="a"\r\n\r\n1\r\n--zz--\r\n',
        ),
        ("text/plain", b"x"),
        ("application/xml", b"<x/>"),
        ("application/json; charset=latin-1", b"{}"),
    ],
)
def test_non_json_media_types_answer_415(content_type, body):
    response = _post(body, content_type)
    assert response.status_code == 415
    assert response.data["error"]["code"] == "unsupported_media_type"


@pytest.mark.parametrize(
    "body",
    [
        b"[1]",  # BDY-2 bare array
        b"null",  # BDY-2 scalar
        b'{"a": 1, "a": 2}',  # BDY-4 duplicate key
        b'{"a": {"b": 1, "b": 2}}',  # BDY-4 duplicate key at depth
        "\ufeff{}".encode(),  # BDY-4 byte order mark
        b'{"a": NaN}',  # BDY-3 non-finite number
        b"{'a': 1}",  # BDY-3 single quotes
        b'{"a": 1,}',  # BDY-3 trailing comma
    ],
)
def test_ambiguous_or_invalid_json_answers_400(body):
    response = _post(body)
    assert response.status_code == 400
    assert response.data["error"]["code"] == "malformed_request"


def test_nesting_deeper_than_32_answers_400():
    assert _post(b'{"a":' * 33 + b"1" + b"}" * 33).status_code == 400


def test_body_over_one_mebibyte_answers_413():
    body = json.dumps({"a": "x" * (1024 * 1024)}).encode()
    response = _post(body)
    assert response.status_code == 413
    assert response.data["error"]["code"] == "payload_too_large"


def test_body_just_under_the_limit_is_accepted():
    body = json.dumps({"a": "x" * (1024 * 1024 - 20)}).encode()
    assert _post(body).status_code == 200


@pytest.mark.django_db
@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
def test_login_answers_400_for_a_bare_array_not_422():
    # The per-username throttle used to swallow the ParseError, so the view validated an empty body (422).
    response = APIClient().generic("POST", "/api/login", b"[1]", content_type="application/json")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "malformed_request"


def test_strict_parser_answers_413_past_its_own_limit():
    class Strict(Echo):
        parser_classes = [StrictObjectJSONParser]

    body = json.dumps({"a": "x" * 300_000}).encode()
    request = APIRequestFactory().generic("POST", "/echo", body, content_type="application/json")
    response = Strict.as_view()(request)
    assert response.status_code == 413
    assert response.data["error"]["code"] == "payload_too_large"


@pytest.mark.django_db
@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
@pytest.mark.parametrize(
    "body,status",
    [
        (json.dumps({"username": "x" * (3 * 1024 * 1024)}).encode(), 413),  # past DATA_UPLOAD_MAX_MEMORY_SIZE too
        (b'{"a":' * 33 + b"1" + b"}" * 33, 400),
        (b"[" * 200_000 + b"]" * 200_000, 400),  # would overflow json.loads recursion
    ],
    ids=["3-mib", "depth-33", "depth-200000"],
)
def test_login_throttle_lets_parse_errors_through(body, status):
    response = APIClient().generic("POST", "/api/login", body, content_type="application/json")
    assert response.status_code == status


@pytest.mark.parametrize(
    "view_class",
    [
        "core.labs.features.procurement.api.views.RequisitionDocumentListCreateAPIView",
        "core.labs.features.procurement.api.views.GoodsDeliveryRecordAPIView",
        "core.labs.features.maintenance.api.views.ServiceRecordAttachCertificateAPIView",
        "core.service_desk.features.tickets.api.views.TicketAttachmentListCreateAPIView",
    ],
)
def test_upload_views_accept_multipart_only(view_class):
    # req SAF-3, UPL: a form-encoded body cannot carry the file, so it answers 415.
    assert import_string(view_class).parser_classes == [MultiPartParser]


def test_django_upload_limit_answers_413_in_the_standard_envelope():
    from django.core.exceptions import RequestDataTooBig

    from core.common.api.exceptions import api_exception_handler

    request = APIRequestFactory().post("/echo")
    response = api_exception_handler(RequestDataTooBig("too big"), {"request": request})
    assert response.status_code == 413
    assert response.data["error"]["code"] == "payload_too_large"
