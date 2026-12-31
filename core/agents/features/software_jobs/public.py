"""Supported entry points of software jobs for the rest of ``core.agents``."""

from .application import cancel_other_rules_jobs, cancel_rule_jobs, queue_rule_jobs
from .contracts import MAX_RULE_JOBS_AT_ONCE
from .queries import (
    RULE_CHANGED,
    SoftwareJobState,
    SoftwareJobWaitReason,
    away,
    begun_installs,
    job_ended_at,
    latest_rule_jobs,
    open_package_jobs,
)

__all__ = [
    "MAX_RULE_JOBS_AT_ONCE",
    "RULE_CHANGED",
    "SoftwareJobState",
    "SoftwareJobWaitReason",
    "away",
    "begun_installs",
    "cancel_other_rules_jobs",
    "cancel_rule_jobs",
    "job_ended_at",
    "latest_rule_jobs",
    "open_package_jobs",
    "queue_rule_jobs",
]
