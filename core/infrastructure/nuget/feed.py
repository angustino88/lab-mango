"""Read-only client for a NuGet v2 (OData Atom) feed. It only ever sends ``GET``.

The credential goes to the configured host over verified HTTPS and nowhere else: redirects are refused, process proxy
settings and ``.netrc`` are ignored, and no error text carries the address or the credential.
"""

from __future__ import annotations

import base64
import binascii
import re
import ssl
import time
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree  # nosec B405 - _NoDoctype refuses the declarations that make XML dangerous

import requests
from requests.adapters import HTTPAdapter

PAGE_SIZE = 100
MAX_ENTRIES = 100_000
MAX_PAGE_BYTES = 32 * 1024 * 1024
MAX_SECONDS = 240.0
_TIMEOUT = (5.0, 30.0)
_ATOM = "{http://www.w3.org/2005/Atom}"
_METADATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}"
_DATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"
_HEX_SHA512 = re.compile(r"^[0-9a-fA-F]{128}$")


class FeedErrorCode(StrEnum):
    NOT_HTTPS = "not_https"
    ACCESS_DENIED = "access_denied"
    NOT_FOUND = "not_found"
    UNREACHABLE = "unreachable"
    BAD_RESPONSE = "bad_response"
    TOO_LARGE = "too_large"


class FeedError(Exception):
    """The feed could not be read. ``code`` is safe to store and show."""

    def __init__(self, code: FeedErrorCode):
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True, slots=True)
class FeedEntry:
    """One version of one package, as the feed describes it. Text is not checked beyond being text."""

    name: str
    version: str
    title: str
    summary: str
    sha512: str  # lowercase hex; "" when the feed gives no SHA-512
    size_bytes: int | None
    dependencies: tuple[tuple[str, str], ...]  # (name, NuGet version range)
    published_at: str
    download_url: str


def authorization_header(*, token: str, username: str = "") -> str:
    """``Basic`` when a user name is configured, otherwise ``Bearer``."""
    if username:
        return "Basic " + base64.b64encode(f"{username}:{token}".encode()).decode("ascii")
    return f"Bearer {token}"


class _SystemTrustAdapter(HTTPAdapter):
    """Also trusts the certificates installed on the server (``ssl_certificates/`` in the image). ``requests`` alone
    knows only its own list of public authorities, so a company's own authority would be refused."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> Any:
        context = ssl.create_default_context()
        # Python's extra strictness refuses many company authorities; the chain and the host name are still checked.
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        return super().init_poolmanager(*args, ssl_context=context, **kwargs)


class NuGetFeed:
    def __init__(self, url: str, *, authorization: str):
        self._url = url.rstrip("/")
        self._authorization = authorization
        parts = urlsplit(self._url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise FeedError(FeedErrorCode.NOT_HTTPS)

    def list_entries(self) -> Iterator[FeedEntry]:
        """Every version of every package. Raises :class:`FeedError` instead of ending early, so a caller never
        takes half a list for the whole one."""
        seen: set[tuple[str, str]] = set()
        skip = 0
        started = time.monotonic()
        with requests.Session() as session:
            session.trust_env = False
            session.mount("https://", _SystemTrustAdapter())
            while True:
                if time.monotonic() - started > MAX_SECONDS:
                    raise FeedError(FeedErrorCode.UNREACHABLE)
                page = self._page(session, skip)
                fresh = [entry for entry in page if (entry.name.lower(), entry.version.lower()) not in seen]
                if not fresh:
                    return  # past the end, or a server that ignores $skip and repeats itself
                seen.update((entry.name.lower(), entry.version.lower()) for entry in fresh)
                if len(seen) > MAX_ENTRIES:
                    raise FeedError(FeedErrorCode.TOO_LARGE)
                yield from fresh
                skip += len(page)

    def _page(self, session: requests.Session, skip: int) -> list[FeedEntry]:
        # The request Chocolatey itself sends for ``choco search --all-versions``.
        params = {
            "$orderby": "Id",
            "searchTerm": "''",
            "targetFramework": "''",
            "includePrerelease": "true",
            "$skip": str(skip),
            "$top": str(PAGE_SIZE),
        }
        try:
            with session.get(
                f"{self._url}/Search()",
                params=params,
                headers={"Authorization": self._authorization, "Accept": "application/atom+xml, application/xml"},
                timeout=_TIMEOUT,
                allow_redirects=False,
                stream=True,
            ) as response:
                _check_status(response.status_code)
                body = _read(response)
        except requests.RequestException as error:
            raise FeedError(FeedErrorCode.UNREACHABLE) from error
        return parse_entries(body, base_url=f"{self._url}/")


def _check_status(status: int) -> None:
    if status == 200:
        return
    if status in (401, 403):
        raise FeedError(FeedErrorCode.ACCESS_DENIED)
    if status == 404:
        raise FeedError(FeedErrorCode.NOT_FOUND)
    if status == 429 or status >= 500:
        raise FeedError(FeedErrorCode.UNREACHABLE)
    raise FeedError(FeedErrorCode.BAD_RESPONSE)  # also a redirect, for example to a sign-in page


def _read(response: requests.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_content(64 * 1024):
        size += len(chunk)
        if size > MAX_PAGE_BYTES:
            raise FeedError(FeedErrorCode.TOO_LARGE)
        chunks.append(chunk)
    return b"".join(chunks)


class _NoDoctype(ElementTree.TreeBuilder):
    """Refuses a document type declaration, and with it every entity definition."""

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise FeedError(FeedErrorCode.BAD_RESPONSE)


def parse_entries(body: bytes, *, base_url: str) -> list[FeedEntry]:
    parser = ElementTree.XMLParser(target=_NoDoctype())  # nosec B314 - see _NoDoctype
    try:
        parser.feed(body)
        root = parser.close()
    except ElementTree.ParseError as error:
        raise FeedError(FeedErrorCode.BAD_RESPONSE) from error
    if root.tag != f"{_ATOM}feed":
        raise FeedError(FeedErrorCode.BAD_RESPONSE)
    entries = (_entry(node, base_url) for node in root.iter(f"{_ATOM}entry"))
    return [entry for entry in entries if entry is not None]


def _entry(node: Any, base_url: str) -> FeedEntry | None:
    properties = node.find(f"{_METADATA}properties")
    if properties is None:
        properties = node.find(f"{_ATOM}content/{_METADATA}properties")
    if properties is None:
        return None

    def value(name: str) -> str:
        return (properties.findtext(f"{_DATA}{name}") or "").strip()

    name = value("Id") or (node.findtext(f"{_ATOM}title") or "").strip()
    version = value("Version")
    if not name or not version:
        return None
    content = node.find(f"{_ATOM}content")
    size = value("PackageSize")
    return FeedEntry(
        name=name,
        version=version,
        title=value("Title"),
        summary=value("Summary") or (node.findtext(f"{_ATOM}summary") or "").strip(),
        sha512=_sha512_hex(value("PackageHash"), value("PackageHashAlgorithm")),
        size_bytes=int(size) if size.isascii() and size.isdigit() and len(size) < 16 else None,
        dependencies=_dependencies(value("Dependencies")),
        published_at=value("Published"),
        download_url=urljoin(base_url, content.get("src", "")) if content is not None and content.get("src") else "",
    )


def _sha512_hex(value: str, algorithm: str) -> str:
    if algorithm.upper().replace("-", "") != "SHA512":
        return ""
    if _HEX_SHA512.match(value):
        return value.lower()
    try:
        raw = base64.b64decode(value, validate=True)
    except binascii.Error, ValueError:
        return ""
    return raw.hex() if len(raw) == 64 else ""


def _dependencies(value: str) -> tuple[tuple[str, str], ...]:
    """``id:range:framework|id:range``. An entry without an ID only names a framework."""
    found: dict[str, tuple[str, str]] = {}
    for part in value.split("|"):
        name, _, rest = part.partition(":")
        if name.strip():
            found.setdefault(name.strip().lower(), (name.strip(), rest.partition(":")[0].strip()))
    return tuple(found.values())


__all__ = ["FeedEntry", "FeedError", "FeedErrorCode", "NuGetFeed", "authorization_header", "parse_entries"]
