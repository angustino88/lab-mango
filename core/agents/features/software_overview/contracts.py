"""Frozen types and limits of the software overview."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from core.agents.features.software.public import LabSoftware
from core.agents.features.software_jobs.public import SoftwareFailure

FAILURE_PERIOD = timedelta(days=7)
MAX_ITEMS = 5  # of each kind; the counts say how many there are


@dataclass(frozen=True, slots=True)
class SoftwareOverview:
    lab: LabSoftware
    computers: Mapping[str, int]  # by ``SoftwareAvailability``
    failures: tuple[SoftwareFailure, ...]
    failure_count: int
    failed_computer_count: int
    not_ready: tuple[Any, ...]  # agents with their last software report
    rules: tuple[Any, ...]  # rules with a problem
    rule_problem_count: int

    @property
    def attention_count(self) -> int:
        return self.failure_count + self.computers["not_ready"] + self.rule_problem_count


__all__ = ["FAILURE_PERIOD", "MAX_ITEMS", "SoftwareOverview"]
