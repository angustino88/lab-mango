"""Audit commands against PostgreSQL: start, answer, walk date, submit, review, cancel and their guards."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.db import close_old_connections
from django.utils import timezone

from core.labs.features.five_s_audit import application
from core.labs.features.five_s_audit.exceptions import (
    AnswersMissingError,
    ConductedOnInvalidError,
    ConductedOnRequiredError,
    FiveSAuditClosedError,
    FiveSAuditNotFoundError,
    FiveSAuditOpenError,
    FiveSAuditReturnLimitError,
    FiveSPermissionDeniedError,
    InvalidAnswerError,
    InvalidFiveSAuditTransitionError,
    PhotoRequiredError,
    ReviewerIsAuditorError,
    TargetKindNotAllowedError,
)
from core.labs.features.five_s_audit.tests.factories import (
    make_bench,
    make_room,
    make_user,
    photo_upload,
    seed_template,
)
from core.labs.models.auditing.five_s import (
    FiveSAnswer,
    FiveSAudit,
    FiveSCheck,
    FiveSTemplate,
    FiveSTemplateVersion,
)

pytestmark = pytest.mark.django_db


def start(actor, target, *, kind="room", entry_mode="live"):
    return application.start_audit(
        application.StartAuditInput(
            template_id=seed_template(kind).pk, entry_mode=entry_mode, target_kind=kind, target_id=target.pk
        ),
        actor=actor,
    )


def answer_all(audit, actor, score=5):
    for answer in audit.answers.all():
        application.save_answer(
            application.SaveAnswerInput(audit_id=audit.pk, answer_id=answer.pk, score=score), actor=actor
        )


def add_overview(audit, actor, color=(10, 10, 10)):
    return application.add_photo(
        application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(color=color), kind="overview"), actor=actor
    ).photo


def submittable(actor, target, *, entry_mode="live"):
    """All checks scored 5, an overview photo, and a photo on the first safety check."""
    audit = start(actor, target, entry_mode=entry_mode)
    answer_all(audit, actor)
    add_overview(audit, actor)
    safety = audit.answers.filter(is_critical=True).first()
    application.add_photo(
        application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(color=(90, 90, 200)), answer_id=safety.pk),
        actor=actor,
    )
    return audit


class TestStart:
    def test_start_snapshots_the_published_checks_in_pillar_order(self, operator, room):
        audit = start(operator, room)

        assert audit.status == "in_progress"
        assert audit.target_room_id == room.pk
        assert audit.auditor_id == operator.pk
        assert audit.conducted_date == timezone.localdate()  # live entry starts on the walk day (I12)
        answers = list(audit.answers.all())
        assert len(answers) == 20
        assert [a.pillar for a in answers[:4]] == ["sort"] * 4
        assert answers[-1].pillar == "sustain"
        critical = next(a for a in answers if a.prompt.startswith("No damaged cables"))
        assert critical.is_critical and critical.weight == 3

    def test_paper_entry_has_no_walk_date_until_entered(self, operator, room):
        assert start(operator, room, entry_mode="paper").conducted_date is None

    def test_second_open_audit_of_a_target_is_a_conflict_naming_the_open_one(self, operator, room):
        first = start(operator, room)

        with pytest.raises(FiveSAuditOpenError) as raised:
            start(make_user("coord"), room)

        assert raised.value.details == {"open_audit_id": str(first.pk)}
        assert FiveSAudit.objects.filter(target_room=room).count() == 1

    def test_target_owner_self_audits_without_conduct(self, member):
        own = make_room(owner=member)
        assert start(member, own).auditor_id == member.pk

    def test_member_cannot_audit_a_target_they_do_not_own(self, member, room):
        with pytest.raises(FiveSPermissionDeniedError):
            start(member, room)

    def test_start_by_qr_uid(self, operator):
        bench = make_bench()
        audit = application.start_audit(
            application.StartAuditInput(
                template_id=seed_template("bench").pk, entry_mode="paper", target_uid=bench.uid
            ),
            actor=operator,
        )
        assert audit.target_kind == "bench" and audit.target_bench_id == bench.pk

    def test_template_limited_to_rooms_refuses_a_bench(self, operator):
        template = FiveSTemplate.objects.create(code="rooms-only", name="Rooms only", target_kinds=["room"])
        version = FiveSTemplateVersion.objects.create(
            template=template, version=1, status="published", published_at=timezone.now()
        )
        FiveSCheck.objects.create(version=version, pillar="sort", position=1, prompt="Tidy", weight=1)
        with pytest.raises(TargetKindNotAllowedError):
            application.start_audit(
                application.StartAuditInput(
                    template_id=template.pk, entry_mode="live", target_kind="bench", target_id=make_bench().pk
                ),
                actor=operator,
            )

    def test_editing_a_check_later_never_changes_an_answer_snapshot(self, operator, room):
        audit = start(operator, room)
        check = FiveSCheck.objects.get(pk=audit.answers.first().template_check_id)
        old_prompt = check.prompt
        FiveSCheck.objects.filter(pk=check.pk).update(prompt="Changed later")

        assert FiveSAnswer.objects.get(audit=audit, template_check=check).prompt == old_prompt


@pytest.mark.django_db(transaction=True)
def test_two_auditors_starting_the_same_room_at_once_create_one_audit():
    room = make_room()
    users = [make_user("coord"), make_user("coord")]
    seed_template()
    barrier = threading.Barrier(2)
    results: list[str] = []

    def run(user):
        close_old_connections()
        barrier.wait()
        try:
            start(user, room)
            results.append("created")
        except FiveSAuditOpenError:
            results.append("conflict")
        except Exception as exc:  # noqa: BLE001 - recorded so the assertion shows it
            results.append(repr(exc))
        finally:
            close_old_connections()

    threads = [threading.Thread(target=run, args=(user,)) for user in users]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == ["conflict", "created"]
    assert FiveSAudit.objects.filter(target_room=room).count() == 1


class TestAnswers:
    def test_save_answer_is_a_target_state(self, operator, room):
        audit = start(operator, room)
        answer = audit.answers.first()
        command = application.SaveAnswerInput(audit_id=audit.pk, answer_id=answer.pk, score=3, remark=" two cables ")

        application.save_answer(command, actor=operator)
        saved = application.save_answer(command, actor=operator)

        assert (saved.score, saved.not_applicable, saved.remark) == (3, False, "two cables")
        assert saved.answered_by_id == operator.pk

    def test_score_and_not_applicable_together_are_refused(self, operator, room):
        audit = start(operator, room)
        with pytest.raises(InvalidAnswerError):
            application.save_answer(
                application.SaveAnswerInput(
                    audit_id=audit.pk, answer_id=audit.answers.first().pk, score=2, not_applicable=True
                ),
                actor=operator,
            )

    def test_answers_are_closed_once_submitted(self, operator, room):
        audit = submittable(operator, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        with pytest.raises(FiveSAuditClosedError):
            application.save_answer(
                application.SaveAnswerInput(audit_id=audit.pk, answer_id=audit.answers.first().pk, score=1),
                actor=operator,
            )

    def test_an_unrelated_member_cannot_see_the_audit(self, operator, member, room):
        audit = start(operator, room)
        with pytest.raises(FiveSAuditNotFoundError):
            application.save_answer(
                application.SaveAnswerInput(audit_id=audit.pk, answer_id=audit.answers.first().pk, score=1),
                actor=member,
            )

    def test_an_operator_enters_a_colleagues_paper_sheet(self, room):
        owner = make_user("member")
        own = make_room(owner=owner)
        audit = start(owner, own, entry_mode="paper")
        clerk = make_user("coord")
        saved = application.save_answer(
            application.SaveAnswerInput(audit_id=audit.pk, answer_id=audit.answers.first().pk, score=4), actor=clerk
        )
        assert saved.answered_by_id == clerk.pk


class TestWalkDate:
    def test_walk_date_cannot_be_in_the_future(self, operator, room):
        audit = start(operator, room, entry_mode="paper")
        with pytest.raises(ConductedOnInvalidError):
            application.update_audit(
                application.UpdateAuditInput(
                    audit_id=audit.pk, conducted_date=timezone.localdate() + timedelta(days=1)
                ),
                actor=operator,
            )

    def test_walk_date_may_be_the_day_before_the_start_but_not_earlier(self, operator, room):
        audit = start(operator, room, entry_mode="paper")
        yesterday = timezone.localdate() - timedelta(days=1)
        updated = application.update_audit(
            application.UpdateAuditInput(audit_id=audit.pk, conducted_date=yesterday), actor=operator
        )
        assert updated.conducted_date == yesterday
        with pytest.raises(ConductedOnInvalidError):
            application.update_audit(
                application.UpdateAuditInput(audit_id=audit.pk, conducted_date=yesterday - timedelta(days=1)),
                actor=operator,
            )

    def test_switching_entry_mode_keeps_answers(self, operator, room):
        audit = start(operator, room, entry_mode="paper")
        answer_all(audit, operator, score=4)
        switched = application.update_audit(
            application.UpdateAuditInput(audit_id=audit.pk, entry_mode="live"), actor=operator
        )
        assert switched.entry_mode == "live"
        assert all(a.score == 4 for a in switched.answers.all())


class TestSubmit:
    def test_submit_freezes_scores(self, operator, room):
        audit = submittable(operator, room)

        submitted = application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)

        assert submitted.status == "submitted"
        assert submitted.total_pct == 100
        assert submitted.band == "good"
        assert submitted.pillar_pct == {p: 100 for p in ("sort", "set_in_order", "shine", "standardize", "sustain")}
        assert submitted.submitted_by_id == operator.pk

    def test_submitting_twice_returns_the_submitted_audit(self, operator, room):
        audit = submittable(operator, room)
        first = application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        again = application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert again.submitted_at == first.submitted_at

    def test_unanswered_checks_block_submit_and_are_listed(self, operator, room):
        audit = start(operator, room)
        add_overview(audit, operator)
        with pytest.raises(AnswersMissingError) as raised:
            application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert len(raised.value.details["answers"]) == 20

    def test_photos_are_optional_without_a_safety_problem(self, operator, room):
        audit = start(operator, room)
        answer_all(audit, operator)
        for answer in audit.answers.filter(is_critical=False):
            application.save_answer(
                application.SaveAnswerInput(audit_id=audit.pk, answer_id=answer.pk, score=0), actor=operator
            )
        submitted = application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert submitted.status == "submitted"

    def test_one_safety_problem_without_a_photo_blocks_submit(self, operator, room):
        audit = submittable(operator, room)
        low = audit.answers.filter(is_critical=True).last()
        application.save_answer(
            application.SaveAnswerInput(audit_id=audit.pk, answer_id=low.pk, score=4), actor=operator
        )
        with pytest.raises(PhotoRequiredError) as raised:
            application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert set(raised.value.details["answers"]) == {str(low.pk)}

        application.add_photo(
            application.AddPhotoInput(audit_id=audit.pk, file=photo_upload(color=(1, 2, 3)), answer_id=low.pk),
            actor=operator,
        )
        assert application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator).status == (
            "submitted"
        )

    def test_always_rule_needs_a_photo_even_for_a_perfect_score(self, operator, room):
        audit = start(operator, room)
        answer_all(audit, operator)
        add_overview(audit, operator)
        always = audit.answers.first()
        audit.answers.filter(pk=always.pk).update(photo_rule="always")
        with pytest.raises(PhotoRequiredError) as raised:
            application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert set(raised.value.details["answers"]) == {str(always.pk)}

    def test_overview_photo_is_required_when_the_checklist_says_so(self, operator, room):
        audit = start(operator, room)
        FiveSTemplateVersion.objects.filter(pk=audit.template_version_id).update(require_overview_photo=True)
        answer_all(audit, operator)
        with pytest.raises(PhotoRequiredError) as raised:
            application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        assert "overview" in raised.value.details

    def test_paper_audit_needs_its_walk_date(self, operator, room):
        audit = submittable(operator, room, entry_mode="paper")
        with pytest.raises(ConductedOnRequiredError):
            application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        done = application.submit_audit(
            application.SubmitAuditInput(audit_id=audit.pk, conducted_date=timezone.localdate()), actor=operator
        )
        assert done.conducted_date == timezone.localdate()


class TestReview:
    def test_owner_approves(self, operator):
        owner = make_user("member")
        target = make_room(owner=owner)
        audit = submittable(operator, target)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)

        reviewed = application.review_audit(
            application.ReviewAuditInput(audit_id=audit.pk, decision="approve"), actor=owner
        )

        assert reviewed.status == "reviewed" and reviewed.reviewer_id == owner.pk

    def test_return_once_clears_scores_and_a_second_return_is_refused(self, operator, room):
        audit = submittable(operator, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        reviewer = make_user("coord")

        returned = application.review_audit(
            application.ReviewAuditInput(audit_id=audit.pk, decision="return", comment="Add the bin photo"),
            actor=reviewer,
        )
        assert returned.status == "in_progress"
        assert returned.total_pct is None and returned.band == ""
        assert returned.returned_count == 1

        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        with pytest.raises(FiveSAuditReturnLimitError):
            application.review_audit(
                application.ReviewAuditInput(audit_id=audit.pk, decision="return", comment="Again"), actor=reviewer
            )

    def test_auditor_cannot_review_their_own_audit(self, operator, room):
        audit = submittable(operator, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        with pytest.raises(ReviewerIsAuditorError):
            application.review_audit(
                application.ReviewAuditInput(audit_id=audit.pk, decision="approve"), actor=operator
            )

    def test_admin_reviews_own_audit_of_an_ownerless_target(self, admin, room):
        audit = submittable(admin, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=admin)
        reviewed = application.review_audit(
            application.ReviewAuditInput(audit_id=audit.pk, decision="approve"), actor=admin
        )
        assert reviewed.status == "reviewed"

    def test_review_of_an_in_progress_audit_is_a_conflict(self, operator, room):
        audit = start(operator, room)
        with pytest.raises(InvalidFiveSAuditTransitionError):
            application.review_audit(
                application.ReviewAuditInput(audit_id=audit.pk, decision="approve"), actor=make_user("coord")
            )


class TestCancel:
    def test_auditor_cancels_and_keeps_answers(self, operator, room):
        audit = start(operator, room)
        answer_all(audit, operator, score=3)
        cancelled = application.cancel_audit(
            application.CancelAuditInput(audit_id=audit.pk, reason="Room closed"), actor=operator
        )
        assert cancelled.status == "cancelled" and cancelled.cancel_reason == "Room closed"
        assert all(a.score == 3 for a in cancelled.answers.all())
        assert start(operator, room).status == "in_progress"  # the target is free again

    def test_other_operator_without_manage_cannot_cancel(self, operator, room):
        audit = start(operator, room)
        with pytest.raises(FiveSPermissionDeniedError):
            application.cancel_audit(application.CancelAuditInput(audit_id=audit.pk), actor=make_user("coord"))

    def test_submitted_audit_cannot_be_cancelled(self, operator, room):
        audit = submittable(operator, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
        with pytest.raises(InvalidFiveSAuditTransitionError):
            application.cancel_audit(application.CancelAuditInput(audit_id=audit.pk), actor=operator)
