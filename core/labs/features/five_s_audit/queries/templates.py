"""Template reads: the template list with its published version, and one version with its checks."""

from __future__ import annotations

from django.db.models import Count, Prefetch, QuerySet

from core.labs.features.five_s_audit.exceptions import FiveSTemplateNotFoundError
from core.labs.features.five_s_audit.queries.ordering import pillar_order
from core.labs.models.auditing.five_s import (
    FiveSCheck,
    FiveSTemplate,
    FiveSTemplateVersion,
    FiveSTemplateVersionStatus,
)


def list_templates() -> QuerySet[FiveSTemplate]:
    """Active templates, each with its published version prefetched as ``published_versions`` (0 or 1 rows)."""
    published = FiveSTemplateVersion.objects.filter(status=FiveSTemplateVersionStatus.PUBLISHED).annotate(
        check_count=Count("checks")
    )
    return (
        FiveSTemplate.objects.filter(is_active=True)
        .prefetch_related(Prefetch("versions", queryset=published, to_attr="published_versions"))
        .order_by("name", "id")
    )


def get_template_version(template_id: int, version: int) -> FiveSTemplateVersion:
    checks = FiveSCheck.objects.order_by(pillar_order(), "position")
    found = (
        FiveSTemplateVersion.objects.select_related("template")
        .prefetch_related(Prefetch("checks", queryset=checks))
        .filter(template_id=template_id, version=version)
        .first()
    )
    if found is None:
        raise FiveSTemplateNotFoundError()
    return found


__all__ = ["get_template_version", "list_templates"]
