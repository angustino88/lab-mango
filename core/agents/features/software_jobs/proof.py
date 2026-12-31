"""Proof that this application accepted a job, like ``request_mac`` of a command.

Whoever can only write to the database cannot make up a job or change one: a job without its proof never becomes a
command, and nobody can ask for it again. A job that was given up keeps a second kind of proof, which says that it was
asked for but does not start it. A cancelled one keeps none. Whoever saved a copy of a row can still put that back.
"""

from __future__ import annotations

import json
from datetime import UTC

from django.utils.crypto import constant_time_compare, salted_hmac

from core.agents.models import SoftwareJob, SoftwareJobStatus

_REQUEST = "core.agents.software_jobs.request"
_GIVEN_UP = "core.agents.software_jobs.given_up"


def job_mac(job: SoftwareJob) -> str:
    return _mac(job, _REQUEST)


def given_up_mac(job: SoftwareJob) -> str:
    return _mac(job, _GIVEN_UP, job.result_code)


def may_start(job: SoftwareJob) -> bool:
    return constant_time_compare(job.request_mac, job_mac(job))


def was_requested(job: SoftwareJob) -> bool:
    """Whether somebody asked for a job here that has ended, and did not cancel it."""
    if job.status == SoftwareJobStatus.NOT_STARTED:
        return constant_time_compare(job.request_mac, given_up_mac(job))
    return job.status == SoftwareJobStatus.STARTED and may_start(job)


def _mac(job: SoftwareJob, salt: str, *more: str) -> str:
    batch = job.batch
    value = [
        str(job.pk),
        str(job.batch_id),
        job.agent_id,
        job.position,
        job.action,
        job.package_name,
        job.version,
        batch.override_active_session,
        job.override_booking_id,
        batch.reason,
        batch.created_by_id,
        str(batch.rule_id or ""),
        job.created_at.astimezone(UTC).isoformat(),
        *more,
    ]
    return salted_hmac(salt, json.dumps(value), algorithm="sha256").hexdigest()


__all__ = ["given_up_mac", "job_mac", "may_start", "was_requested"]
