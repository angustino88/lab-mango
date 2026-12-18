"""Technical HTTP middleware for API responses (BREACH-safe GZip compression, caching headers)."""

from __future__ import annotations

from django.http import HttpResponseNotModified
from django.middleware.gzip import GZipMiddleware
from django.utils.deprecation import MiddlewareMixin

from core.common.cache import compute_body_etag, etag_matches

from .error_views import is_api_request

# Endpoints that return bearer/refresh tokens, CSRF secrets, or auth credentials in the body
# are excluded from HTTP compression to mitigate BREACH side-channel attacks.
_AUTH_EXCLUDED_PREFIXES = (
    "/api/aad-login",
    "/api/refresh-token",
    "/api/logout",
    "/api/csrf-token",
    "/api/token",
    "/api/auth/",
)


class SafeGZipMiddleware(GZipMiddleware):
    """GZipMiddleware that skips compression on auth/token endpoints."""

    def process_response(self, request, response):
        path = getattr(request, "path", "") or ""
        if any(path.startswith(prefix) for prefix in _AUTH_EXCLUDED_PREFIXES):
            return response
        return super().process_response(request, response)


# Headers a 304 repeats from the full response (RFC 9110 15.4.5).
_NOT_MODIFIED_HEADERS = ("ETag", "Cache-Control", "Vary", "Content-Language")


class ApiCacheHeadersMiddleware(MiddlewareMixin):
    """Default caching headers for API responses (CCH-1, CCH-2, CCH-5).

    A response that already states ``Cache-Control`` or ``ETag`` keeps it, so views that decide for
    themselves (auth tokens, the read cache, options) are unchanged. Otherwise, on API paths:

    - errors and non-GET responses get ``Cache-Control: no-store``;
    - successful ``GET``/``HEAD`` responses get ``Cache-Control: private, no-cache``;
    - a ``200`` JSON ``GET``/``HEAD`` response gets a strong ``ETag`` over its body, and a matching
      ``If-None-Match`` turns it into a ``304`` with no body.

    It sits inside ``SafeGZipMiddleware`` so the tag is taken over the uncompressed body; GZip then
    weakens it, as Django does for any strong tag on a compressed body.
    """

    def process_response(self, request, response):
        if not is_api_request(request):
            return response
        method = (request.method or "").upper()
        readable = method in {"GET", "HEAD"}
        if "Cache-Control" not in response:
            success = response.status_code < 400
            response["Cache-Control"] = "private, no-cache" if readable and success else "no-store"
        if not readable or response.status_code != 200 or response.streaming or "ETag" in response:
            return response
        if response.has_header("Content-Encoding"):
            return response
        content_type = response.get("Content-Type", "")
        if not content_type.split(";", 1)[0].strip().endswith("json"):
            return response
        etag = compute_body_etag(response.content)
        response["ETag"] = etag
        if etag_matches(request.headers.get("If-None-Match"), etag):
            not_modified = HttpResponseNotModified()
            for header in _NOT_MODIFIED_HEADERS:
                if header in response:
                    not_modified[header] = response[header]
            return not_modified
        return response
