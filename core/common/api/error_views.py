"""Django error handlers that answer API routes with the standard error envelope (ERR-1, ERR-8).

DRF views already render their errors through ``core.common.api.exceptions.api_exception_handler``. These
handlers cover what never reaches a DRF view: an unknown route, a path whose converter rejects the value
(``/api/labs/equipment/abc``), and an exception raised outside a view. API paths get the JSON envelope with
``X-Request-ID``; every other path (admin, profile pages) keeps Django's default HTML page.
"""

from collections.abc import Callable
from typing import Any

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views import defaults

from .correlation import REQUEST_ID_HEADER, get_request_id

# Machine clients: the REST API, the internal routing sync API, the agent API and the health probes.
API_PATH_PREFIXES = ("/api/", "/internal/", "/agent/", "/health/")

_ERRORS: dict[int, tuple[str, str]] = {
    400: ("malformed_request", "The request is invalid."),
    403: ("permission_denied", "You do not have permission to perform this action."),
    404: ("not_found", "The requested resource was not found."),
    500: ("internal_error", "An unexpected error occurred."),
}


def is_api_request(request: HttpRequest) -> bool:
    """True for requests to an API mount, where callers expect JSON."""
    path = request.path or ""
    return path.startswith(API_PATH_PREFIXES) or path in {prefix.rstrip("/") for prefix in API_PATH_PREFIXES}


def error_envelope_response(request: HttpRequest, status_code: int) -> JsonResponse:
    """The ERR-1 envelope for ``status_code``, with the request id in the body and the header."""
    code, message = _ERRORS[status_code]
    request_id = get_request_id(request)
    response = JsonResponse(
        {"error": {"code": code, "message": message, "details": [], "request_id": request_id}},
        status=status_code,
    )
    response[REQUEST_ID_HEADER] = request_id
    response["Cache-Control"] = "no-store"
    return response


def _api_or_default(status_code: int, default: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    def handler(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if is_api_request(request):
            return error_envelope_response(request, status_code)
        return default(request, *args, **kwargs)

    handler.__name__ = f"api_error_{status_code}"
    return handler


bad_request = _api_or_default(400, defaults.bad_request)
permission_denied = _api_or_default(403, defaults.permission_denied)
page_not_found = _api_or_default(404, defaults.page_not_found)
server_error = _api_or_default(500, defaults.server_error)

__all__ = (
    "API_PATH_PREFIXES",
    "bad_request",
    "error_envelope_response",
    "is_api_request",
    "page_not_found",
    "permission_denied",
    "server_error",
)
