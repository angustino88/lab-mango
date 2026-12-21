"""Post queued Teams messages to the shared Power Automate flow.

One row per claim with ``SKIP LOCKED`` and a 120-second lease; the HTTP post runs outside any transaction and
completion is fenced by the lease token, so two workers never send the same row. Five attempts with backoff;
408/425/429/5xx and network errors retry, other answers fail at once. Private chats go only to a verified
Microsoft Entra identity (``core.users.public.resolve_teams_recipient``); without one the row is skipped.
Logs carry counts and codes only, never URLs, recipients or bodies.
"""

import logging
import random
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from django.conf import settings
from django.utils import timezone

from core.common.notifications import (
    DeliveryOutcome,
    DeliveryState,
    calculate_backoff_delay,
    claim_leased_record,
    complete_leased_record,
    reap_expired_records,
    verify_lease_ownership,
)
from core.infrastructure.teams.service import (
    TeamsPostCode,
    TeamsPostResult,
    TeamsProxyPolicy,
    post_teams_json,
    protect_workflow_logs,
)
from core.users.public import resolve_teams_recipient
from core.websocket.contracts import TeamsAudience
from core.websocket.models import TeamsMessage

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.0"
MAX_ATTEMPTS = 5
LEASE_SECONDS = 120
RETENTION = timedelta(days=30)
PURGE_BATCH = 500
# One post takes at most 8 s (3 s connect + 5 s read); the task's soft limit is 80 s.
BATCH_BUDGET_SECONDS = 60.0


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def flow_body(row: TeamsMessage, *, recipient: Any | None) -> dict[str, Any]:
    """The JSON the flow receives (``docs/power-automate-payload.schema.json``)."""
    return {
        "schema_version": SCHEMA_VERSION,
        "message_id": str(row.pk),
        "event_id": str(row.event_id),
        "event_type": row.event_type,
        "occurred_at": _iso(row.created_at),
        "audience": row.audience,
        "recipient": (
            {"tenant_id": str(recipient.tenant_id), "object_id": str(recipient.object_id)} if recipient else None
        ),
        "channel": row.channel or None,
        "time_zone": settings.TIME_ZONE,
        **row.body,
    }


def _outcome(result: TeamsPostResult) -> DeliveryOutcome:
    if result.sent:
        return DeliveryOutcome("sent", "accepted")
    if result.retryable:
        code = "network_transient" if result.code is TeamsPostCode.RETRYABLE_TRANSPORT else "http_transient"
        return DeliveryOutcome("retry", code)
    code = "transport_configuration" if result.code is TeamsPostCode.REQUEST_FAILED else "http_permanent"
    return DeliveryOutcome("failed", code)


def send(row: TeamsMessage) -> DeliveryOutcome:
    url = getattr(settings, "NOTIFICATIONS_TEAMS_WORKFLOW_URL", "")
    if not url:
        return DeliveryOutcome("skipped", "teams_disabled")
    recipient = None
    if row.audience == TeamsAudience.USER.value:
        if row.recipient_id is None:  # excluded by the teams_message_one_destination constraint
            return DeliveryOutcome("skipped", "teams_identity_unavailable")
        recipient = resolve_teams_recipient(
            user_id=row.recipient_id,
            expected_tenant_id=getattr(settings, "NOTIFICATIONS_TEAMS_EXPECTED_TENANT_ID", None),
        )
        if recipient is None:
            return DeliveryOutcome("skipped", "teams_identity_unavailable")
    protect_workflow_logs()
    result = post_teams_json(
        url, flow_body(row, recipient=recipient), timeout=(3.0, 5.0), proxy_policy=TeamsProxyPolicy.DISABLED
    )
    return _outcome(result)


def purge_finished(*, now: datetime) -> int:
    """Delete up to ``PURGE_BATCH`` rows finished more than ``RETENTION`` ago."""
    ids = list(
        TeamsMessage.objects.filter(finished_at__lt=now - RETENTION)
        .order_by("finished_at")
        .values_list("pk", flat=True)[:PURGE_BATCH]
    )
    return TeamsMessage.objects.filter(pk__in=ids).delete()[0] if ids else 0


def deliver_teams_messages(*, limit: int = 20, budget_seconds: float = BATCH_BUDGET_SECONDS) -> dict[str, int]:
    """Send up to ``limit`` queued messages; return counts per outcome. Safe to run concurrently.

    Stops claiming after ``budget_seconds`` so a batch of slow posts ends before the task's soft time limit
    and never leaves a row leased mid-send.
    """
    started = time.monotonic()
    counts = {"claimed": 0, "sent": 0, "retry": 0, "skipped": 0, "failed": 0, "expired": 0, "fenced": 0}
    queryset = TeamsMessage.objects.all()
    counts["expired"] += reap_expired_records(queryset, now=timezone.now())
    for _ in range(max(1, min(limit, 100))):
        if time.monotonic() - started > budget_seconds:
            break
        row = claim_leased_record(queryset, now=timezone.now(), lease_seconds=LEASE_SECONDS, max_attempts=MAX_ATTEMPTS)
        if row is None:
            break
        counts["claimed"] += 1
        if row.state in (DeliveryState.FAILED.value, DeliveryState.EXPIRED.value):  # finalized by the claim
            counts[row.state] += 1
            continue
        if not verify_lease_ownership(row, token=row.lease_token, now=timezone.now()):
            counts["fenced"] += 1
            continue
        outcome = send(row)
        backoff = (
            calculate_backoff_delay(attempt=row.attempts, jitter=random.random()) if outcome.state == "retry" else None
        )
        if not complete_leased_record(
            queryset, row=row, outcome=outcome, now=timezone.now(), max_attempts=MAX_ATTEMPTS, backoff_delay=backoff
        ):
            counts["fenced"] += 1
            continue
        counts["failed" if outcome.state == "retry" and row.attempts >= MAX_ATTEMPTS else outcome.state] += 1
    purge_finished(now=timezone.now())
    logger.info("teams_delivery_batch counts=%s", counts)
    return counts


__all__ = ["deliver_teams_messages", "flow_body", "purge_finished", "send"]
