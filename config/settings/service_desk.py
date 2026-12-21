"""Fail-closed Service Desk Microsoft Teams configuration. Never include the endpoint value in errors."""

from ipaddress import ip_address
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured


def _is_allowed_https_endpoint(endpoint: str, hosts: list[str]) -> bool:
    """HTTPS on port 443, an explicitly allowed host, no credentials or fragment, no private IP literal."""
    try:
        url = urlsplit(endpoint)
        valid = url.scheme == "https" and url.hostname in hosts and url.port in (None, 443)
    except ValueError:
        return False
    valid = valid and not url.username and not url.password and not url.fragment
    host = url.hostname or ""
    if "%" in host:
        return False
    try:
        address = ip_address(host)
    except ValueError:
        return valid  # DNS and rebinding remain an operator egress-policy gate.
    mapped = getattr(address, "ipv4_mapped", None)
    return valid and address.is_global and (mapped is None or mapped.is_global)


def service_desk_settings(env) -> dict:
    """``SERVICE_DESK_TEAMS_WORKFLOW_URL``: a Teams "post to a channel when a webhook request is received" workflow.

    Empty (the default) turns the Teams channel post for new tickets off. When set, its host must be listed in
    ``SERVICE_DESK_TEAMS_ALLOWED_HOSTS``. The URL is a secret: keep it in the environment, never in the repository.
    """
    endpoint = env("SERVICE_DESK_TEAMS_WORKFLOW_URL", default="")
    hosts = env.list("SERVICE_DESK_TEAMS_ALLOWED_HOSTS", default=[])
    if endpoint and not _is_allowed_https_endpoint(endpoint, hosts):
        raise ImproperlyConfigured("Service desk Teams workflow requires HTTPS and an explicitly allowed host.")
    return {"SERVICE_DESK_TEAMS_WORKFLOW_URL": endpoint}
