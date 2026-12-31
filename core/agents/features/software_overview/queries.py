"""What the software overview shows, put together from the other software features. Stores nothing."""

from __future__ import annotations

from django.utils import timezone

from core.agents.features.software.public import (
    SoftwareAvailability,
    count_computers,
    list_software_computers,
    software_of_lab,
)
from core.agents.features.software_jobs.public import recent_failures
from core.agents.features.software_rules.public import rules_with_a_problem

from .contracts import FAILURE_PERIOD, MAX_ITEMS, SoftwareOverview


def get_software_overview() -> SoftwareOverview:
    """A fixed number of queries, whatever the number of computers and packages, and those of one permission check
    for each author of a rule."""
    failures = recent_failures(since=timezone.now() - FAILURE_PERIOD)
    rules = rules_with_a_problem()
    return SoftwareOverview(
        lab=software_of_lab(),
        computers=count_computers(),
        failures=tuple(failures[:MAX_ITEMS]),
        failure_count=len(failures),
        failed_computer_count=len(frozenset().union(*(item.agent_ids for item in failures))),
        not_ready=tuple(list_software_computers(availability=SoftwareAvailability.NOT_READY)[:MAX_ITEMS]),
        rules=tuple(rules[:MAX_ITEMS]),
        rule_problem_count=len(rules),
    )


__all__ = ["get_software_overview"]
