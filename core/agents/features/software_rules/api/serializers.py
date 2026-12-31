"""Payload shapes of software rules."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.agents.models import SoftwareRuleScope
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.summary_serializers import (
    RelationSerializer,
    UserReferenceSerializer,
    choice_field,
    embedded_resource,
)

from ..contracts import MAX_RULE_COMPUTERS
from ..queries import RuleComputerState, RuleProblem, RuleWaitReason


class _TextOrNull(serializers.CharField):
    """Text that is stored as an empty string when there is none, and sent as ``null`` (NUL-1)."""

    def __init__(self, **kwargs) -> None:
        super().__init__(read_only=True, allow_null=True, **kwargs)

    def to_representation(self, value) -> str | None:
        return super().to_representation(value) or None


def _agent_ids(help_text: str) -> serializers.ListField:
    return serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        max_length=MAX_RULE_COMPUTERS,
        required=False,
        default=list,
        help_text=help_text,
    )


class SoftwareRuleCreateSerializer(serializers.Serializer):
    package_name = serializers.CharField(max_length=100)
    version = serializers.CharField(
        max_length=64,
        required=False,
        allow_null=True,
        default=None,
        help_text="The version to stay on, also when it is older than what a computer has. Without: always the newest.",
    )
    scope = serializers.ChoiceField(choices=SoftwareRuleScope.choices)
    agent_ids = _agent_ids("Only for `selected`: the computers. They get the package also when they do not have it.")
    test_agent_ids = _agent_ids(
        "Only without a version: these computers get a new version at once, the others once it has been there for a day and worked."
    )
    replaces_id = serializers.UUIDField(
        required=False,
        allow_null=True,
        default=None,
        help_text="Ends this rule in the same step. 409 when it is no longer in force.",
    )

    class Meta:
        ref_name = "SoftwareRuleCreate"


@embedded_resource
class SoftwareRuleCountsSerializer(serializers.Serializer):
    current = serializers.IntegerField(read_only=True)
    updating = serializers.IntegerField(read_only=True)
    waiting = serializers.IntegerField(read_only=True)
    failed = serializers.IntegerField(read_only=True)

    class Meta:
        ref_name = "SoftwareRuleCounts"


class SoftwareRuleSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    package_name = serializers.CharField(read_only=True)
    title = _TextOrNull(source="status.title")
    version = _TextOrNull(help_text="Null: always the newest.")
    target_version = _TextOrNull(source="status.target_version", help_text="What the computers should have now.")
    scope = choice_field(SoftwareRuleScope.choices)
    is_paused = serializers.BooleanField(read_only=True)
    problem = choice_field(RuleProblem.choices, source="status.problem", allow_null=True)
    computer_counts = SoftwareRuleCountsSerializer(read_only=True)
    created_by = UserReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_by = UserReferenceSerializer(read_only=True, help_text="Who made, paused, resumed or ended it last.")
    updated_at = serializers.DateTimeField(read_only=True)
    ended_at = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta:
        ref_name = "SoftwareRule"


def _agents_of(rule, named) -> list[int]:
    """Without the computers that have no active agent now; see ``without_agent``."""
    agent_ids = rule.status.agent_ids
    return sorted(agent_ids[item.equipment_id] for item in named if item.equipment_id in agent_ids)


@embedded_resource
class RuleComputerWithoutAgentSerializer(serializers.Serializer):
    equipment = RelationSerializer(read_only=True)
    is_test = serializers.BooleanField(read_only=True)

    class Meta:
        ref_name = "RuleComputerWithoutAgent"


class SoftwareRuleDetailSerializer(SoftwareRuleSerializer):
    agent_ids = serializers.SerializerMethodField(help_text="The chosen computers; empty for `installed`.")
    test_agent_ids = serializers.SerializerMethodField()
    without_agent = serializers.SerializerMethodField(
        help_text=(
            "Computers the rule names that have no active agent now. They keep the rule, also when `replaces_id` "
            "edits it, and follow it again once they have one."
        )
    )

    @extend_schema_field(RuleComputerWithoutAgentSerializer(many=True))
    def get_without_agent(self, rule) -> list[dict]:
        named = [item for item in rule.named if item.equipment_id not in rule.status.agent_ids]
        return RuleComputerWithoutAgentSerializer(named, many=True).data

    def get_agent_ids(self, rule) -> list[int]:
        return _agents_of(rule, rule.named) if rule.scope == SoftwareRuleScope.SELECTED else []

    def get_test_agent_ids(self, rule) -> list[int]:
        return _agents_of(rule, [item for item in rule.named if item.is_test])

    class Meta:
        ref_name = "SoftwareRuleDetail"


class SoftwareRuleComputerQuerySerializer(PageNumberQuerySerializer):
    state = serializers.ChoiceField(choices=RuleComputerState.choices, required=False)


class SoftwareRuleComputerSerializer(serializers.Serializer):
    agent_id = serializers.IntegerField(read_only=True)
    equipment = RelationSerializer(source="agent.equipment", read_only=True)
    is_test = serializers.BooleanField(read_only=True)
    installed_version = _TextOrNull(help_text="Null: not installed, as far as is known.")
    state = choice_field(RuleComputerState.choices)
    waits_for = choice_field(RuleWaitReason.choices, allow_null=True)
    detail = _TextOrNull(help_text="Why it failed.")

    class Meta:
        ref_name = "SoftwareRuleComputer"
