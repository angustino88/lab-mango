"""The Artifactory repository from settings, as the feed client needs it."""

from django.conf import settings

from core.infrastructure.nuget import NuGetFeed, authorization_header


def is_configured() -> bool:
    return bool(settings.SOFTWARE_ARTIFACTORY_URL and settings.SOFTWARE_ARTIFACTORY_TOKEN)


def feed_url() -> str:
    return settings.SOFTWARE_ARTIFACTORY_URL.rstrip("/")


def server_feed() -> NuGetFeed:
    return NuGetFeed(
        feed_url(),
        authorization=authorization_header(
            token=settings.SOFTWARE_ARTIFACTORY_TOKEN, username=settings.SOFTWARE_ARTIFACTORY_USER
        ),
    )


def computer_authorization() -> str:
    """The credential the lab computers use; the server's own when no separate one is set."""
    token = settings.SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN
    if token:
        return authorization_header(token=token, username=settings.SOFTWARE_ARTIFACTORY_COMPUTER_USER)
    return authorization_header(token=settings.SOFTWARE_ARTIFACTORY_TOKEN, username=settings.SOFTWARE_ARTIFACTORY_USER)
