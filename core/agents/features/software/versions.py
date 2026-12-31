"""NuGet versions and version ranges, compared by NuGet's rules and never as text (``10.0`` is above ``9.0``)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

# The agent checks the same two formats (agent ``src/core/software/names.py``); change both together.
PACKAGE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,99}$", re.ASCII)
VERSION = re.compile(r"^\d{1,9}(\.\d{1,9}){0,3}(-[0-9A-Za-z][0-9A-Za-z.-]{0,40})?$", re.ASCII)
MAX_VERSION = 64
# Chocolatey reads these as "every package" and as the path of a file.
RESERVED_NAMES = frozenset({"all"})
RESERVED_ENDINGS = (".config", ".nupkg", ".nuspec")


def is_package_name(value: str) -> bool:
    return (
        PACKAGE_NAME.fullmatch(value) is not None
        and ".." not in value
        and not value.endswith(".")
        and value.lower() not in RESERVED_NAMES
        and not value.lower().endswith(RESERVED_ENDINGS)
    )


def is_version(value: str) -> bool:
    return len(value) <= MAX_VERSION and VERSION.fullmatch(value) is not None


@total_ordering
@dataclass(frozen=True, slots=True, eq=False)
class NuGetVersion:
    numbers: tuple[int, int, int, int]
    prerelease: tuple[str, ...]

    @classmethod
    def parse(cls, value: str) -> NuGetVersion:
        """Raises ``ValueError``. Accepts one number too, because ranges use it; build metadata is ignored."""
        core, _, prerelease = value.strip().partition("+")[0].partition("-")
        parts = core.split(".")
        if not 1 <= len(parts) <= 4 or not all(part.isascii() and part.isdigit() for part in parts):
            raise ValueError("not a NuGet version")
        first, second, third, fourth = (*map(int, parts), *([0] * (4 - len(parts))))
        return cls((first, second, third, fourth), tuple(prerelease.lower().split(".")) if prerelease else ())

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    def _key(self) -> tuple:
        # A release is above its prereleases; numeric identifiers are below text ones (SemVer 2).
        labels = tuple(
            (0, int(part), "") if part.isascii() and part.isdigit() else (1, 0, part) for part in self.prerelease
        )
        return (self.numbers, not self.prerelease, labels)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, NuGetVersion) and self._key() == other._key()

    def __lt__(self, other: NuGetVersion) -> bool:
        return self._key() < other._key()

    def __hash__(self) -> int:
        return hash(self._key())


@dataclass(frozen=True, slots=True)
class VersionRange:
    """``1.0`` (at least), ``[1.0]`` (exactly), ``[1.0,2.0)``, ``(,1.0]``, or empty (any)."""

    minimum: NuGetVersion | None = None
    maximum: NuGetVersion | None = None
    includes_minimum: bool = True
    includes_maximum: bool = False

    @classmethod
    def parse(cls, value: str) -> VersionRange:
        text = value.strip()
        if not text:
            return cls()
        if text[0] not in "[(":
            return cls(minimum=NuGetVersion.parse(text))
        if text[-1] not in "])" or len(text) < 3:
            raise ValueError("not a NuGet version range")
        low, comma, high = text[1:-1].partition(",")
        if not comma:
            exact = NuGetVersion.parse(low)
            if text[0] != "[" or text[-1] != "]":
                raise ValueError("not a NuGet version range")
            return cls(exact, exact, True, True)
        return cls(
            NuGetVersion.parse(low) if low.strip() else None,
            NuGetVersion.parse(high) if high.strip() else None,
            text[0] == "[",
            text[-1] == "]",
        )

    def contains(self, version: NuGetVersion) -> bool:
        if self.minimum is not None:
            if version < self.minimum or (version == self.minimum and not self.includes_minimum):
                return False
        if self.maximum is not None:
            if version > self.maximum or (version == self.maximum and not self.includes_maximum):
                return False
        return True


def is_older(installed: str, latest: str) -> bool:
    try:
        return NuGetVersion.parse(installed) < NuGetVersion.parse(latest)
    except ValueError:
        return False


def is_same_version(one: str, other: str) -> bool:
    """1.0 is 1.0.0."""
    try:
        return NuGetVersion.parse(one) == NuGetVersion.parse(other)
    except ValueError:
        return one == other


__all__ = [
    "MAX_VERSION",
    "NuGetVersion",
    "VersionRange",
    "is_older",
    "is_package_name",
    "is_same_version",
    "is_version",
]
