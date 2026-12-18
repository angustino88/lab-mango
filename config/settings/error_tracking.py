"""Error tracking with a self-hosted GlitchTip, through the Sentry SDK (docs/proposals/error-tracking-glitchtip.md).

Off unless ``SENTRY_DSN`` is set. The Django and Celery integrations report unhandled errors; the logging
integration turns ``logger.error`` and ``logger.exception`` records into events. The API's exception handler
answers unexpected errors itself and logs them with ``logger.exception``, so they arrive that way.

What is sent is restricted on purpose (AGENTS.md rule 9): no user identity, cookies, request bodies, SQL
parameters, task arguments or local variables, and only a few harmless request headers. Stack traces carry file,
function and source lines only. Logs still go to Loki as before; this does not replace them.
"""

from typing import Any

import environ

# Request headers worth seeing on an error; everything else is dropped. The SDK filters sensitive names
# (auth, token, cookie, session, ...) even inside an allowlist.
ALLOWED_REQUEST_HEADERS = ("user-agent", "content-type", "content-length", "accept", "x-request-id")

# Loggers whose ERROR records are expected noise, not defects: host-header scanners hitting the server.
IGNORED_LOGGERS = ("django.security.DisallowedHost",)


def error_tracking_options(env: environ.Env) -> dict[str, Any] | None:
    """Return ``sentry_sdk.init`` keyword arguments, or ``None`` when no DSN is configured."""
    dsn = env.str("SENTRY_DSN", default="")
    if not dsn:
        return None
    return {
        "dsn": dsn,
        "environment": env.str("SENTRY_ENVIRONMENT", default="production"),
        "release": env.str("SENTRY_RELEASE", default="") or None,
        # Performance tracing is off by default: GlitchTip is used for errors, Grafana for metrics.
        "traces_sample_rate": env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.0),
        "data_collection": {
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {"request": {"mode": "allowlist", "terms": list(ALLOWED_REQUEST_HEADERS)}},
            "http_bodies": [],
            "url_query_params": {"mode": "denylist"},
            "database_query_data": False,
            "queues": False,
            "stack_frame_variables": False,
        },
        "max_breadcrumbs": 50,
    }


def init_error_tracking(env: environ.Env) -> bool:
    """Start the SDK when configured; return whether it started. A malformed DSN fails start-up, like other settings."""
    options = error_tracking_options(env)
    if options is None:
        return False

    import sentry_sdk
    from sentry_sdk.integrations.logging import ignore_logger

    sentry_sdk.init(**options)
    backend_id = env.str("BACKEND_ID", default="")
    if backend_id:
        # Departments share one GlitchTip project per environment; the tag tells them apart.
        # The global scope reaches every request and task, whichever thread or event loop runs it.
        sentry_sdk.get_global_scope().set_tag("backend_id", backend_id)
    for logger_name in IGNORED_LOGGERS:
        ignore_logger(logger_name)
    return True
