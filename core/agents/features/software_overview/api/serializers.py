"""Payload shape of the software overview."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.agents.features.software_rules.public import RuleProblem
from core.agents.models import SoftwareJobAction, SoftwareNotReadyReason
from core.common.api.summary_serializers import (
    ChoiceSerializer,
    RelationSerializer,
    choice_field,
    embedded_resource,
    to_choice,
)


class OverviewPackagesSerializer(serializers.Serializer):
    total = serializers.IntegerField(source="package_count", read_only=True, help_text="In the repository.")
    installed = serializers.IntegerField(
        source="installed_package_count", read_only=True, help_text="Those on at least one computer."
    )
    outdated = serializers.IntegerField(
        source="outdated_package_count", read_only=True, help_text="Those older than they should be somewhere."
    )

    class Meta:
        ref_name = "OverviewPackages"


class OverviewInstallationsSerializer(serializers.Serializer):
    """One installation is one package on one computer."""

    total = serializers.IntegerField(source="installation_count", read_only=True)
    outdated = serializers.IntegerField(source="outdated_installation_count", read_only=True)

    class Meta:
        ref_name = "OverviewInstallations"


class OverviewComputersSerializer(serializers.Serializer):
    ready = serializers.IntegerField(read_only=True)
    offline = serializers.IntegerField(read_only=True)
    not_ready = serializers.IntegerField(read_only=True)

    class Meta:
        ref_name = "OverviewComputers"


@embedded_resource
class SoftwareFailureSerializer(serializers.Serializer):
    action = choice_field(SoftwareJobAction.choices)
    package_name = serializers.CharField(read_only=True)
    title = serializers.CharField(read_only=True)
    version = serializers.CharField(read_only=True)
    computer_count = serializers.SerializerMethodField()
    detail = serializers.CharField(read_only=True, help_text="Why, of the newest one.")
    batch_id = serializers.UUIDField(read_only=True, help_text="The newest request in which it failed.")

    def get_computer_count(self, failure) -> int:
        return len(failure.agent_ids)

    class Meta:
        ref_name = "SoftwareFailure"


@embedded_resource
class NotReadyComputerSerializer(serializers.Serializer):
    agent_id = serializers.IntegerField(source="pk", read_only=True)
    equipment = RelationSerializer(read_only=True)
    reason = serializers.SerializerMethodField(help_text="Null: its agent has not reported its software yet.")

    @extend_schema_field(ChoiceSerializer(allow_null=True))
    def get_reason(self, agent):
        report = getattr(agent, "software", None)
        return to_choice(report.not_ready_reason, SoftwareNotReadyReason.choices) if report else None

    class Meta:
        ref_name = "NotReadyComputer"


@embedded_resource
class ProblemRuleSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    package_name = serializers.CharField(read_only=True)
    title = serializers.CharField(source="status.title", read_only=True)
    problem = choice_field(RuleProblem.choices, source="status.problem")

    class Meta:
        ref_name = "ProblemRule"


@embedded_resource
class OutdatedPackageSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    title = serializers.CharField(read_only=True)
    latest_version = serializers.CharField(read_only=True)
    outdated_count = serializers.IntegerField(read_only=True, help_text="Computers with an older version.")

    class Meta:
        ref_name = "OutdatedPackage"


class SoftwareOverviewSerializer(serializers.Serializer):
    packages = OverviewPackagesSerializer(source="lab", read_only=True)
    installations = OverviewInstallationsSerializer(source="lab", read_only=True)
    computers = OverviewComputersSerializer(read_only=True)
    outdated_computer_count = serializers.IntegerField(source="lab.outdated_computer_count", read_only=True)
    failed_computer_count = serializers.IntegerField(
        read_only=True, help_text="Computers where something failed in the last 7 days and was not asked for again."
    )
    attention_count = serializers.IntegerField(
        read_only=True, help_text="All failures, computers that are not ready and rules with a problem."
    )
    failures = SoftwareFailureSerializer(many=True, read_only=True, help_text="At most 5, the newest first.")
    not_ready_computers = NotReadyComputerSerializer(
        source="not_ready", many=True, read_only=True, help_text="At most 5."
    )
    problem_rules = ProblemRuleSerializer(source="rules", many=True, read_only=True, help_text="At most 5.")
    outdated_packages = serializers.SerializerMethodField(help_text="At most 5, the most computers first.")

    @extend_schema_field(OutdatedPackageSerializer(many=True))
    def get_outdated_packages(self, overview) -> list[dict]:
        rows = [
            {
                "id": package.pk,
                "name": package.name,
                "title": package.title,
                "latest_version": package.latest_version,
                "outdated_count": count,
            }
            for package, count in overview.lab.most_outdated
        ]
        return OutdatedPackageSerializer(rows, many=True).data

    class Meta:
        ref_name = "SoftwareOverview"
