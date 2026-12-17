"""Liveness and readiness probes (docs/api/response-standard.md OBS-4, golden example Q).

Both answer without authentication and expose no internal detail. Readiness checks PostgreSQL only:
the API keeps serving while Redis is down (docs/proposals/redis-outage-and-auth-throttles.md), so a Redis
outage must not take every instance out of the load balancer.
"""

import logging

from django.db import Error as DatabaseError
from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from core.common.api.correlation import REQUEST_ID_HEADER, get_request_id

logger = logging.getLogger(__name__)

NOT_READY_RETRY_AFTER_SECONDS = "60"


def is_database_ready() -> bool:
    """Run ``SELECT 1``; bounded by the connect and pool timeouts in ``config/settings/database.py``."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError as exc:
        logger.warning("Readiness check failed: database unavailable", extra={"error_type": type(exc).__name__})
        return False
    return True


def _status_response(request: HttpRequest, value: str, label: str) -> JsonResponse:
    response = JsonResponse({"data": {"status": {"value": value, "label": label}}})
    response[REQUEST_ID_HEADER] = get_request_id(request)
    return response


def _not_ready_response(request: HttpRequest) -> JsonResponse:
    request_id = get_request_id(request)
    response = JsonResponse(
        {
            "error": {
                "code": "service_unavailable",
                "message": "The service is temporarily unavailable.",
                "details": [],
                "request_id": request_id,
            }
        },
        status=503,
    )
    response[REQUEST_ID_HEADER] = request_id
    response["Retry-After"] = NOT_READY_RETRY_AFTER_SECONDS
    return response


@never_cache
@require_safe
def live(request: HttpRequest) -> JsonResponse:
    """The process answers HTTP. Checks no dependency, so a database outage never restarts the process."""
    return _status_response(request, "live", "Live")


@never_cache
@require_safe
def ready(request: HttpRequest) -> JsonResponse:
    """The instance can serve API traffic: PostgreSQL answers."""
    if not is_database_ready():
        return _not_ready_response(request)
    return _status_response(request, "ready", "Ready")


@never_cache
def legacy_ready(request: HttpRequest) -> HttpResponse:
    """``/ready``: the same check as ``/health/ready``, with the plain ``OK`` body and any HTTP method, as this route always had."""
    if not is_database_ready():
        response = HttpResponse("Service Unavailable", status=503, content_type="text/plain")
        response["Retry-After"] = NOT_READY_RETRY_AFTER_SECONDS
        return response
    return HttpResponse("OK", status=200)
