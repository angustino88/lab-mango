"""Payload shapes of the software feature."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.agents.models import SoftwareNotReadyReason
from core.agents.queries import AgentHealth, agent_health
from core.common.api.filtering import CSVField, PositiveIDField
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.search import SearchQueryMixin
from core.common.api.summary_serializers import (
    ChoiceSerializer,
    RelationSerializer,
    choice_field,
    embedded_resource,
    to_choice,
)

from ..contracts import MAX_COMPARED_COMPUTERS, MAX_REPORTED_PACKAGES
from ..queries import PackagePresence
from ..versions import MAX_VERSION


class SoftwarePackageQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    search_target = "search"

    agent_ids = CSVField(
        PositiveIDField(),
        max_items=MAX_COMPARED_COMPUTERS,
        required=False,
        help_text="Comma-separated agents whose computers the packages are compared with (`computers`).",
    )
    presence = serializers.ChoiceField(
        choices=PackagePresence.choices,
        required=False,
        help_text=(
            "Needs agent_ids. installed: on at least one of these computers; not_installed: missing on at least one; "
            "update_available: older than the repository's on at least one."
        ),
    )


class SoftwarePackageSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True, help_text="Package ID in the repository; use it to install.")
    title = serializers.CharField(read_only=True)
    summary = serializers.CharField(read_only=True)
    latest_version = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "SoftwarePackageSummary"


@embedded_resource
class PackageOnComputerSerializer(serializers.Serializer):
    agent_id = serializers.IntegerField(read_only=True)
    version = serializers.CharField(read_only=True)
    has_update = serializers.BooleanField(read_only=True)

    class Meta:
        ref_name = "PackageOnComputer"


class ComparedPackageSerializer(SoftwarePackageSummarySerializer):
    computers = PackageOnComputerSerializer(
        many=True, read_only=True, help_text="Which of the computers in agent_ids have this package."
    )

    class Meta:
        ref_name = "ComparedPackage"


class SoftwareComputerQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    search_target = "search"

    agent_ids = CSVField(PositiveIDField(), max_items=MAX_COMPARED_COMPUTERS, required=False)


class SoftwareComputerSerializer(serializers.Serializer):
    """A computer whose agent can be asked to install software, and whether it is ready."""

    agent_id = serializers.IntegerField(source="pk", read_only=True)
    equipment = RelationSerializer(read_only=True)
    sku = serializers.CharField(source="equipment.sku", read_only=True)
    health = serializers.SerializerMethodField()
    reported_at = serializers.DateTimeField(
        source="software.reported_at",
        default=None,
        read_only=True,
        allow_null=True,
        help_text="Null until the agent has reported its software once; it cannot install before that.",
    )
    not_ready_reason = serializers.SerializerMethodField()

    @extend_schema_field(ChoiceSerializer)
    def get_health(self, agent):
        return to_choice(agent_health(agent), AgentHealth.choices)

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_not_ready_reason(self, agent):
        report = getattr(agent, "software", None)
        return to_choice(report.not_ready_reason, SoftwareNotReadyReason.choices) if report else None

    class Meta:
        ref_name = "SoftwareComputer"


class SoftwareVersionSerializer(serializers.Serializer):
    version = serializers.CharField(read_only=True)
    published_at = serializers.DateTimeField(read_only=True, allow_null=True)
    is_prerelease = serializers.BooleanField(read_only=True)
    is_installable = serializers.SerializerMethodField(
        help_text="False when the repository gives no SHA-512, which the agent needs to check the file."
    )

    def get_is_installable(self, release) -> bool:
        return bool(release.sha512 and release.download_url)

    class Meta:
        ref_name = "SoftwareVersion"


class SoftwarePackageSerializer(SoftwarePackageSummarySerializer):
    versions = SoftwareVersionSerializer(many=True, read_only=True, help_text="Listed versions, newest first.")

    class Meta:
        ref_name = "SoftwarePackage"


class SoftwareCatalogStatusSerializer(serializers.Serializer):
    is_configured = serializers.BooleanField(read_only=True)
    synced_at = serializers.DateTimeField(read_only=True, allow_null=True)
    error_code = serializers.CharField(
        read_only=True, help_text="Why the last read of the repository failed; empty when it worked."
    )

    class Meta:
        ref_name = "SoftwareCatalogStatus"


class InstalledPackageSerializer(serializers.Serializer):
    package_id = serializers.IntegerField(
        read_only=True,
        allow_null=True,
        help_text="Software package whose versions can be installed; null when none can.",
    )
    name = serializers.CharField(read_only=True)
    title = serializers.CharField(read_only=True)
    version = serializers.CharField(read_only=True)
    latest_version = serializers.CharField(
        read_only=True, allow_null=True, help_text="Newest version in the repository; null when it is not there."
    )
    has_update = serializers.BooleanField(read_only=True)
    is_protected = serializers.BooleanField(
        read_only=True, help_text="Lab Mango never changes this package (the agent itself and Chocolatey)."
    )

    class Meta:
        ref_name = "InstalledPackage"


class AgentSoftwareSerializer(serializers.Serializer):
    reported_at = serializers.DateTimeField(
        read_only=True, allow_null=True, help_text="Null until the agent has reported its software once."
    )
    chocolatey_version = serializers.CharField(read_only=True)
    not_ready_reason = choice_field(SoftwareNotReadyReason.choices, allow_null=True)
    packages = InstalledPackageSerializer(many=True, read_only=True)
    catalog = SoftwareCatalogStatusSerializer(read_only=True)

    class Meta:
        ref_name = "AgentSoftware"


class ReportedPackageSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    version = serializers.CharField(max_length=MAX_VERSION)

    class Meta:
        ref_name = "ReportedPackage"


class AgentSoftwareReportSerializer(serializers.Serializer):
    packages = serializers.ListField(
        child=ReportedPackageSerializer(), max_length=MAX_REPORTED_PACKAGES, allow_empty=True
    )
    chocolatey_version = serializers.CharField(max_length=MAX_VERSION, allow_blank=True, default="")
    not_ready_reason = serializers.ChoiceField(
        choices=SoftwareNotReadyReason.choices,
        allow_blank=True,
        default="",
        help_text="Why this computer cannot install software; empty when it can.",
    )

    class Meta:
        ref_name = "AgentSoftwareReport"


class AgentSoftwareReportResultSerializer(serializers.Serializer):
    reported_at = serializers.DateTimeField(read_only=True)

    class Meta:
        ref_name = "AgentSoftwareReportResult"
