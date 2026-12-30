"""Software that lab computers can get from Artifactory, and what each agent says is installed.

Owned by ``core/agents/features/software``. The catalog tables are a copy of the repository, written only by the
scheduled sync. Installing and removing are agent commands (``agent_command.py``).
"""

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from model_utils.models import TimeStampedModel

from .agent_identity import AgentIdentity


class SoftwarePackage(TimeStampedModel):
    """One package of the repository. A package that disappears stays, marked not listed."""

    name = models.CharField(max_length=100, help_text="NuGet package ID, for example 7zip.")
    title = models.CharField(max_length=200, blank=True, default="")
    summary = models.CharField(max_length=500, blank=True, default="")
    latest_version = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Newest listed release; a prerelease only if there is no other.",
    )
    is_listed = models.BooleanField(default=True)

    class Meta:
        db_table = "agents_softwarepackage"
        ordering = ("name", "pk")
        constraints = [
            models.UniqueConstraint(Lower("name"), name="software_package_name_uniq"),
            models.CheckConstraint(condition=~Q(name=""), name="software_package_has_name"),
        ]

    def __str__(self) -> str:
        return self.name


class SoftwareRelease(TimeStampedModel):
    """One version of a package. ``sha512`` is signed into the install command and checked by the agent."""

    package = models.ForeignKey(SoftwarePackage, related_name="releases", on_delete=models.CASCADE)
    version = models.CharField(max_length=64)
    sha512 = models.CharField(
        max_length=128, blank=True, default="", help_text="Lowercase hex; empty: not installable."
    )
    size_bytes = models.BigIntegerField(null=True, blank=True)
    dependencies = models.JSONField(default=list, blank=True, help_text='[{"name": ..., "range": NuGet range}]')
    download_url = models.CharField(max_length=1000, blank=True, default="")
    published_at = models.DateTimeField(null=True, blank=True)
    is_prerelease = models.BooleanField(default=False)
    is_listed = models.BooleanField(default=True)

    class Meta:
        db_table = "agents_softwarerelease"
        ordering = ("package_id", "pk")
        constraints = [
            models.UniqueConstraint("package", Lower("version"), name="software_release_version_uniq"),
            models.CheckConstraint(
                condition=Q(sha512="") | Q(sha512__regex=r"^[0-9a-f]{128}$"), name="software_release_sha512_format"
            ),
            models.CheckConstraint(
                condition=Q(size_bytes__isnull=True) | Q(size_bytes__gte=0), name="software_release_size_positive"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.package_id} {self.version}"


class SoftwareCatalogState(models.Model):
    """The one row that says how fresh the catalog is. Its lock lets only one sync write at a time."""

    SINGLETON_ID = 1

    id = models.PositiveSmallIntegerField(primary_key=True, default=SINGLETON_ID, editable=False)
    synced_at = models.DateTimeField(null=True, blank=True, help_text="Last sync that read the whole repository.")
    attempted_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=32, blank=True, default="", help_text="Why the last attempt failed.")

    class Meta:
        db_table = "agents_softwarecatalogstate"
        constraints = [models.CheckConstraint(condition=Q(id=1), name="software_catalog_state_single_row")]

    def __str__(self) -> str:
        return f"synced {self.synced_at}"


class SoftwareNotReadyReason(models.TextChoices):
    CHOCOLATEY_MISSING = "chocolatey_missing", "Chocolatey is not installed on this computer"
    TLS_NOT_VERIFIED = "tls_not_verified", "The agent does not verify the server's certificate"
    UNSAFE_PERMISSIONS = "unsafe_permissions", "A folder the agent needs can be changed by users of this computer"


class AgentSoftware(models.Model):
    """The latest software report of one agent. Replaced as a whole by each report."""

    agent = models.OneToOneField(AgentIdentity, related_name="software", on_delete=models.PROTECT)
    # Read and replaced as one list, never queried by element.
    packages = models.JSONField(default=list, blank=True, help_text='[{"name": ..., "version": ...}]')
    chocolatey_version = models.CharField(max_length=64, blank=True, default="")
    not_ready_reason = models.CharField(max_length=32, choices=SoftwareNotReadyReason.choices, blank=True, default="")
    reported_at = models.DateTimeField()

    class Meta:
        db_table = "agents_agentsoftware"
        constraints = [
            models.CheckConstraint(
                condition=Q(not_ready_reason__in=["", *SoftwareNotReadyReason.values]),
                name="agent_software_not_ready_reason_valid",
            )
        ]

    def __str__(self) -> str:
        return f"software of agent {self.agent_id}"


__all__ = [
    "AgentSoftware",
    "SoftwareCatalogState",
    "SoftwareNotReadyReason",
    "SoftwarePackage",
    "SoftwareRelease",
]
