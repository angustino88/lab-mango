"""What still blocks enforcing department scope (rollout step 2 of
``docs/proposals/department-scope-within-a-workspace.md``).

Resources without a department can be changed by Lab Administrators only once enforcement is on (DS7), and a
Lab Coordinator without an assigned department can change nothing department-owned (DS6). Used by
``manage.py department_scope_report`` and the ``labs.W101``/``labs.W102`` database checks.
"""

from dataclasses import dataclass, field

from core.labs.models import Bench, Equipment, License, Room, Station
from core.users.public import lab_operators_without_departments

_RESOURCE_MODELS = (
    ("room", Room),
    ("station", Station),
    ("bench", Bench),
    ("equipment", Equipment),
    ("license", License),
)
SAMPLE_SIZE = 20


@dataclass(frozen=True)
class ResourcesWithoutDepartment:
    kind: str
    total: int
    samples: tuple[str, ...]


@dataclass(frozen=True)
class DepartmentScopeGaps:
    resources: tuple[ResourcesWithoutDepartment, ...] = field(default_factory=tuple)
    operators: tuple[str, ...] = field(default_factory=tuple)

    @property
    def resource_total(self) -> int:
        return sum(item.total for item in self.resources)

    @property
    def ready(self) -> bool:
        return not self.resource_total and not self.operators


def department_scope_gaps(*, sample_size: int = SAMPLE_SIZE) -> DepartmentScopeGaps:
    """Live (not deleted) resources without a department, and lab operators without one."""
    resources = []
    for kind, model in _RESOURCE_MODELS:
        queryset = model.objects.filter(department__isnull=True)
        total = queryset.count()
        if total:
            rows = queryset.order_by("pk").values_list("pk", "sku")[:sample_size]
            resources.append(ResourcesWithoutDepartment(kind, total, tuple(sku or f"#{pk}" for pk, sku in rows)))
    operators = tuple(lab_operators_without_departments().values_list("username", flat=True))
    return DepartmentScopeGaps(resources=tuple(resources), operators=operators)


__all__ = ["DepartmentScopeGaps", "ResourcesWithoutDepartment", "department_scope_gaps"]
