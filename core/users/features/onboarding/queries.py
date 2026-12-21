"""Read-only selectors for the caller's Get Started guide."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from core.users.features.onboarding.contracts import ActorContext, OnboardingState, OnboardingTrackState
from core.users.features.onboarding.exceptions import OnboardingTrackNotFound
from core.users.models import UserOnboardingTrack
from core.users.permissions import LabsPermission

#: An account created within this window counts as new: the app opens the welcome on its own. Older accounts
#: see a quiet "new guide" hint instead, so experienced staff are not interrupted when the guide ships.
NEW_USER_WINDOW = timedelta(days=14)

#: The permission that opens each track. Tracks follow permissions, never role names.
TRACK_REQUIREMENTS: dict[str, str] = {
    UserOnboardingTrack.TrackKey.MEMBER_V1: LabsPermission.DASHBOARD_READ,
    UserOnboardingTrack.TrackKey.COORD_V1: LabsPermission.LAB_OPERATIONS_MANAGE,
    UserOnboardingTrack.TrackKey.FINANCE_V1: LabsPermission.FINANCE_MANAGE,
    UserOnboardingTrack.TrackKey.ADMIN_V1: LabsPermission.WORKBOOK_IMPORT,
}


def available_track_keys(*, actor: ActorContext) -> tuple[str, ...]:
    """Track keys the actor's permissions open, in guide order."""
    return tuple(str(key) for key, permission in TRACK_REQUIREMENTS.items() if str(permission) in actor.permissions)


def ensure_track_available(*, actor: ActorContext, track_key: str) -> None:
    """Raise ``OnboardingTrackNotFound`` for an unknown track or one the actor's permissions do not open."""
    if track_key not in available_track_keys(actor=actor):
        raise OnboardingTrackNotFound()


def track_state(row: UserOnboardingTrack | None, *, track_key: str) -> OnboardingTrackState:
    """Project a row (or its absence) to the DTO the API serializes."""
    if row is None:
        return OnboardingTrackState(
            track_key=track_key,
            status=UserOnboardingTrack.Status.NOT_STARTED,
            completed_steps=(),
            rules_acknowledged_at=None,
            completed_at=None,
            updated_at=None,
        )
    return OnboardingTrackState(
        track_key=row.track_key,
        status=row.status,
        completed_steps=tuple(row.completed_steps or ()),
        rules_acknowledged_at=row.rules_acknowledged_at,
        completed_at=row.completed_at,
        updated_at=row.updated_at,
    )


def is_new_account(date_joined: datetime | None, *, now: datetime) -> bool:
    return date_joined is not None and date_joined >= now - NEW_USER_WINDOW


def get_onboarding(*, actor: ActorContext) -> OnboardingState:
    """The actor's guide: every open track (two queries, however many tracks exist)."""
    keys = available_track_keys(actor=actor)
    rows = {
        row.track_key: row for row in UserOnboardingTrack.objects.filter(user_id=actor.user_id, track_key__in=keys)
    }
    date_joined = get_user_model().objects.filter(pk=actor.user_id).values_list("date_joined", flat=True).first()
    return OnboardingState(
        is_new_user=is_new_account(date_joined, now=timezone.now()),
        tracks=tuple(track_state(rows.get(key), track_key=key) for key in keys),
    )


__all__ = [
    "NEW_USER_WINDOW",
    "TRACK_REQUIREMENTS",
    "available_track_keys",
    "ensure_track_available",
    "get_onboarding",
    "is_new_account",
    "track_state",
]
