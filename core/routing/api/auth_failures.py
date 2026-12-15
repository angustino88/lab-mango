"""Failed-authentication budget and audit log for the internal routing sync API (AUTH-9, section 10.5).

Every ``401``/``403`` on ``/internal/*`` is counted per client address in a fixed window
(``DEFAULT_THROTTLE_RATES["routing_sync_auth_failure"]``, default ``20/min``) and logged with
``request_id``, source, status and reason, never the credential.

Past the budget:

* a failing request answers ``429 rate_limited`` with ``Retry-After`` instead of ``401``/``403``;
* a token signed by an unknown key no longer makes the backend fetch Entra's signing keys.

A valid credential is always accepted, even from an address over its budget. The client address can come
from forwarded headers, so a lockout could be used to shut the Router out by spoofing its address; and a
256-bit static token or an Entra signature cannot be guessed, so a lockout would add no protection.

Cache outage: counting falls back to a process-local window (``LocalWindowCounter``), so the budget then
applies per worker and the API stays available.
"""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle

from core.common.api.throttling import LocalWindowCounter, client_ip
from core.common.cache import cache_available, is_cache_outage, record_cache_failure

logger = logging.getLogger(__name__)

SCOPE = "routing_sync_auth_failure"
DEFAULT_RATE = "20/min"

_local_counter = LocalWindowCounter()


def _rate() -> tuple[int, int]:
    rate = api_settings.DEFAULT_THROTTLE_RATES.get(SCOPE) or DEFAULT_RATE
    num, duration = SimpleRateThrottle.parse_rate(None, rate)  # type: ignore[arg-type]
    if num is None or duration is None:
        raise ImproperlyConfigured(f"Invalid throttle rate for {SCOPE!r}: {rate!r}")
    return num, duration


def _key(request: Any, now: float, duration: int) -> tuple[str, int]:
    window = int(now // duration)
    digest = hashlib.sha256(client_ip(request).encode()).hexdigest()
    return f"routing-sync:auth-failures:{digest}:{window}", window


def exceeded(request: Any) -> bool:
    """Whether the caller's address has used up its failure budget in the current window."""
    limit, duration = _rate()
    key, window = _key(request, time.time(), duration)
    if not cache_available():
        return _local_counter.peek(key, window) >= limit
    try:
        count = cache.get(key) or 0
    except Exception as exc:
        if not is_cache_outage(exc):
            raise
        record_cache_failure()
        return _local_counter.peek(key, window) >= limit
    return int(count) >= limit


def record(request: Any, *, status_code: int, reason: str, request_id: str) -> int | None:
    """Count one failure and log it. Returns the ``Retry-After`` seconds when the budget is exceeded."""
    limit, duration = _rate()
    now = time.time()
    key, window = _key(request, now, duration)
    count = _increment(key, window=window, timeout=duration + 1)
    over = count > limit
    # Log every failure within the budget and the first one past it, so an attack cannot flood the logs.
    if count <= limit + 1:
        logger.warning(
            "Routing sync authentication failed.",
            extra={
                "request_id": request_id,
                "client_ip": client_ip(request),
                "status_code": status_code,
                "reason": reason,
                "failures_in_window": count,
                "rate_limited": over,
            },
        )
    if not over:
        return None
    return max(1, int((window + 1) * duration - now + 0.999))


def _increment(key: str, *, window: int, timeout: int) -> int:
    if not cache_available():
        return _local_counter.increment(key, window)
    try:
        cache.add(key, 0, timeout=timeout)
        try:
            return int(cache.incr(key))
        except ValueError:
            # The key expired between add and incr; start the window again.
            cache.add(key, 0, timeout=timeout)
            return int(cache.incr(key))
    except Exception as exc:
        if not is_cache_outage(exc):
            raise
        record_cache_failure()
        logger.warning(
            "Routing sync failure budget: cache unavailable; counting in process-local window.",
            extra={"error_type": type(exc).__name__},
        )
        return _local_counter.increment(key, window)


def reset_local_counters() -> None:
    """Forget process-local counts (tests)."""
    _local_counter.clear()
