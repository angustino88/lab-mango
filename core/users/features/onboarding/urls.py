"""Onboarding URL facade: re-exports the API routes."""

from core.users.features.onboarding.api.urls import urlpatterns

__all__ = ["urlpatterns"]
