"""Checklist editor (spec "Template versions"): templates, drafts, publish and retire, managers only."""

from __future__ import annotations

import pytest
from django.utils import timezone

from core.labs.features.five_s_audit import application
from core.labs.features.five_s_audit.exceptions import (
    FiveSDraftExistsError,
    FiveSPermissionDeniedError,
    FiveSTemplateExistsError,
    FiveSTemplateInUseError,
    FiveSTemplateVersionLockedError,
    InvalidTemplateError,
)
from core.labs.features.five_s_audit.tests.application.test_audits import start
from core.labs.features.five_s_audit.tests.factories import make_room, seed_template
from core.labs.models.auditing.five_s import FiveSCheck, FiveSTemplateVersion

pytestmark = pytest.mark.django_db


def checks(*pillars: str) -> tuple[application.CheckInput, ...]:
    return tuple(application.CheckInput(pillar=p, prompt=f"Check {i} for {p}") for i, p in enumerate(pillars, 1))


def new_template(actor, code="cleanroom"):
    return application.create_template(
        application.CreateTemplateInput(code=code, name="Cleanroom", target_kinds=("room", "bench")), actor=actor
    )


class TestTemplates:
    def test_create_starts_with_an_empty_draft(self, admin):
        template = new_template(admin)
        assert template.code == "cleanroom"
        assert template.target_kinds == ["room", "bench"]
        draft = FiveSTemplateVersion.objects.get(template=template)
        assert (draft.version, draft.status) == (1, "draft")
        assert not draft.checks.exists()

    def test_only_managers_edit_checklists(self, operator):
        with pytest.raises(FiveSPermissionDeniedError):
            new_template(operator)

    def test_codes_are_unique_and_well_formed(self, admin):
        new_template(admin)
        with pytest.raises(FiveSTemplateExistsError):
            new_template(admin)
        with pytest.raises(InvalidTemplateError):
            new_template(admin, code="Bad Code!")

    def test_target_kinds_must_be_known(self, admin):
        with pytest.raises(InvalidTemplateError):
            application.create_template(
                application.CreateTemplateInput(code="x-1", name="X", target_kinds=("kitchen",)), actor=admin
            )

    def test_update_renames_and_switches_off(self, admin):
        template = new_template(admin)
        updated = application.update_template(
            application.UpdateTemplateInput(template_id=template.pk, name="Clean room", is_active=False), actor=admin
        )
        assert (updated.name, updated.is_active) == ("Clean room", False)


class TestDrafts:
    def test_draft_checks_are_replaced_whole_and_numbered_per_pillar(self, admin):
        template = new_template(admin)
        draft = FiveSTemplateVersion.objects.get(template=template)
        application.update_draft(
            application.UpdateDraftInput(version_id=draft.pk, checks=checks("sort", "sort", "shine")), actor=admin
        )
        saved = application.update_draft(
            application.UpdateDraftInput(
                version_id=draft.pk, good_from=90, poor_below=50, checks=checks("shine", "sort", "sustain", "shine")
            ),
            actor=admin,
        )
        rows = list(
            FiveSCheck.objects.filter(version=saved).order_by("pillar", "position").values_list("pillar", "position")
        )
        assert sorted(rows) == [("shine", 1), ("shine", 2), ("sort", 1), ("sustain", 1)]
        assert (saved.good_from, saved.poor_below) == (90, 50)

    def test_bad_checks_and_bands_are_refused(self, admin):
        draft = FiveSTemplateVersion.objects.get(template=new_template(admin))
        with pytest.raises(InvalidTemplateError):
            application.update_draft(application.UpdateDraftInput(version_id=draft.pk, checks=()), actor=admin)
        bad = (application.CheckInput(pillar="sort", prompt="Labels", weight=5),)
        with pytest.raises(InvalidTemplateError) as error:
            application.update_draft(application.UpdateDraftInput(version_id=draft.pk, checks=bad), actor=admin)
        assert (error.value.details or {})["checks"] == {"0": "Weight is 1, 2 or 3."}
        with pytest.raises(InvalidTemplateError):
            application.update_draft(
                application.UpdateDraftInput(version_id=draft.pk, good_from=40, poor_below=60), actor=admin
            )

    def test_a_draft_copies_the_published_version_and_only_one_draft_exists(self, admin):
        template = seed_template()
        published = FiveSTemplateVersion.objects.get(template=template, status="published")
        draft = application.create_draft(template.pk, actor=admin)
        assert draft.version == published.version + 1
        assert draft.checks.count() == published.checks.count()
        assert set(draft.checks.values_list("prompt", flat=True)) == set(
            published.checks.values_list("prompt", flat=True)
        )
        with pytest.raises(FiveSDraftExistsError):
            application.create_draft(template.pk, actor=admin)

    def test_published_and_retired_versions_never_change(self, admin):
        published = FiveSTemplateVersion.objects.get(template=seed_template(), status="published")
        with pytest.raises(FiveSTemplateVersionLockedError):
            application.update_draft(
                application.UpdateDraftInput(version_id=published.pk, checks=checks("sort")), actor=admin
            )


class TestPublishAndRetire:
    def test_publish_retires_the_previous_version_and_new_audits_use_it(self, admin, operator):
        template = seed_template()
        old = FiveSTemplateVersion.objects.get(template=template, status="published")
        draft = application.create_draft(template.pk, actor=admin)
        application.update_draft(
            application.UpdateDraftInput(version_id=draft.pk, checks=checks("sort", "set_in_order", "shine")),
            actor=admin,
        )
        published = application.publish_version(draft.pk, actor=admin)

        assert published.status == "published"
        assert published.published_by == admin
        old.refresh_from_db()
        assert old.status == "retired"
        audit = start(operator, make_room())
        assert audit.template_version_id == published.pk
        assert audit.answers.count() == 3
        # Publishing again is a no-op.
        assert application.publish_version(draft.pk, actor=admin).status == "published"

    def test_an_empty_draft_cannot_be_published(self, admin):
        draft = FiveSTemplateVersion.objects.get(template=new_template(admin))
        with pytest.raises(InvalidTemplateError):
            application.publish_version(draft.pk, actor=admin)

    def test_retire_refuses_while_an_active_schedule_uses_the_checklist(self, admin):
        template = seed_template()
        published = FiveSTemplateVersion.objects.get(template=template, status="published")
        schedule = application.create_schedule(
            application.CreateScheduleInput(
                target_kind="room",
                target_id=make_room().pk,
                template_id=template.pk,
                cadence="monthly",
                start_date=timezone.localdate(),
            ),
            actor=admin,
        )
        with pytest.raises(FiveSTemplateInUseError):
            application.retire_version(published.pk, actor=admin)

        application.deactivate_schedule(schedule.pk, actor=admin)
        assert application.retire_version(published.pk, actor=admin).status == "retired"

    def test_retiring_a_draft_throws_its_checks_away(self, admin):
        draft = application.create_draft(seed_template().pk, actor=admin)
        assert application.retire_version(draft.pk, actor=admin).status == "retired"
        assert not FiveSCheck.objects.filter(version_id=draft.pk).exists()
        assert application.create_draft(seed_template().pk, actor=admin).status == "draft"
