"""Template reads: the template list with its published version, and one version with its checks."""

from __future__ import annotations

from django.db.models import Count, Exists, OuterRef, Prefetch, QuerySet

from core.labs.features.five_s_audit.exceptions import FiveSTemplateNotFoundError
from core.labs.features.five_s_audit.queries.ordering import pillar_order
from core.labs.models.auditing.five_s import (
    FiveSCheck,
    FiveSTemplate,
    FiveSTemplateVersion,
    FiveSTemplateVersionStatus,
)


def template_queryset() -> QuerySet[FiveSTemplate]:
    """Templates with their published version (``published_versions``, 0 or 1 rows) and every version
    (``all_versions``, newest first) for the checklist editor."""
    published = FiveSTemplateVersion.objects.filter(status=FiveSTemplateVersionStatus.PUBLISHED).annotate(
        check_count=Count("checks")
    )
    every = FiveSTemplateVersion.objects.annotate(check_count=Count("checks")).order_by("-version")
    return FiveSTemplate.objects.prefetch_related(
        Prefetch("versions", queryset=published, to_attr="published_versions"),
        Prefetch("versions", queryset=every, to_attr="all_versions"),
    )


def list_templates(*, include_inactive: bool = False) -> QuerySet[FiveSTemplate]:
    """Active templates with a published version, the ones an audit can start from, by name.

    ``include_inactive`` (5S managers, for the checklist editor) adds switched-off templates and ones still in draft.
    """
    queryset = template_queryset()
    if not include_inactive:
        published = FiveSTemplateVersion.objects.filter(
            template_id=OuterRef("pk"), status=FiveSTemplateVersionStatus.PUBLISHED
        )
        queryset = queryset.filter(Exists(published), is_active=True)
    return queryset.order_by("name", "id")


def get_template(template_id: int) -> FiveSTemplate:
    template = template_queryset().filter(pk=template_id).first()
    if template is None:
        raise FiveSTemplateNotFoundError()
    return template


def version_queryset() -> QuerySet[FiveSTemplateVersion]:
    checks = FiveSCheck.objects.order_by(pillar_order(), "position")
    return FiveSTemplateVersion.objects.select_related("template").prefetch_related(
        Prefetch("checks", queryset=checks)
    )


def get_version_by_id(version_id: int) -> FiveSTemplateVersion:
    found = version_queryset().filter(pk=version_id).first()
    if found is None:
        raise FiveSTemplateNotFoundError()
    return found


def get_template_version(template_id: int, version: int) -> FiveSTemplateVersion:
    found = version_queryset().filter(template_id=template_id, version=version).first()
    if found is None:
        raise FiveSTemplateNotFoundError()
    return found


__all__ = [
    "get_version_by_id",
    "get_template",
    "get_template_version",
    "list_templates",
    "template_queryset",
    "version_queryset",
]
