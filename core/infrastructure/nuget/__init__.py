"""Read-only client for a NuGet v2 feed (Artifactory, the format Chocolatey uses)."""

from .feed import FeedEntry, FeedError, FeedErrorCode, NuGetFeed, authorization_header, is_inside

__all__ = ["FeedEntry", "FeedError", "FeedErrorCode", "NuGetFeed", "authorization_header", "is_inside"]
