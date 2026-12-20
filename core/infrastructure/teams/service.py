import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class _DropConnectionPoolLogs(logging.Filter):
    """urllib3 DEBUG lines include the request target, which for a workflow URL carries its signature."""

    def filter(self, record: logging.LogRecord) -> bool:
        return False


_DROP_CONNECTION_POOL_LOGS = _DropConnectionPoolLogs()


def protect_workflow_logs() -> None:
    """Never log urllib3 connection-pool lines, so a signed workflow URL cannot reach the logs."""
    for name in ("urllib3.connectionpool", "requests.packages.urllib3.connectionpool"):
        pool_logger = logging.getLogger(name)
        if _DROP_CONNECTION_POOL_LOGS not in pool_logger.filters:
            pool_logger.addFilter(_DROP_CONNECTION_POOL_LOGS)


class TeamsPostCode(str, Enum):
    """Stable outcome codes for a Teams webhook POST."""

    ACCEPTED = "accepted"
    HTTP_FAILED = "http_failed"
    RETRYABLE_HTTP = "retryable_http"
    RETRYABLE_TRANSPORT = "retryable_transport"
    REQUEST_FAILED = "request_failed"


class TeamsProxyPolicy(str, Enum):
    """Select whether the request may use process proxy settings."""

    DISABLED = "disabled"
    EXPLICIT = "explicit"


@dataclass(frozen=True, slots=True)
class TeamsPostResult:
    sent: bool
    retryable: bool
    code: TeamsPostCode
    status_code: int | None = None


def post_teams_json(
    url: str,
    payload: Mapping[str, Any],
    timeout: tuple[float, float] = (3.0, 5.0),
    proxy_policy: TeamsProxyPolicy | str = TeamsProxyPolicy.DISABLED,
) -> TeamsPostResult:
    """Make one bounded JSON POST and report a sanitized outcome."""
    try:
        policy = TeamsProxyPolicy(proxy_policy)
    except ValueError:
        raise ValueError(f"Unsupported Teams proxy policy: {proxy_policy!r}") from None

    proxies = None
    if policy is TeamsProxyPolicy.EXPLICIT:
        configured_proxies = {
            "http": getattr(settings, "HTTP_PROXY", None),
            "https": getattr(settings, "HTTPS_PROXY", None),
        }
        proxies = {scheme: proxy for scheme, proxy in configured_proxies.items() if proxy}

    result: TeamsPostResult
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=timeout,
                proxies=proxies,
                allow_redirects=False,
                stream=True,
            )
            try:
                status_code = response.status_code
                if 200 <= status_code < 300:
                    result = TeamsPostResult(True, False, TeamsPostCode.ACCEPTED, status_code)
                elif status_code in {408, 425, 429} or 500 <= status_code < 600:
                    result = TeamsPostResult(False, True, TeamsPostCode.RETRYABLE_HTTP, status_code)
                else:
                    result = TeamsPostResult(False, False, TeamsPostCode.HTTP_FAILED, status_code)
            finally:
                response.close()
    except requests.Timeout, requests.ConnectionError:
        result = TeamsPostResult(False, True, TeamsPostCode.RETRYABLE_TRANSPORT)
    except requests.RequestException:
        result = TeamsPostResult(False, False, TeamsPostCode.REQUEST_FAILED)

    if not result.sent:
        logger.warning("Teams webhook POST outcome: code=%s status=%s", result.code.value, result.status_code)
    return result
