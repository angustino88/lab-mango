"""Computing columns of an equipment unit (``ComputingProfile``), and the .rdp file built from them.

A unit has a profile exactly when its category is ``monitored``. The equipment create and
update commands call these helpers inside their transaction, after locking the ``Equipment``
row, so the profile needs no lock of its own.
"""

from dataclasses import dataclass
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction

from core.common.models import validate_for_write
from core.labs.models import ComputingProfile, Equipment, TechnicalUser

# The hostname names the RDP host and is entered at registration. ip_address, os_name,
# disk_usage and system_info are agent-reported and never written through the operator CRUD API.
PROFILE_CREATE_FIELDS = frozenset({"hostname", "technical_user"})
PROFILE_UPDATE_FIELDS = frozenset({"technical_user"})
AGENT_COMPUTING_PROFILE_FIELDS = frozenset({"ip_address", "os_name", "disk_usage", "system_info"})


@dataclass(frozen=True, slots=True)
class SyncComputingProfileInput:
    """Agent-reported computing profile snapshot. ``fields`` holds only the values the caller supplied."""

    computing_id: int
    fields: tuple[tuple[str, Any], ...]


def _clean_values(values: dict[str, Any], allowed: frozenset[str]) -> dict[str, Any]:
    unexpected = values.keys() - allowed
    if unexpected:
        raise ValidationError({f"computing.{name}": "Unknown or read-only field." for name in sorted(unexpected)})
    cleaned = dict(values)
    technical_user = cleaned.get("technical_user")
    if technical_user is not None and not isinstance(technical_user, TechnicalUser):
        found = TechnicalUser.objects.filter(pk=technical_user).first()
        if found is None:
            raise ValidationError({"computing.technical_user": "Select a valid reference."})
        cleaned["technical_user"] = found
    return cleaned


def create_profile(equipment: Equipment, values: dict[str, Any]) -> ComputingProfile:
    """Create the profile of a unit created in this transaction, in one INSERT.

    The unit is new, so it has no profile yet: the primary-key uniqueness check is skipped and the row is
    inserted directly (``save()`` would first try an UPDATE because the primary key is the unit's id).
    """
    profile = ComputingProfile(equipment=equipment, **_clean_values(values, PROFILE_CREATE_FIELDS))
    validate_for_write(profile, skip_unique=("equipment",))
    profile.save(force_insert=True)
    return profile


def update_profile(equipment: Equipment, values: dict[str, Any]) -> ComputingProfile:
    """Apply profile changes of a monitored unit; create the profile if the unit just became monitored."""
    profile = ComputingProfile.objects.filter(equipment=equipment).first()
    if profile is None:
        profile = ComputingProfile(equipment=equipment)
    for name, value in _clean_values(values, PROFILE_UPDATE_FIELDS).items():
        setattr(profile, name, value)
    profile.full_clean(exclude=("equipment",))
    profile.save()
    return profile


def sync_computing_profile(command: SyncComputingProfileInput, *, actor: Any = None) -> ComputingProfile:
    """Apply agent-reported computing profile fields (``ip_address``, ``os_name``, ``disk_usage``, ``system_info``).

    Never modifies ``hostname`` or ``technical_user`` (owner decision 2026-11-09:
    operational RDP target stays manually managed).

    Race guard: locks ``Equipment`` then ``ComputingProfile`` inside one transaction (same lock order
    as operator updates). Idempotency: repeating the same values is a no-op and returns the stored row.
    """
    values = dict(command.fields)
    unexpected = values.keys() - AGENT_COMPUTING_PROFILE_FIELDS
    if unexpected:
        raise ValidationError({name: "Unknown or read-only field." for name in sorted(unexpected)})
    return _sync_computing_profile_atomic(command.computing_id, values)


@transaction.atomic
def _sync_computing_profile_atomic(computing_id: int, values: dict[str, Any]) -> ComputingProfile:
    equipment = Equipment.objects.select_for_update(of=("self",)).get(
        pk=computing_id, deleted_at__isnull=True, computing_profile__isnull=False
    )
    profile = ComputingProfile.objects.select_for_update().get(equipment=equipment)
    changed: list[str] = []
    for name, value in values.items():
        if getattr(profile, name) != value:
            setattr(profile, name, value)
            changed.append(name)
    if not changed:
        return profile
    profile.full_clean(exclude=("equipment",))
    profile.save(update_fields=(*changed, "modified"))
    return profile


def rdp_file_content(profile: ComputingProfile) -> bytes | None:
    """The .rdp file for the profile's host (hostname, else the SKU) and technical user; ``None`` without a host."""
    host = profile.rdp_host
    if not host:
        return None
    from core.infrastructure.remote_access.rdp_file import create_rdp_file

    return create_rdp_file(host, profile.technical_user).getvalue()


__all__ = (
    "AGENT_COMPUTING_PROFILE_FIELDS",
    "PROFILE_CREATE_FIELDS",
    "PROFILE_UPDATE_FIELDS",
    "SyncComputingProfileInput",
    "create_profile",
    "rdp_file_content",
    "sync_computing_profile",
    "update_profile",
)
