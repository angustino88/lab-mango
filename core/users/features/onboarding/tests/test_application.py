"""Commands on the caller's guide tracks, against the real database."""

from datetime import timedelta
from typing import cast

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.users.features.onboarding.application import (
    CompleteStepInput,
    TrackInput,
    acknowledge_onboarding_rules,
    complete_onboarding_step,
    complete_onboarding_track,
    dismiss_onboarding_track,
    reset_onboarding_track,
)
from core.users.features.onboarding.contracts import ActorContext
from core.users.features.onboarding.exceptions import OnboardingStepInvalid, OnboardingTrackNotFound
from core.users.features.onboarding.queries import get_onboarding, is_new_account
from core.users.models import User, UserOnboardingTrack
from core.users.tests.factories import UserFactory


def new_user() -> User:
    return cast(User, UserFactory())


MEMBER = frozenset({"dashboard.read", "bench_booking.manage_own"})
COORD = MEMBER | {"lab_operations.manage"}


@pytest.fixture
def actor(db):
    return ActorContext(user_id=new_user().pk, permissions=MEMBER)


def test_complete_step_starts_the_track_and_is_idempotent(actor):
    first = complete_onboarding_step(actor=actor, data=CompleteStepInput("member_v1", "workspace"))
    again = complete_onboarding_step(actor=actor, data=CompleteStepInput("member_v1", "workspace"))

    assert first.status == "in_progress"
    assert again.completed_steps == ("workspace",)
    assert UserOnboardingTrack.objects.get(user_id=actor.user_id).version == 2


def test_complete_step_keeps_order_and_reopens_a_dismissed_track(actor):
    dismiss_onboarding_track(actor=actor, data=TrackInput("member_v1"))
    complete_onboarding_step(actor=actor, data=CompleteStepInput("member_v1", "dashboard"))
    state = complete_onboarding_step(actor=actor, data=CompleteStepInput("member_v1", "booking"))

    assert state.status == "in_progress"
    assert state.completed_steps == ("dashboard", "booking")


@pytest.mark.parametrize("step_key", ["", "Upper", "has space", "-lead", "x" * 65])
def test_complete_step_rejects_malformed_keys(actor, step_key):
    with pytest.raises(OnboardingStepInvalid):
        complete_onboarding_step(actor=actor, data=CompleteStepInput("member_v1", step_key))
    assert not UserOnboardingTrack.objects.exists()


def test_complete_step_refuses_past_the_step_limit(actor):
    UserOnboardingTrack.objects.create(
        user_id=actor.user_id,
        track_key="member_v1",
        status="in_progress",
        completed_steps=[f"s{i}" for i in range(UserOnboardingTrack.MAX_STEPS)],
    )
    with pytest.raises(OnboardingStepInvalid):
        complete_onboarding_step(actor=actor, data=CompleteStepInput("member_v1", "one-more"))


def test_tracks_follow_permissions(actor):
    with pytest.raises(OnboardingTrackNotFound):
        complete_onboarding_track(actor=actor, data=TrackInput("coord_v1"))
    with pytest.raises(OnboardingTrackNotFound):
        complete_onboarding_track(actor=actor, data=TrackInput("unknown_v9"))

    coordinator = ActorContext(user_id=actor.user_id, permissions=COORD)
    assert complete_onboarding_track(actor=coordinator, data=TrackInput("coord_v1")).status == "completed"


def test_complete_keeps_the_first_finish_time(actor):
    first = complete_onboarding_track(actor=actor, data=TrackInput("member_v1"))
    again = complete_onboarding_track(actor=actor, data=TrackInput("member_v1"))

    assert first.completed_at is not None
    assert again.completed_at == first.completed_at


def test_dismiss_leaves_a_finished_track_finished(actor):
    complete_onboarding_track(actor=actor, data=TrackInput("member_v1"))
    assert dismiss_onboarding_track(actor=actor, data=TrackInput("member_v1")).status == "completed"


def test_reset_clears_progress_but_keeps_the_rules_acknowledgement(actor):
    complete_onboarding_step(actor=actor, data=CompleteStepInput("member_v1", "workspace"))
    acknowledged = acknowledge_onboarding_rules(actor=actor, data=TrackInput("member_v1")).rules_acknowledged_at
    complete_onboarding_track(actor=actor, data=TrackInput("member_v1"))

    state = reset_onboarding_track(actor=actor, data=TrackInput("member_v1"))

    assert state.status == "not_started"
    assert state.completed_steps == ()
    assert state.completed_at is None
    assert state.rules_acknowledged_at == acknowledged


def test_acknowledge_keeps_the_first_time(actor):
    first = acknowledge_onboarding_rules(actor=actor, data=TrackInput("member_v1"))
    again = acknowledge_onboarding_rules(actor=actor, data=TrackInput("member_v1"))
    assert again.rules_acknowledged_at == first.rules_acknowledged_at


def test_progress_is_per_person(actor):
    other = ActorContext(user_id=new_user().pk, permissions=MEMBER)
    complete_onboarding_track(actor=actor, data=TrackInput("member_v1"))

    assert get_onboarding(actor=other).tracks[0].status == "not_started"
    assert get_onboarding(actor=actor).tracks[0].status == "completed"


def test_get_onboarding_lists_open_tracks_without_creating_rows(actor):
    coordinator = ActorContext(user_id=actor.user_id, permissions=COORD | {"finance.manage"})
    state = get_onboarding(actor=coordinator)

    assert [track.track_key for track in state.tracks] == ["member_v1", "coord_v1", "finance_v1"]
    assert {track.status for track in state.tracks} == {"not_started"}
    assert not UserOnboardingTrack.objects.exists()


def test_new_account_window():
    now = timezone.now()
    assert is_new_account(now - timedelta(days=1), now=now)
    assert not is_new_account(now - timedelta(days=60), now=now)
    assert not is_new_account(None, now=now)


def test_new_is_counted_from_the_first_sign_in_not_from_account_creation(actor):
    users = get_user_model().objects.filter(pk=actor.user_id)
    users.update(date_joined=timezone.now() - timedelta(days=90))
    assert not get_onboarding(actor=actor).is_new_user

    users.update(first_signed_in_at=timezone.now() - timedelta(days=1))
    assert get_onboarding(actor=actor).is_new_user

    users.update(first_signed_in_at=timezone.now() - timedelta(days=60))
    assert not get_onboarding(actor=actor).is_new_user


@pytest.mark.django_db
def test_database_guards_one_row_per_track_and_completion_time():
    user = new_user()
    UserOnboardingTrack.objects.create(user=user, track_key="member_v1")
    with pytest.raises(IntegrityError), transaction.atomic():
        UserOnboardingTrack.objects.create(user=user, track_key="member_v1")
    with pytest.raises(IntegrityError), transaction.atomic():
        UserOnboardingTrack.objects.create(user=user, track_key="coord_v1", status="completed")
    with pytest.raises(IntegrityError), transaction.atomic():
        UserOnboardingTrack.objects.create(user=user, track_key="nope_v1")
