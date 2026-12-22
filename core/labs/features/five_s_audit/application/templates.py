"""Checklist editor (spec "Template versions"): templates, drafts, publish and retire. 5S managers only.

A published or retired version and its checks never change: answers snapshot the checks and point at them with
``PROTECT``. Editing means a new draft copied from the published version; publishing it retires the old one under
the template row lock (partial unique ``five_s_one_published_version``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from core.labs.features.five_s_audit.application.access import five_s_actor
from core.labs.features.five_s_audit.application.policies import ensure_can_manage
from core.labs.features.five_s_audit.exceptions import (
    FiveSDraftExistsError,
    FiveSTemplateExistsError,
    FiveSTemplateInUseError,
    FiveSTemplateNotFoundError,
    FiveSTemplateVersionLockedError,
    FiveSTemplateVersionNotFoundError,
    InvalidTemplateError,
)
from core.labs.models.auditing.five_s import (
    PILLAR_ORDER,
    FiveSAutoSource,
    FiveSCheck,
    FiveSPhotoRule,
    FiveSPillar,
    FiveSSchedule,
    FiveSTargetKind,
    FiveSTemplate,
    FiveSTemplateVersion,
    FiveSTemplateVersionStatus,
)

MAX_CHECKS = 80
_CODE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_UNSET: Any = object()


@dataclass(frozen=True, slots=True)
class CheckInput:
    pillar: str
    prompt: str
    guidance: str = ""
    weight: int = 1
    photo_rule: str = FiveSPhotoRule.ON_LOW
    is_critical: bool = False
    auto_source: str = FiveSAutoSource.NONE


@dataclass(frozen=True, slots=True)
class CreateTemplateInput:
    code: str
    name: str
    target_kinds: tuple[str, ...]
    description: str = ""


@dataclass(frozen=True, slots=True)
class UpdateTemplateInput:
    template_id: int
    name: str | None = None
    description: str | None = None
    target_kinds: tuple[str, ...] | None = None
    is_active: bool | None = None


@dataclass(frozen=True, slots=True)
class UpdateDraftInput:
    version_id: int
    good_from: int | None = None
    poor_below: int | None = None
    photo_threshold: int | None = None
    require_overview_photo: bool | None = None
    checks: tuple[CheckInput, ...] | None = field(default=None)


def _reload_version(version: FiveSTemplateVersion) -> FiveSTemplateVersion:
    from core.labs.features.five_s_audit.queries.templates import version_queryset

    return version_queryset().get(pk=version.pk)


def _reload_template(template: FiveSTemplate) -> FiveSTemplate:
    from core.labs.features.five_s_audit.queries.templates import template_queryset

    return template_queryset().get(pk=template.pk)


def _clean_kinds(kinds: tuple[str, ...] | list[str]) -> list[str]:
    cleaned = [kind for kind in FiveSTargetKind.values if kind in set(kinds)]
    if not cleaned or len(cleaned) != len(set(kinds)):
        raise InvalidTemplateError(details={"target_kinds": "Pick room, station or bench (at least one)."})
    return cleaned


def _validate_checks(checks: tuple[CheckInput, ...]) -> None:
    if not checks:
        raise InvalidTemplateError(details={"checks": "Add at least one check."})
    if len(checks) > MAX_CHECKS:
        raise InvalidTemplateError(details={"checks": f"At most {MAX_CHECKS} checks."})
    errors: dict[str, str] = {}
    for index, check in enumerate(checks):
        if check.pillar not in FiveSPillar.values:
            errors[str(index)] = "Unknown pillar."
        elif not check.prompt.strip():
            errors[str(index)] = "Write what to check."
        elif not 1 <= check.weight <= 3:
            errors[str(index)] = "Weight is 1, 2 or 3."
        elif check.photo_rule not in FiveSPhotoRule.values:
            errors[str(index)] = "Photo rule is never, on_low or always."
        elif check.auto_source not in FiveSAutoSource.values:
            errors[str(index)] = "Unknown hint source."
    if errors:
        raise InvalidTemplateError(details={"checks": errors})
    if not any(check.pillar in PILLAR_ORDER for check in checks):
        raise InvalidTemplateError(details={"checks": "Add at least one check."})


def create_template(command: CreateTemplateInput, *, actor: Any) -> FiveSTemplate:
    """A new checklist with an empty draft v1 (published once it has checks)."""
    ensure_can_manage(five_s_actor(actor))
    code = command.code.strip().lower()
    if not _CODE.match(code):
        raise InvalidTemplateError(details={"code": "Use 2 to 64 lowercase letters, digits and hyphens."})
    name = command.name.strip()
    if not name:
        raise InvalidTemplateError(details={"name": "Give the checklist a name."})
    kinds = _clean_kinds(command.target_kinds)
    try:
        with transaction.atomic():
            template = FiveSTemplate(
                code=code, name=name[:120], description=command.description.strip(), target_kinds=kinds
            )
            template.save(actor=actor)
            FiveSTemplateVersion(template=template, version=1, status=FiveSTemplateVersionStatus.DRAFT).save(
                actor=actor
            )
    except IntegrityError as exc:
        if FiveSTemplate.objects.filter(code=code).exists():
            raise FiveSTemplateExistsError() from exc
        raise
    return _reload_template(template)


def _ensure_not_scheduled(template: FiveSTemplate, *, removed_kinds: set[str] | None = None) -> None:
    """An active schedule needs its checklist on and allowed for its target; else its audits would silently stop."""
    schedules = FiveSSchedule.objects.filter(template=template, is_active=True)
    if removed_kinds is not None:
        schedules = schedules.filter(target_kind__in=removed_kinds)
    if schedules.exists():
        raise FiveSTemplateInUseError("An active schedule uses this checklist. Switch the schedule off first.")


def update_template(command: UpdateTemplateInput, *, actor: Any) -> FiveSTemplate:
    """Rename a checklist, change its target types or switch it off (not while an active schedule needs it)."""
    ensure_can_manage(five_s_actor(actor))
    with transaction.atomic():
        template = FiveSTemplate.objects.select_for_update().filter(pk=command.template_id).first()
        if template is None:
            raise FiveSTemplateNotFoundError()
        fields = []
        if command.name is not None:
            if not command.name.strip():
                raise InvalidTemplateError(details={"name": "Give the checklist a name."})
            template.name = command.name.strip()[:120]
            fields.append("name")
        if command.description is not None:
            template.description = command.description.strip()
            fields.append("description")
        if command.target_kinds is not None:
            kinds = _clean_kinds(command.target_kinds)
            if removed := set(template.target_kinds) - set(kinds):
                _ensure_not_scheduled(template, removed_kinds=removed)
            template.target_kinds = kinds
            fields.append("target_kinds")
        if command.is_active is not None:
            if template.is_active and not command.is_active:
                _ensure_not_scheduled(template)
            template.is_active = command.is_active
            fields.append("is_active")
        if fields:
            template.save(actor=actor, update_fields=[*fields, "modified"])
    return _reload_template(template)


def create_draft(template_id: int, *, actor: Any) -> FiveSTemplateVersion:
    """A new draft copied from the published version (or the latest one with checks), one draft at a time."""
    ensure_can_manage(five_s_actor(actor))
    with transaction.atomic():
        template = FiveSTemplate.objects.select_for_update().filter(pk=template_id).first()
        if template is None:
            raise FiveSTemplateNotFoundError()
        if FiveSTemplateVersion.objects.filter(template=template, status=FiveSTemplateVersionStatus.DRAFT).exists():
            raise FiveSDraftExistsError()
        source = (
            FiveSTemplateVersion.objects.filter(template=template, status=FiveSTemplateVersionStatus.PUBLISHED).first()
            or FiveSTemplateVersion.objects.filter(template=template, checks__isnull=False)
            .order_by("-version")
            .first()
        )
        number = (FiveSTemplateVersion.objects.filter(template=template).aggregate(n=Max("version"))["n"] or 0) + 1
        draft = FiveSTemplateVersion(template=template, version=number, status=FiveSTemplateVersionStatus.DRAFT)
        if source is not None:
            draft.good_from = source.good_from
            draft.poor_below = source.poor_below
            draft.photo_threshold = source.photo_threshold
            draft.require_overview_photo = source.require_overview_photo
        draft.save(actor=actor)
        if source is not None:
            FiveSCheck.objects.bulk_create(
                [
                    FiveSCheck(
                        version=draft,
                        pillar=check.pillar,
                        position=check.position,
                        prompt=check.prompt,
                        guidance=check.guidance,
                        weight=check.weight,
                        photo_rule=check.photo_rule,
                        is_critical=check.is_critical,
                        auto_source=check.auto_source,
                    )
                    for check in source.checks.all()
                ]
            )
    return _reload_version(draft)


def _lock_version(version_id: int) -> FiveSTemplateVersion:
    template_id = FiveSTemplateVersion.objects.filter(pk=version_id).values_list("template_id", flat=True).first()
    if template_id is None:
        raise FiveSTemplateVersionNotFoundError()
    FiveSTemplate.objects.select_for_update().get(pk=template_id)
    return FiveSTemplateVersion.objects.select_for_update().get(pk=version_id)


def update_draft(command: UpdateDraftInput, *, actor: Any) -> FiveSTemplateVersion:
    """Edit a draft's bands, photo rule and checks; ``checks`` replaces the whole list, ordered within each pillar."""
    ensure_can_manage(five_s_actor(actor))
    if command.checks is not None:
        _validate_checks(command.checks)
    with transaction.atomic():
        version = _lock_version(command.version_id)
        if version.status != FiveSTemplateVersionStatus.DRAFT:
            raise FiveSTemplateVersionLockedError()
        good_from = version.good_from if command.good_from is None else command.good_from
        poor_below = version.poor_below if command.poor_below is None else command.poor_below
        if not (0 <= poor_below < good_from <= 100):
            raise InvalidTemplateError(details={"good_from": "Good starts above poor, and both are 0 to 100."})
        threshold = version.photo_threshold if command.photo_threshold is None else command.photo_threshold
        if not 0 <= threshold <= 5:
            raise InvalidTemplateError(details={"photo_threshold": "Use 0 to 5."})
        version.good_from, version.poor_below, version.photo_threshold = good_from, poor_below, threshold
        if command.require_overview_photo is not None:
            version.require_overview_photo = command.require_overview_photo
        version.save(
            actor=actor,
            update_fields=["good_from", "poor_below", "photo_threshold", "require_overview_photo", "modified"],
        )
        if command.checks is not None:
            FiveSCheck.objects.filter(version=version).delete()
            positions: dict[str, int] = {}
            rows = []
            for check in command.checks:
                positions[check.pillar] = positions.get(check.pillar, 0) + 1
                rows.append(
                    FiveSCheck(
                        version=version,
                        pillar=check.pillar,
                        position=positions[check.pillar],
                        prompt=check.prompt.strip()[:255],
                        guidance=check.guidance.strip(),
                        weight=check.weight,
                        photo_rule=check.photo_rule,
                        is_critical=check.is_critical,
                        auto_source=check.auto_source,
                    )
                )
            FiveSCheck.objects.bulk_create(rows)
    return _reload_version(version)


def publish_version(version_id: int, *, actor: Any) -> FiveSTemplateVersion:
    """``draft -> published``; the previous published version is retired. New audits use it at once."""
    ensure_can_manage(five_s_actor(actor))
    with transaction.atomic():
        version = _lock_version(version_id)
        if version.status == FiveSTemplateVersionStatus.PUBLISHED:
            return _reload_version(version)
        if version.status != FiveSTemplateVersionStatus.DRAFT:
            raise FiveSTemplateVersionLockedError()
        if not FiveSCheck.objects.filter(version=version).exists():
            raise InvalidTemplateError(details={"checks": "Add at least one check before publishing."})
        FiveSTemplateVersion.objects.filter(
            template_id=version.template_id, status=FiveSTemplateVersionStatus.PUBLISHED
        ).update(status=FiveSTemplateVersionStatus.RETIRED, modified=timezone.now())
        version.status = FiveSTemplateVersionStatus.PUBLISHED
        version.published_at = timezone.now()
        version.published_by = actor
        version.save(actor=actor, update_fields=["status", "published_at", "published_by", "modified"])
    return _reload_version(version)


def retire_version(version_id: int, *, actor: Any) -> FiveSTemplateVersion:
    """Retire a version. The published one stays while an active schedule uses the checklist (``template_in_use``)."""
    ensure_can_manage(five_s_actor(actor))
    with transaction.atomic():
        version = _lock_version(version_id)
        if version.status == FiveSTemplateVersionStatus.RETIRED:
            return _reload_version(version)
        if (
            version.status == FiveSTemplateVersionStatus.PUBLISHED
            and FiveSSchedule.objects.filter(template_id=version.template_id, is_active=True).exists()
        ):
            raise FiveSTemplateInUseError()
        if version.status == FiveSTemplateVersionStatus.DRAFT:
            # A draft that is thrown away has no answers pointing at its checks.
            FiveSCheck.objects.filter(version=version).delete()
        version.status = FiveSTemplateVersionStatus.RETIRED
        version.save(actor=actor, update_fields=["status", "modified"])
    return _reload_version(version)


__all__ = [
    "MAX_CHECKS",
    "CheckInput",
    "CreateTemplateInput",
    "UpdateDraftInput",
    "UpdateTemplateInput",
    "create_draft",
    "create_template",
    "publish_version",
    "retire_version",
    "update_draft",
    "update_template",
]
