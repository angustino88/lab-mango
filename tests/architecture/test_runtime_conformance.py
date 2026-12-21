"""Runtime conformance gate: every documented /api/ operation answers hostile-but-harmless probes by the standard.

Logic and the list of probes: ``core/common/openapi/runtime_probes.py``. Mechanism registry: ``docs/api/mechanisms.md``.
Known drift is listed in ``core/common/openapi/runtime_baseline.json``, which may only shrink: a new violation fails
here, and so does a fixed violation that is still listed.

Refresh the baseline after fixing drift (it never adds entries):
``RUNTIME_PROBES_PRUNE=1 uv run pytest tests/architecture/test_runtime_conformance.py``.
"""

from __future__ import annotations

import json
import os
import socket
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from django.core.cache import cache
from django.db import transaction
from rest_framework.test import APIClient

from core.common.openapi import runtime_probes
from tests.factories import UserFactory

pytestmark = [pytest.mark.django_db, pytest.mark.skip_response_contract]


class _Rollback(Exception):
    def __init__(self, response):
        self.response = response


def _sender():
    admin = UserFactory(username="conformance-probe-admin", is_staff=True, is_superuser=True)
    signed_in, anonymous = APIClient(), APIClient()
    signed_in.force_authenticate(user=admin)

    def send(method, path, *, authenticated, query=None, body=None, content_type=None):
        client = signed_in if authenticated else anonymous
        if query:
            path = f"{path}?{urlencode(query)}"
        kwargs = {} if body is None else {"data": body, "content_type": content_type}
        # Rate limits (SEC-10) are not what these probes test; thousands of probes would trip the throttle counters
        # and make answers depend on timing. CHK-1 lets the rate limit answer first, so a fresh counter hides no rule.
        cache.clear()
        # Every probe runs in a savepoint that is always rolled back: a write that gets through changes nothing,
        # and a database error in one probe cannot poison the transaction for the next.
        try:
            with transaction.atomic():
                response = getattr(client, method)(path, **kwargs)
                raise _Rollback(response)
        except _Rollback as rollback:
            response = rollback.response
        return SimpleNamespace(status_code=response.status_code, headers=response.headers, content=response.content)

    return send


class _OutboundBlocked(OSError):
    pass


def _refuse_outbound(original):
    def connect(sock, address):
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and (host in LOCAL_SERVICES or host.startswith("/")):
            return original(sock, address)
        raise _OutboundBlocked(f"runtime probes refuse outbound connections ({address!r})")

    return connect


LOCAL_SERVICES = frozenset({"localhost", "127.0.0.1", "::1"})
"""PostgreSQL and Redis of the test run; every other host is refused while probing."""


def test_every_api_operation_passes_the_runtime_probes(settings, monkeypatch):
    settings.DEBUG_PROPAGATE_EXCEPTIONS = False
    # Probes run real writes as a superuser. The savepoint undoes database changes; this keeps a probe from
    # reaching anything outside the test run (mail, webhooks, identity providers).
    monkeypatch.setattr(socket.socket, "connect", _refuse_outbound(socket.socket.connect))
    document = json.loads(runtime_probes.SCHEMA_PATH.read_text(encoding="utf-8"))
    report = runtime_probes.run(document, _sender())
    found = {violation.key: violation.message for violation in sorted(report.violations)}
    baseline = runtime_probes.load_baseline()
    if os.environ.get("RUNTIME_PROBES_STATUSES"):
        for (probe, status), count in sorted(report.statuses.items()):
            print(f"{probe:16} {status} {count}")

    if os.environ.get("RUNTIME_PROBES_WRITE_BASELINE"):
        runtime_probes.write_baseline(found)
        pytest.skip(f"wrote {len(found)} entries to {runtime_probes.BASELINE_PATH.name}")
    if os.environ.get("RUNTIME_PROBES_PRUNE"):
        runtime_probes.write_baseline(set(found) & baseline)
        baseline = runtime_probes.load_baseline()

    new = sorted(f"{key}: {message}" for key, message in found.items() if key not in baseline)
    fixed = sorted(baseline - set(found))
    assert not new, (
        "New runtime violations of the API standards (fix the endpoint with the shared mechanism named in "
        "docs/api/mechanisms.md; never extend the baseline):\n" + "\n".join(new)
    )
    assert not fixed, (
        f"Fixed violations are still listed in {runtime_probes.BASELINE_PATH.name}; remove them so the baseline "
        "only shrinks (RUNTIME_PROBES_PRUNE=1):\n" + "\n".join(fixed)
    )
