"""Builds NuGet v2 answers the way Artifactory writes them. Invented packages only."""

from __future__ import annotations

import base64
import hashlib
from xml.sax.saxutils import escape

from core.infrastructure.nuget import FeedEntry

FEED_URL = "https://artifactory.example.test/artifactory/api/nuget/tools"


def sha512_of(name: str, version: str) -> str:
    return hashlib.sha512(f"{name}.{version}".encode()).hexdigest()


def entry(name: str, version: str, *, dependencies=(), sha512: str | None = None, **values) -> FeedEntry:
    return FeedEntry(
        name=name,
        version=version,
        title=values.get("title", name.title()),
        summary=values.get("summary", ""),
        sha512=sha512_of(name, version) if sha512 is None else sha512,
        size_bytes=1000,
        dependencies=tuple(dependencies),
        published_at=values.get("published_at", "2026-11-02T08:00:00Z"),
        download_url=f"{FEED_URL}/Download/{name}/{version}",
    )


def atom(*entries: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom"'
        ' xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"'
        ' xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">'
        f"{''.join(entries)}</feed>"
    ).encode()


def atom_entry(name: str, version: str, *, dependencies: str = "", algorithm: str = "SHA512") -> str:
    digest = base64.b64encode(bytes.fromhex(sha512_of(name, version))).decode()
    return (
        f'<entry><title type="text">{escape(name)}</title><summary type="text">About {escape(name)}</summary>'
        f'<content type="application/zip" src="Download/{name}/{version}"/><m:properties>'
        f"<d:Version>{version}</d:Version><d:Title>{escape(name)} title</d:Title>"
        f"<d:Dependencies>{escape(dependencies)}</d:Dependencies><d:PackageHash>{digest}</d:PackageHash>"
        f"<d:PackageHashAlgorithm>{algorithm}</d:PackageHashAlgorithm>"
        '<d:PackageSize m:type="Edm.Int64">2048</d:PackageSize>'
        '<d:Published m:type="Edm.DateTime">2026-11-02T08:00:00</d:Published></m:properties></entry>'
    )
