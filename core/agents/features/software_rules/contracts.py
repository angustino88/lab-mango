"""Frozen types and limits of software rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

MAX_RULE_COMPUTERS = 500
TEST_PERIOD = timedelta(hours=24)  # on a test computer, before the other computers get a version
# Before a version is tried again where its job never began, or where the computer reports another one afterwards.
TRY_AGAIN_AFTER = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class CreateSoftwareRuleInput:
    package_name: str
    version: str  # empty: always the newest
    scope: str
    agent_ids: tuple[int, ...] = ()
    test_agent_ids: tuple[int, ...] = ()
    replaces_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class RuleComputer:
    """How one computer stands to a rule right now."""

    agent: Any
    is_test: bool
    installed_version: str
    state: str
    waits_for: str = ""
    detail: str = ""
    open_job: str = ""  # the state of the open job for this package, whoever asked for it

    @property
    def agent_id(self) -> int:
        return self.agent.pk


@dataclass(slots=True)
class RuleStatus:
    title: str = ""
    target_version: str = ""
    problem: str = ""
    computers: list[RuleComputer] = field(default_factory=list)
    agent_ids: dict[int, int] = field(default_factory=dict)  # of the named equipment that has an active agent


__all__ = [
    "MAX_RULE_COMPUTERS",
    "TEST_PERIOD",
    "TRY_AGAIN_AFTER",
    "CreateSoftwareRuleInput",
    "RuleComputer",
    "RuleStatus",
]
