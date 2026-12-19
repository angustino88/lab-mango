"""Default caching headers on API responses (response standard CCH-1, CCH-2, CCH-5; audit A-29, A-03)."""

from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import RequestFactory

from core.common.api.middleware import ApiCacheHeadersMiddleware
from core.common.cache import compute_body_etag

factory = RequestFactory()


def _run(request, response):
    return ApiCacheHeadersMiddleware(lambda request: response)(request)


def test_successful_api_get_is_private_no_cache_with_a_strong_etag():
    body = {"data": {"id": 1}}
    response = _run(factory.get("/api/labs/equipment/1"), JsonResponse(body))

    assert response.status_code == 200
    assert response["Cache-Control"] == "private, no-cache"
    assert response["ETag"] == compute_body_etag(response.content)
    assert not response["ETag"].startswith("W/")


def test_matching_if_none_match_returns_304_without_a_body():
    first = _run(factory.get("/api/labs/equipment/1"), JsonResponse({"data": {"id": 1}}))
    request = factory.get("/api/labs/equipment/1", HTTP_IF_NONE_MATCH=first["ETag"])
    response = _run(request, JsonResponse({"data": {"id": 1}}, headers={"Vary": "Accept-Language"}))

    assert response.status_code == 304
    assert response.content == b""
    assert response["ETag"] == first["ETag"]
    assert response["Cache-Control"] == "private, no-cache"
    assert response["Vary"] == "Accept-Language"


def test_a_stale_if_none_match_gets_the_full_body():
    request = factory.get("/api/labs/equipment/1", HTTP_IF_NONE_MATCH='"old"')
    response = _run(request, JsonResponse({"data": {"id": 1}}))

    assert response.status_code == 200
    assert response.content


def test_errors_and_writes_are_no_store_without_an_etag():
    error = _run(factory.get("/api/labs/equipment/1"), JsonResponse({"error": {}}, status=404))
    created = _run(factory.post("/api/labs/equipment"), JsonResponse({"data": {"id": 1}}, status=201))
    patched = _run(factory.patch("/api/labs/equipment/1"), JsonResponse({"data": {"id": 1}}))

    for response in (error, created, patched):
        assert response["Cache-Control"] == "no-store"
        assert "ETag" not in response


def test_headers_a_view_set_itself_are_kept():
    own = JsonResponse({"data": []}, headers={"Cache-Control": "public, max-age=60", "ETag": '"view"'})
    response = _run(factory.get("/api/labs/equipment/options", HTTP_IF_NONE_MATCH='"view"'), own)

    assert response.status_code == 200
    assert response["Cache-Control"] == "public, max-age=60"
    assert response["ETag"] == '"view"'


def test_non_json_streaming_and_non_api_responses_get_no_etag():
    image = _run(factory.get("/api/labs/equipment/1/image"), HttpResponse(b"png", content_type="image/png"))
    stream = _run(
        factory.get("/api/labs/export"), StreamingHttpResponse(iter([b"{}"]), content_type="application/json")
    )
    page = _run(factory.get("/profile/"), HttpResponse(b"<html></html>"))

    assert "ETag" not in image and image["Cache-Control"] == "private, no-cache"
    assert "ETag" not in stream
    assert "ETag" not in page and "Cache-Control" not in page
