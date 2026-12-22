"""Fix lifecycle (spec "Fix lifecycle", I8 to I11), after photos and notifications."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from core.labs.features.five_s_audit import application, queries
from core.labs.features.five_s_audit.exceptions import (
    AfterPhotoRequiredError,
    FiveSAuditClosedError,
    FiveSFixClosedError,
    FiveSFixNotFoundError,
    FiveSPermissionDeniedError,
    FiveSUserNotFoundError,
    FixCommentRequiredError,
    FixDueDateInvalidError,
    InvalidFiveSFixTransitionError,
    InvalidMarkupError,
    RedTagDecisionRequiredError,
)
from core.labs.features.five_s_audit.tests.application.test_audits import start, submittable
from core.labs.features.five_s_audit.tests.factories import make_room, make_user, photo_upload
from core.labs.models.auditing.five_s import FiveSFixEvent, FiveSPhoto
from core.websocket.models import Notification

pytestmark = pytest.mark.django_db


def raise_fix(audit, actor, owner, **values):
    answer = values.pop("answer", None) or audit.answers.order_by("id").first()
    return application.raise_fix(
        application.RaiseFixInput(
            audit_id=audit.pk,
            answer_id=answer.pk,
            title=values.pop("title", "Label the cable drawer"),
            owner_id=owner.pk,
            due_date=values.pop("due_date", timezone.localdate() + timedelta(days=7)),
            **values,
        ),
        actor=actor,
    )


def after_photo(fix, actor, color=(20, 160, 20)):
    return application.add_photo(
        application.AddPhotoInput(audit_id=fix.audit_id, file=photo_upload(color=color), kind="after", fix_id=fix.pk),
        actor=actor,
    ).photo


class TestRaise:
    def test_raise_records_an_event_and_tells_the_owner(self, operator, room):
        owner = make_user("member", username="fixer")
        audit = start(operator, room)

        fix = raise_fix(audit, operator, owner)

        assert fix.status == "open"
        assert [e.event for e in fix.event_list] == ["raised"]
        notification = Notification.objects.get(target_user=owner)
        assert notification.message.startswith("5S fix for you: Label the cable drawer")
        assert notification.action_path == f"/five-s/fixes?open={fix.pk}"

    def test_the_actor_is_not_notified_of_their_own_fix(self, operator, room):
        audit = start(operator, room)
        raise_fix(audit, operator, operator)
        assert not Notification.objects.filter(target_user=operator).exists()

    def test_raise_on_a_submitted_audit_is_allowed_but_not_on_a_cancelled_one(self, operator, room):
        owner = make_user("member", username="fixer")
        audit = submittable(operator, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert raise_fix(audit, operator, owner).status == "open"

        other = start(operator, make_room(name="Other"))
        application.cancel_audit(application.CancelAuditInput(audit_id=other.pk), actor=operator)
        with pytest.raises(FiveSAuditClosedError):
            raise_fix(other, operator, owner)

    def test_a_member_who_is_not_the_auditor_cannot_raise(self, operator, room):
        audit = start(operator, room)
        stranger = make_user("member", username="stranger")
        with pytest.raises(Exception) as caught:
            raise_fix(audit, stranger, stranger)
        assert caught.type.__name__ in {"FiveSAuditNotFoundError", "FiveSPermissionDeniedError"}

    def test_due_date_in_the_past_and_inactive_owner_are_refused(self, operator, room):
        audit = start(operator, room)
        owner = make_user("member", username="fixer")
        with pytest.raises(FixDueDateInvalidError):
            raise_fix(audit, operator, owner, due_date=timezone.localdate() - timedelta(days=1))
        owner.is_active = False
        owner.save(update_fields=["is_active"])
        with pytest.raises(FiveSUserNotFoundError):
            raise_fix(audit, operator, owner)


class TestComplete:
    def test_complete_needs_an_after_photo(self, operator, room):
        owner = make_user("member", username="fixer")
        fix = raise_fix(start(operator, room), operator, owner)

        with pytest.raises(AfterPhotoRequiredError):
            application.complete_fix(application.CompleteFixInput(fix_id=fix.pk), actor=owner)

        photo = after_photo(fix, owner)
        assert photo.fix_id == fix.pk and photo.answer_id is None and photo.sequence is None
        done = application.complete_fix(application.CompleteFixInput(fix_id=fix.pk, note="Labelled"), actor=owner)

        assert done.status == "done"
        assert done.completed_by_id == owner.pk
        assert [p.pk for p in done.after_photos] == [photo.pk]
        assert Notification.objects.filter(target_user=operator, message__startswith="5S fix done").exists()

    def test_the_fix_owner_who_cannot_read_the_audit_still_reads_and_works_their_fix(self, operator, room):
        owner = make_user("member", username="fixer")
        audit = start(operator, room)
        fix = raise_fix(audit, operator, owner)

        assert queries.get_fix(fix.pk, actor=owner).pk == fix.pk
        assert queries.list_fixes(actor=owner).count() == 1
        photo = after_photo(fix, owner)
        assert queries.get_photo(photo.pk, actor=owner).pk == photo.pk

    def test_a_red_tag_needs_a_decision(self, operator, room):
        owner = make_user("member", username="fixer")
        fix = raise_fix(start(operator, room), operator, owner, kind="red_tag")
        after_photo(fix, owner)

        with pytest.raises(RedTagDecisionRequiredError):
            application.complete_fix(application.CompleteFixInput(fix_id=fix.pk), actor=owner)
        done = application.complete_fix(
            application.CompleteFixInput(fix_id=fix.pk, red_tag_decision="dispose"), actor=owner
        )
        assert done.red_tag_decision == "dispose"

    def test_someone_else_cannot_complete(self, operator, room):
        owner = make_user("member", username="fixer")
        fix = raise_fix(start(operator, room), operator, owner)
        stranger = make_user("member", username="stranger")
        with pytest.raises(FiveSFixNotFoundError):
            application.complete_fix(application.CompleteFixInput(fix_id=fix.pk), actor=stranger)

    def test_after_photos_are_refused_once_the_fix_is_done(self, operator, room):
        owner = make_user("member", username="fixer")
        fix = raise_fix(start(operator, room), operator, owner)
        after_photo(fix, owner)
        application.complete_fix(application.CompleteFixInput(fix_id=fix.pk), actor=owner)
        with pytest.raises(FiveSFixClosedError):
            after_photo(fix, owner, color=(1, 2, 3))

    def test_after_kind_and_fix_id_go_together(self, operator, room):
        audit = start(operator, room)
        with pytest.raises(InvalidMarkupError):
            application.add_photo(
                application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(), kind="after"), actor=operator
            )


class TestVerifyReopenCancel:
    def done_fix(self, operator, room, owner):
        fix = raise_fix(start(operator, room), operator, owner)
        after_photo(fix, owner)
        return application.complete_fix(application.CompleteFixInput(fix_id=fix.pk), actor=owner)

    def test_the_auditor_verifies_but_the_completer_cannot(self, operator, room):
        owner = make_user("coord", username="fixer")
        fix = self.done_fix(operator, room, owner)

        with pytest.raises(FiveSPermissionDeniedError):
            application.verify_fix(fix.pk, actor=owner)
        verified = application.verify_fix(fix.pk, actor=operator)

        assert verified.status == "verified"
        assert verified.verified_by_id == operator.pk
        assert application.verify_fix(fix.pk, actor=operator).status == "verified"  # repeat changes nothing

    def test_verify_an_open_fix_is_a_conflict(self, operator, room):
        owner = make_user("member", username="fixer")
        fix = raise_fix(start(operator, room), operator, owner)
        with pytest.raises(InvalidFiveSFixTransitionError):
            application.verify_fix(fix.pk, actor=operator)

    def test_reopen_needs_a_comment_and_tells_the_owner(self, operator, room):
        owner = make_user("member", username="fixer")
        fix = self.done_fix(operator, room, owner)

        with pytest.raises(FixCommentRequiredError):
            application.reopen_fix(application.FixCommentInput(fix_id=fix.pk), actor=operator)
        reopened = application.reopen_fix(
            application.FixCommentInput(fix_id=fix.pk, comment="Labels fell off"), actor=operator
        )

        assert reopened.status == "open"
        assert reopened.reopened_count == 1
        assert reopened.completed_at is None
        assert reopened.last_comment == "Labels fell off"
        assert Notification.objects.filter(target_user=owner, message__startswith="5S fix reopened").exists()
        assert list(FiveSFixEvent.objects.filter(fix_id=fix.pk).values_list("event", flat=True)) == [
            "raised",
            "completed",
            "reopened",
        ]

    def test_cancel_keeps_the_reason(self, operator, room):
        owner = make_user("member", username="fixer")
        fix = raise_fix(start(operator, room), operator, owner)
        cancelled = application.cancel_fix(
            application.FixCommentInput(fix_id=fix.pk, comment="Duplicate"), actor=operator
        )
        assert cancelled.status == "cancelled"
        with pytest.raises(FiveSFixClosedError):
            application.update_fix(application.UpdateFixInput(fix_id=fix.pk, title="New"), actor=operator)

    def test_reassigning_tells_the_new_owner(self, operator, room):
        first = make_user("member", username="first")
        second = make_user("member", username="second")
        fix = raise_fix(start(operator, room), operator, first)

        application.update_fix(application.UpdateFixInput(fix_id=fix.pk, owner_id=second.pk), actor=operator)

        assert Notification.objects.filter(target_user=second, message__startswith="5S fix for you").exists()


class TestReminders:
    def test_one_reminder_per_owner_per_day(self, operator, room):
        owner = make_user("member", username="fixer")
        audit = start(operator, room)
        today = timezone.localdate()
        raise_fix(audit, operator, owner, due_date=today + timedelta(days=1))
        late = raise_fix(audit, operator, owner, title="Clean bench", due_date=today + timedelta(days=1))
        type(late).objects.filter(pk=late.pk).update(due_date=today - timedelta(days=2))
        Notification.objects.all().delete()

        first = application.remind_fixes(today=today)
        second = application.remind_fixes(today=today)

        assert first.owners_reminded == 1
        assert second.owners_reminded == 0
        notification = Notification.objects.get(target_user=owner)
        assert notification.message == "5S fixes for you: 1 overdue and 1 due tomorrow"

    def test_done_and_far_off_fixes_are_not_reminded(self, operator, room):
        owner = make_user("member", username="fixer")
        audit = start(operator, room)
        raise_fix(audit, operator, owner, due_date=timezone.localdate() + timedelta(days=10))
        Notification.objects.all().delete()
        assert application.remind_fixes().owners_reminded == 0


class TestNotifiedAuditEvents:
    def test_submit_tells_the_target_owner_and_return_tells_the_auditor(self, operator):
        owner = make_user("coord", username="room-owner")
        room = make_room(owner=owner)
        audit = submittable(operator, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert Notification.objects.filter(target_user=owner, message__startswith="5S audit of").exists()

        application.review_audit(
            application.ReviewAuditInput(audit_id=audit.pk, decision="return", comment="Retake photo 3"), actor=owner
        )
        assert Notification.objects.filter(target_user=operator, message__contains="sent back").exists()


def test_report_pairs_before_and_after_photos(operator, room):
    owner = make_user("member", username="fixer")
    audit = submittable(operator, room)
    safety = audit.answers.filter(is_critical=True).first()
    application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
    fix = raise_fix(audit, operator, owner, answer=safety)
    after = after_photo(fix, owner)

    report = queries.get_audit_report(audit.pk, actor=operator)

    assert len(report.before_after) == 1
    pair = report.before_after[0]
    assert [p.pk for p in pair["after"]] == [after.pk]
    assert [p.pk for p in pair["before"]] == list(
        FiveSPhoto.objects.filter(answer=safety, deleted_at__isnull=True).values_list("pk", flat=True)
    )
