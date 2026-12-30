"""Payload shapes of the software feature."""

from rest_framework import serializers

from core.agents.models import SoftwareNotReadyReason
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.search import SearchQueryMixin
from core.common.api.summary_serializers import choice_field

from ..contracts import MAX_REPORTED_PACKAGES
from ..versions import MAX_VERSION


class SoftwarePackageQuerySerializer(SearchQueryMixin, PageNumberQuerySerializer):
    search_target = "search"


class SoftwarePackageSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True, help_text="Package ID in the repository; use it to install.")
    title = serializers.CharField(read_only=True)
    summary = serializers.CharField(read_only=True)
    latest_version = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "SoftwarePackageSummary"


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
