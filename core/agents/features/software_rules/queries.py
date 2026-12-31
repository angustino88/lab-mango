"""Read-side of software rules: what each rule wants and how every computer stands to it.

``evaluate`` is the one place that decides this. The page shows its answer and ``application.apply_rule`` acts on it.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import models
from django.db.models import Prefetch, Q, QuerySet
from django.db.models.functions import Lower
from django.utils import timezone

from core.agents.features.software.public import (
    NuGetVersion,
    OfferedPackage,
    SoftwareNotReady,
    SoftwareReport,
    offered_packages,
    offered_releases,
    software_reports,
)
from core.agents.features.software_jobs.public import (
    RULE_CHANGED,
    SoftwareJobState,
    away,
    begun_installs,
    job_ended_at,
    latest_rule_jobs,
    open_package_jobs,
)
from core.agents.models import (
    AgentCommandStatus,
    AgentIdentity,
    SoftwareJobStatus,
    SoftwareRule,
    SoftwareRuleComputer,
    SoftwareRuleScope,
)
from core.labs.features.bench_bookings.public import computers_in_use
from core.users.public import LabsPermission, has_permission

from .contracts import TEST_PERIOD, TRY_AGAIN_AFTER, RuleComputer, RuleStatus
from .exceptions import SoftwareRuleNotFound
from .proof import is_genuine


class RuleComputerState(models.TextChoices):
    """Never persisted, like the two below."""

    CURRENT = "current", "Up to date"
    UPDATING = "updating", "Updating"
    WAITING = "waiting", "Waiting"
    FAILED = "failed", "Failed"


class RuleWaitReason(models.TextChoices):
    COMPUTER_OFFLINE = "computer_offline", "The computer is offline"
    SERVICE_STOPPED = "service_stopped", "The Lab Mango service on the computer is not running"
    COMPUTER_IN_USE = "computer_in_use", "The computer is in use"
    COMPUTER_NOT_READY = "computer_not_ready", "The computer cannot install software yet"
    TEST_COMPUTERS = "test_computers", "The test computers get this version first"
    RULE_PROBLEM = "rule_problem", "The rule cannot be applied"
    RULE_INACTIVE = "rule_inactive", "The rule is paused or has ended"


class RuleProblem(models.TextChoices):
    VERSION_NOT_OFFERED = "version_not_offered", "The repository has no such version that can be installed"
    AUTHOR_LOST_ACCESS = "author_lost_access", "Its author may no longer manage software; save it again"
    TEST_COMPUTER_MISSING = "test_computer_missing", "None of its test computers has this package"
    NOT_SAVED_HERE = "not_saved_here", "Lab Mango cannot confirm who saved it; save it again"


# Ends of a job that say nothing about the version: once the computer can take it, it gets a new job.
_NOT_A_FAILURE = {"waited_too_long", "agent_not_active", RULE_CHANGED, SoftwareNotReady.code}


def list_software_rules(*, with_ended: bool = False) -> QuerySet[SoftwareRule]:
    """Rules in force, by package, with the computers they name in ``named``. ``RulePages`` adds how they stand."""
    named = Prefetch("computers", queryset=SoftwareRuleComputer.objects.order_by("equipment_id"), to_attr="named")
    rules = SoftwareRule.objects.all() if with_ended else SoftwareRule.objects.filter(ended_at__isnull=True)
    return (
        rules.select_related("created_by", "updated_by")
        .prefetch_related(named)
        .order_by(Lower("package_name"), "created_at", "pk")
    )


class RulePages:
    """A list of rules for the paginator. Each rule it gives out carries ``status`` and ``computer_counts``."""

    ordered = True

    def __init__(self, rules: QuerySet[SoftwareRule]) -> None:
        self._rules = rules

    def count(self) -> int:
        return self._rules.count()

    def __getitem__(self, page: slice) -> list[Any]:
        rules: list[Any] = list(self._rules[page])
        found = evaluate(rules)
        for rule in rules:
            rule.status = found[rule.pk]
            rule.computer_counts = _counts(rule.status)
        return rules


def get_software_rule(rule_id: UUID) -> Any:
    """One rule, also one that has ended."""
    rules = RulePages(list_software_rules(with_ended=True).filter(pk=rule_id))[:1]
    if not rules:
        raise SoftwareRuleNotFound()
    return rules[0]


def list_rule_computers(rule_id: UUID, *, state: str = "") -> list[RuleComputer]:
    """The computers of one rule by name, optionally only those in one state."""
    computers = get_software_rule(rule_id).status.computers
    return [item for item in computers if not state or item.state == state]


def evaluate(rules: Sequence[Any], *, now: datetime | None = None) -> dict[UUID, RuleStatus]:
    """How every computer stands to these rules (from ``list_software_rules``).

    A fixed number of queries, whatever the number of rules and computers, and those of one permission check for each
    author.
    """
    now = now or timezone.now()
    if not rules:
        return {}
    names = {rule.package_name.lower() for rule in rules}
    reports = software_reports(names)
    offered = offered_packages(names)
    fixed = offered_releases((rule.package_name, rule.version) for rule in rules if rule.version)
    jobs = latest_rule_jobs([rule.pk for rule in rules])
    open_jobs = open_package_jobs(names)
    chosen: dict[str, dict[int, UUID]] = {}
    for key, equipment_id, rule_id in SoftwareRuleComputer.objects.filter(
        is_active=True, package_key__in=names
    ).values_list("package_key", "equipment_id", "rule_id"):
        chosen.setdefault(key, {})[equipment_id] = rule_id
    named = {item.equipment_id for rule in rules for item in rule.named}
    agents = list(
        AgentIdentity.objects.filter(
            Q(equipment_id__in=named) | Q(pk__in=[pk for pk, report in reports.items() if report.versions]),
            state=AgentIdentity.State.ACTIVE,
        )
        .select_related("equipment")
        .order_by("equipment__name", "pk")
    )
    authors = {rule.created_by_id: rule.created_by for rule in rules}
    may_act = {pk: _may_act(author) for pk, author in authors.items()}
    found: dict[UUID, RuleStatus] = {}
    for rule in rules:
        key = rule.package_name.lower()
        package = offered.get(key)
        by_equipment = {item.equipment_id: item.is_test for item in rule.named}
        tests = {equipment_id for equipment_id, is_test in by_equipment.items() if is_test}
        wanted = [agent for agent in agents if _is_for(rule, agent, reports, chosen.get(key, {}), by_equipment)]
        status = RuleStatus(
            title=package.title if package else "",
            agent_ids={agent.equipment_id: agent.pk for agent in agents if agent.equipment_id in by_equipment},
        )
        if rule.version:
            status.target_version = fixed.get((key, rule.version.lower()), ("", ""))[1]
        elif package:
            status.target_version = package.newest_version
        if not is_genuine(rule, rule.named):
            status.problem = RuleProblem.NOT_SAVED_HERE
        elif not status.target_version:
            status.problem = RuleProblem.VERSION_NOT_OFFERED
        elif not may_act[rule.created_by_id]:
            status.problem = RuleProblem.AUTHOR_LOST_ACCESS
        elif tests and not any(agent.equipment_id in tests for agent in wanted):
            status.problem = RuleProblem.TEST_COMPUTER_MISSING
        status.computers = [
            _stand(
                rule,
                status,
                agent,
                report=reports.get(agent.pk),
                job=jobs.get((rule.pk, agent.pk)),
                open_job=open_jobs.get((agent.pk, key), ""),
                is_test=agent.equipment_id in tests,
                now=now,
            )
            for agent in wanted
        ]
        found[rule.pk] = status
    _hold_back(rules, found, offered, now)
    _mark_in_use(found.values())
    return found


def due_computers(status: RuleStatus) -> list[RuleComputer]:
    """The computers that can get their version now, the test computers first."""
    return sorted(filter(_is_due, status.computers), key=lambda item: not item.is_test)


def _is_for(
    rule: SoftwareRule,
    agent: AgentIdentity,
    reports: Mapping[int, SoftwareReport],
    chosen: Mapping[int, UUID],
    named: Collection[int],
) -> bool:
    """Whether a rule is for this computer. One that another rule names for the package is left to that rule."""
    if rule.scope == SoftwareRuleScope.SELECTED:
        return agent.equipment_id in named
    report = reports.get(agent.pk)
    has_package = report is not None and rule.package_name.lower() in report.versions
    return has_package and chosen.get(agent.equipment_id, rule.pk) == rule.pk


def _hold_back(
    rules: Sequence[Any], found: Mapping[UUID, RuleStatus], offered: Mapping[str, OfferedPackage], now: datetime
) -> None:
    """Let the other computers wait where the test computers have not shown yet that the version works."""
    tested = [rule for rule in rules if any(item.is_test for item in rule.named)]
    tests = {item.agent_id for rule in tested for item in found[rule.pk].computers if item.is_test}
    if not tests:
        return
    begun = begun_installs(
        agent_ids=tests,
        names={rule.package_name.lower() for rule in tested},
        versions={found[rule.pk].target_version for rule in tested},
    )
    for rule in tested:
        status, key = found[rule.pk], rule.package_name.lower()
        installs = {
            item.agent_id: begun.get((item.agent_id, key, status.target_version), [])
            for item in status.computers
            if item.is_test
        }
        if _is_tested(status.computers, installs, offered.get(key), now):
            continue
        status.computers = [
            replace(item, waits_for=RuleWaitReason.TEST_COMPUTERS) if _is_due(item) and not item.is_test else item
            for item in status.computers
        ]


def _is_due(item: RuleComputer) -> bool:
    return item.state == RuleComputerState.WAITING and not item.waits_for


def _mark_in_use(found: Collection[RuleStatus]) -> None:
    def may_wait(item: RuleComputer) -> bool:
        return _is_due(item) or (
            item.state == RuleComputerState.UPDATING and item.open_job == SoftwareJobState.WAITING
        )

    ids = {item.agent.equipment_id for status in found for item in status.computers if may_wait(item)}
    in_use = computers_in_use(computing_ids=ids) if ids else frozenset()
    for status in found:
        status.computers = [
            replace(item, state=RuleComputerState.WAITING, waits_for=RuleWaitReason.COMPUTER_IN_USE)
            if may_wait(item) and item.agent.equipment_id in in_use
            else item
            for item in status.computers
        ]


def _stand(
    rule: SoftwareRule,
    status: RuleStatus,
    agent: AgentIdentity,
    *,
    report: SoftwareReport | None,
    job: Any,
    open_job: str,
    is_test: bool,
    now: datetime,
) -> RuleComputer:
    installed = report.versions.get(rule.package_name.lower(), "") if report else ""
    target = status.target_version
    is_away = away(agent, now=now)

    def stands(state: str, waits_for: str = "", detail: str = "") -> RuleComputer:
        return RuleComputer(agent, is_test, installed, state, waits_for, detail, open_job)

    if target and has_wanted_version(installed, target, is_fixed=bool(rule.version)):
        return stands(RuleComputerState.CURRENT)
    if open_job == SoftwareJobState.WAITING and is_away:
        return stands(RuleComputerState.WAITING, is_away)
    if open_job:
        return stands(RuleComputerState.UPDATING)
    if job is not None and job.version == target:
        ended = job_ended_at(job)
        is_new_try = rule.resumed_at is not None and ended <= rule.resumed_at
        is_day_over = now - ended >= TRY_AGAIN_AFTER
        if job.state == SoftwareJobState.SUCCEEDED:
            # The agent reports what is installed after its work and before the end of the command.
            if report is None or report.reported_at <= (job.command.acked_at or ended):
                return stands(RuleComputerState.UPDATING)
            if not is_new_try and not is_day_over:
                has = f"reports version {installed}" if installed else "does not report it"
                return stands(RuleComputerState.FAILED, detail=f"It was installed, but the computer {has}.")
        elif job.result_code not in _NOT_A_FAILURE and not is_new_try and not (_never_began(job) and is_day_over):
            return stands(RuleComputerState.FAILED, detail=_why(job))
    if rule.is_paused or rule.ended_at is not None:
        return stands(RuleComputerState.WAITING, RuleWaitReason.RULE_INACTIVE)
    if status.problem:
        return stands(RuleComputerState.WAITING, RuleWaitReason.RULE_PROBLEM)
    if is_away:
        return stands(RuleComputerState.WAITING, is_away)
    if report is None or not report.is_ready:
        return stands(RuleComputerState.WAITING, RuleWaitReason.COMPUTER_NOT_READY)
    return stands(RuleComputerState.WAITING)


def _never_began(job: Any) -> bool:
    """The server gave the job up or did not sign its command: nothing was tried on the computer."""
    if job.command is None:
        return job.status == SoftwareJobStatus.NOT_STARTED
    return job.command.result_code == "refused_at_signing"


def _why(job: Any) -> str:
    if job.command is None:
        return job.result_detail or "The job was cancelled."
    if job.command.status == AgentCommandStatus.CANCELLED:
        return "The job was cancelled."
    return job.command.result_detail or f"{AgentCommandStatus(job.command.status).label}."


def _may_act(author: Any) -> bool:
    """The jobs of a rule are its author's; the signer refuses them once the author may not manage agents."""
    return author.is_active and has_permission(author, LabsPermission.AGENT_MANAGE)


def has_wanted_version(installed: str, target: str, *, is_fixed: bool) -> bool:
    """A fixed version must match; for the newest, a computer that is already ahead stays as it is."""
    if not installed:
        return False
    try:
        have, want = NuGetVersion.parse(installed), NuGetVersion.parse(target)
    except ValueError:
        return installed == target
    return have == want or (not is_fixed and want < have)


def _is_tested(
    computers: Iterable[RuleComputer],
    installs: Mapping[int, Sequence[datetime | None]],
    package: OfferedPackage | None,
    now: datetime,
) -> bool:
    """Whether the other computers may follow: the version has been on a test computer for a day, and it did not go
    wrong on any. One where it was begun and that does not have it holds them back until it does, also while it is
    tried again there."""
    offered_since = package.offered_since if package else None
    if offered_since is None or offered_since > now - TEST_PERIOD:
        return False
    since: list[datetime] = []
    for item in computers:
        if not item.is_test:
            continue
        begun = installs.get(item.agent_id, ())
        if item.state == RuleComputerState.CURRENT:
            # Without a job of ours it had the version already, or somebody installed it by hand.
            since += [min(filter(None, begun), default=now)] if begun else [offered_since]
        elif begun or item.state == RuleComputerState.FAILED:
            return False
    return bool(since) and min(since) <= now - TEST_PERIOD


def _counts(status: RuleStatus) -> Mapping[str, int]:
    return {state: sum(item.state == state for item in status.computers) for state in RuleComputerState.values}


__all__ = [
    "RuleComputerState",
    "RulePages",
    "RuleProblem",
    "RuleWaitReason",
    "due_computers",
    "evaluate",
    "get_software_rule",
    "has_wanted_version",
    "list_rule_computers",
    "list_software_rules",
]
