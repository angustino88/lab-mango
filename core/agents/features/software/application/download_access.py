"""Hand one computer the addresses and the credential for the files of one signed installation."""

from __future__ import annotations

from collections.abc import Sequence
from functools import reduce
from operator import or_

from django.db.models import Q

from core.agents.models import SoftwareRelease
from core.infrastructure.nuget import is_inside

from ..contracts import DownloadAccess
from ..exceptions import SoftwareUnavailable
from . import adapters


def download_access(files: Sequence[dict[str, str]]) -> DownloadAccess:
    """The caller has checked that the computer may have these files (``commands.authorize_package_download``)."""
    if not adapters.is_configured() or not files:
        raise SoftwareUnavailable()
    wanted = reduce(or_, (Q(package__name__iexact=item["name"], version__iexact=item["version"]) for item in files))
    feed_url = adapters.feed_url()
    # The address is not signed, so a row changed in the database must not lead a computer to another server.
    urls = {
        (release.package.name.lower(), release.version.lower()): release.download_url
        for release in SoftwareRelease.objects.select_related("package").filter(
            wanted, is_listed=True, package__is_listed=True
        )
        if is_inside(feed_url, release.download_url)
    }
    return DownloadAccess(
        feed_url=feed_url,
        authorization=adapters.computer_authorization(),
        files=tuple(
            {
                "name": item["name"],
                "version": item["version"],
                "url": urls.get((item["name"].lower(), item["version"].lower()), ""),
            }
            for item in files
        ),
    )


__all__ = ["download_access"]
