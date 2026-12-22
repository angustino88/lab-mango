"""Commands on the caller's own guide tracks.

Every command is idempotent: running it twice leaves the same state and returns the same track, so a retried
request is safe without an ``Idempotency-Key``. Race guard: the ``users_onboarding_one_row_per_track`` unique
constraint (``get_or_create``) plus a row lock (``select_for_update``) taken by every writer of the row.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from core.users.features.onboarding.contracts import ActorContext, OnboardingTrackState
from core.users.features.onboarding.exceptions import OnboardingStepInvalid
from core.users.features.onboarding.queries import ensure_track_available, track_state
from core.users.models import UserOnboardingTrack

STEP_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
Status = UserOnboardingTrack.Status


@dataclass(frozen=True)
class CompleteStepInput:
    track_key: str
    step_key: str


@dataclass(frozen=True)
class TrackInput:
    track_key: str


def _change_track(
    *, actor: ActorContext, track_key: str, change: Callable[[UserOnboardingTrack], bool]
) -> OnboardingTrackState:
    """Lock the actor's row for ``track_key`` (creating it), apply ``change`` and save when it changed anything."""
    ensure_track_available(actor=actor, track_key=track_key)
    with transaction.atomic():
        UserOnboardingTrack.objects.get_or_create(user_id=actor.user_id, track_key=track_key)
        row = UserOnboardingTrack.objects.select_for_update().get(user_id=actor.user_id, track_key=track_key)
        if change(row):
            row.version += 1
            row.save()
    return track_state(row, track_key=track_key)


def complete_onboarding_step(*, actor: ActorContext, data: CompleteStepInput) -> OnboardingTrackState:
    """Record one finished module. A not started or dismissed track becomes in progress; a finished one stays."""
    if not STEP_KEY_PATTERN.match(data.step_key):
        raise OnboardingStepInvalid(details={"step_key": ["Use 1 to 64 lowercase letters, digits or hyphens."]})

    def change(row: UserOnboardingTrack) -> bool:
        steps = list(row.completed_steps or [])
        changed = False
        if data.step_key not in steps:
            if len(steps) >= UserOnboardingTrack.MAX_STEPS:
                raise OnboardingStepInvalid(details={"step_key": ["This track already keeps the most steps it can."]})
            steps.append(data.step_key)
            row.completed_steps = steps
            changed = True
        if row.status in (Status.NOT_STARTED, Status.DISMISSED):
            row.status = Status.IN_PROGRESS
            changed = True
        return changed

    return _change_track(actor=actor, track_key=data.track_key, change=change)


def complete_onboarding_track(*, actor: ActorContext, data: TrackInput) -> OnboardingTrackState:
    """Mark the track finished. The first finish time is kept when it is finished again."""

    def change(row: UserOnboardingTrack) -> bool:
        if row.status == Status.COMPLETED:
            return False
        row.status = Status.COMPLETED
        row.completed_at = timezone.now()
        return True

    return _change_track(actor=actor, track_key=data.track_key, change=change)


def dismiss_onboarding_track(*, actor: ActorContext, data: TrackInput) -> OnboardingTrackState:
    """ "Skip for now". A finished track stays finished."""

    def change(row: UserOnboardingTrack) -> bool:
        if row.status in (Status.COMPLETED, Status.DISMISSED):
            return False
        row.status = Status.DISMISSED
        return True

    return _change_track(actor=actor, track_key=data.track_key, change=change)


def reset_onboarding_track(*, actor: ActorContext, data: TrackInput) -> OnboardingTrackState:
    """Start the track over: no finished steps, not started. A rules acknowledgement is a record and stays."""

    def change(row: UserOnboardingTrack) -> bool:
        if row.status == Status.NOT_STARTED and not row.completed_steps and row.completed_at is None:
            return False
        row.status = Status.NOT_STARTED
        row.completed_steps = []
        row.completed_at = None
        return True

    return _change_track(actor=actor, track_key=data.track_key, change=change)


def acknowledge_onboarding_rules(*, actor: ActorContext, data: TrackInput) -> OnboardingTrackState:
    """Record that the actor read the lab rules at the end of the track. The first time is kept."""

    def change(row: UserOnboardingTrack) -> bool:
        if row.rules_acknowledged_at is not None:
            return False
        row.rules_acknowledged_at = timezone.now()
        return True

    return _change_track(actor=actor, track_key=data.track_key, change=change)


__all__ = [
    "CompleteStepInput",
    "TrackInput",
    "acknowledge_onboarding_rules",
    "complete_onboarding_step",
    "complete_onboarding_track",
    "dismiss_onboarding_track",
    "reset_onboarding_track",
]
