"""Supported entry points of software jobs for the rest of ``core.agents``."""

from .application import cancel_jobs_for_new_rule, cancel_rule_jobs, queue_rule_jobs
from .contracts import MAX_RULE_JOBS_AT_ONCE, BegunInstall, SoftwareFailure
from .queries import (
    RULE_CHANGED,
    SoftwareJobState,
    SoftwareJobWaitReason,
    away,
    begun_installs,
    has_begun,
    job_ended_at,
    latest_rule_jobs,
    open_package_jobs,
    recent_failures,
)

__all__ = [
    "MAX_RULE_JOBS_AT_ONCE",
    "RULE_CHANGED",
    "BegunInstall",
    "SoftwareFailure",
    "SoftwareJobState",
    "SoftwareJobWaitReason",
    "away",
    "begun_installs",
    "cancel_jobs_for_new_rule",
    "cancel_rule_jobs",
    "has_begun",
    "job_ended_at",
    "latest_rule_jobs",
    "open_package_jobs",
    "queue_rule_jobs",
    "recent_failures",
]
