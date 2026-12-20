"""Fail-closed configuration of the shared Teams flow. Never include the endpoint value in errors.

``NOTIFICATIONS_TEAMS_WORKFLOW_URL``: the Power Automate flow that receives every Teams message other features
queue through ``core.websocket.public.queue_teams_message`` (monitoring, telemetry, licenses, procurement,
equipment loans, storage quota). Empty (the default) turns it off and nothing is queued. When set, its host
must be listed in ``NOTIFICATIONS_TEAMS_ALLOWED_HOSTS`` and private chats need
``NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID`` (the Microsoft Entra tenant whose verified identities may receive
them). ``NOTIFICATIONS_APP_URL`` is the Lab Mango web address used for card buttons (optional).
"""

from urllib.parse import urlsplit
from uuid import UUID

from django.core.exceptions import ImproperlyConfigured

from .service_desk import _is_allowed_https_endpoint


def notifications_teams_settings(env) -> dict:
    endpoint = env("NOTIFICATIONS_TEAMS_WORKFLOW_URL", default="")
    hosts = env.list("NOTIFICATIONS_TEAMS_ALLOWED_HOSTS", default=[])
    raw_tenant = env("NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID", default="")
    tenant = None
    if raw_tenant:
        try:
            tenant = UUID(raw_tenant)
        except ValueError:
            raise ImproperlyConfigured("Notifications Teams tenant must be a UUID.") from None
    if endpoint:
        if not _is_allowed_https_endpoint(endpoint, hosts):
            raise ImproperlyConfigured("Notifications Teams workflow requires HTTPS and an explicitly allowed host.")
        if tenant is None:
            raise ImproperlyConfigured("Notifications Teams workflow requires an expected tenant UUID.")
    app_url = str(env("NOTIFICATIONS_APP_URL", default="") or "").strip().rstrip("/")
    if app_url:
        parts = urlsplit(app_url)
        if parts.scheme not in ("https", "http") or not parts.hostname or parts.query or parts.fragment:
            raise ImproperlyConfigured("NOTIFICATIONS_APP_URL must be the Lab Mango web address, e.g. https://host.")
    interval = env.float("NOTIFICATIONS_TEAMS_DELIVER_INTERVAL_SECONDS", default=30.0)
    if not 10 <= interval <= 300:
        raise ImproperlyConfigured("NOTIFICATIONS_TEAMS_DELIVER_INTERVAL_SECONDS must be between 10 and 300.")
    return {
        "NOTIFICATIONS_TEAMS_WORKFLOW_URL": endpoint,
        "NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID": tenant,
        "NOTIFICATIONS_APP_URL": app_url,
        "NOTIFICATIONS_TEAMS_DELIVER_INTERVAL_SECONDS": interval,
    }
