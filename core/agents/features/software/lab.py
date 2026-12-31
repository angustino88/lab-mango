"""What all computers with an active agent have: the numbers of the package list, the computer list and the overview.

A computer should have the newest version of what it has, unless a rule keeps the package at another version there.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from django.db.models.functions import Lower

from core.agents.models import AgentIdentity, AgentSoftware, SoftwareRule, SoftwareRuleComputer, SoftwareRuleScope

from .contracts import LabSoftware, PackageRule
from .versions import is_older

MOST_OUTDATED = 5


@dataclass(slots=True)
class PinnedVersions:
    """The version rules keep a package at: for every computer that has it, and for the ones a rule names."""

    for_all: str = ""
    by_equipment: dict[int, str] = field(default_factory=dict)  # empty: the newest

    def on(self, equipment_id: int) -> str:
        return self.by_equipment.get(equipment_id, self.for_all)


def package_rules(
    names: Collection[str] | None = None,
) -> tuple[dict[str, list[PackageRule]], dict[str, PinnedVersions]]:
    """The rules in force for these packages (lowercase; without: for all), and what they pin. Two queries."""
    rules = SoftwareRule.objects.filter(ended_at__isnull=True).annotate(name_key=Lower("package_name"))
    named = SoftwareRuleComputer.objects.filter(is_active=True, rule__ended_at__isnull=True)
    if names is not None:
        rules, named = rules.filter(name_key__in=names), named.filter(package_key__in=names)
    found: dict[str, list[PackageRule]] = defaultdict(list)
    pinned: dict[str, PinnedVersions] = defaultdict(PinnedVersions)
    for key, *values in rules.order_by("created_at", "pk").values_list(
        "name_key", "pk", "version", "scope", "is_paused"
    ):
        rule = PackageRule(*values)
        found[key].append(rule)
        if rule.scope == SoftwareRuleScope.INSTALLED:
            pinned[key].for_all = rule.version
    for key, equipment_id, version in named.values_list("package_key", "equipment_id", "rule__version"):
        pinned[key].by_equipment[equipment_id] = version
    return found, pinned


@dataclass(slots=True)
class PackageNumbers:
    installed: int = 0
    outdated: int = 0


class LabReports:
    """The last report of every active agent. One query for the reports and two for the rules."""

    def __init__(self, latest_versions: Mapping[str, str], *, agent_ids: Collection[int] | None = None) -> None:
        """``latest_versions``: the packages that count, by lowercase name."""
        self._latest = latest_versions
        self.rules, self._pinned = package_rules()
        reports = AgentSoftware.objects.filter(agent__state=AgentIdentity.State.ACTIVE)
        if agent_ids is not None:
            reports = reports.filter(agent_id__in=agent_ids)
        self.by_package: dict[str, PackageNumbers] = defaultdict(PackageNumbers)
        self.by_agent: dict[int, PackageNumbers] = {}
        self.versions: dict[int, dict[str, str]] = {}
        for agent_id, equipment_id, packages in reports.values_list("agent_id", "agent__equipment_id", "packages"):
            self.versions[agent_id] = {
                name: item["version"] for item in packages if (name := item["name"].lower()) in latest_versions
            }
            self._count(agent_id, equipment_id)

    def _count(self, agent_id: int, equipment_id: int) -> None:
        mine = self.by_agent[agent_id] = PackageNumbers()
        for name, version in self.versions[agent_id].items():
            is_outdated = self._is_outdated(name, equipment_id, version)
            for numbers in (mine, self.by_package[name]):
                numbers.installed += 1
                numbers.outdated += is_outdated

    def _is_outdated(self, name: str, equipment_id: int, version: str) -> bool:
        pinned = self._pinned[name].on(equipment_id) if name in self._pinned else ""
        return is_older(version, pinned or self._latest[name])

    def up_to_date_with(self, names: Iterable[str]) -> set[int]:
        """The computers that have the newest version of each of these packages."""
        wanted = {name: self._latest[name] for name in names if name in self._latest}
        return {
            agent_id
            for agent_id, versions in self.versions.items()
            if all(name in versions and not is_older(versions[name], latest) for name, latest in wanted.items())
        }


def lab_software(packages: Collection) -> LabSoftware:
    """The numbers of the overview, for these packages of the repository."""
    by_name = {package.name.lower(): package for package in packages}
    reports = LabReports({name: package.latest_version for name, package in by_name.items()})
    outdated = Counter({name: numbers.outdated for name, numbers in reports.by_package.items() if numbers.outdated})
    most = sorted(outdated.items(), key=lambda item: (-item[1], item[0]))[:MOST_OUTDATED]
    return LabSoftware(
        package_count=len(by_name),
        installed_package_count=len(reports.by_package),
        outdated_package_count=len(outdated),
        installation_count=sum(numbers.installed for numbers in reports.by_package.values()),
        outdated_installation_count=outdated.total(),
        outdated_computer_count=sum(bool(numbers.outdated) for numbers in reports.by_agent.values()),
        most_outdated=tuple((by_name[name], count) for name, count in most),
    )


__all__ = ["LabReports", "PackageNumbers", "lab_software", "package_rules"]
