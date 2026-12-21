"""Stable onboarding DTOs. Types only; no ORM, settings or framework imports."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ActorContext:
    """The caller, built by the API adapter: their user id and the Labs permission codes they hold."""

    user_id: int
    permissions: frozenset[str]


@dataclass(frozen=True)
class OnboardingTrackState:
    """One guide track as the caller sees it. A track never started has no row and reads as not started."""

    track_key: str
    status: str
    completed_steps: tuple[str, ...]
    rules_acknowledged_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime | None


@dataclass(frozen=True)
class OnboardingState:
    """The caller's guide: whether their account is new, and every track their permissions open."""

    is_new_user: bool
    tracks: tuple[OnboardingTrackState, ...]
