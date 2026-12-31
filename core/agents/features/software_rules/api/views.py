"""Software rules, HTTP mapping only. Lab operators (``agent.manage``), users only, never an API key."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import OpenApiParameter

from core.common.api.api_views import AppListAPIView
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation
from core.common.api.pagination import PageNumberQuerySerializer
from core.users.public import LabsAccessPolicy, LabsPermission

from .. import application, queries
from ..contracts import CreateSoftwareRuleInput
from .serializers import (
    SoftwareRuleComputerQuerySerializer,
    SoftwareRuleComputerSerializer,
    SoftwareRuleCreateSerializer,
    SoftwareRuleDetailSerializer,
    SoftwareRuleSerializer,
)

SOFTWARE_RULE_ACCESS = LabsAccessPolicy.of(
    "SoftwareRuleAccess", read=LabsPermission.AGENT_MANAGE, write=LabsPermission.AGENT_MANAGE
)
LOCATION_HEADER = OpenApiParameter(
    "Location", str, OpenApiParameter.HEADER, response=[201], description="URL of the created rule (HTTP-4)."
)


def _without_query(name: str, *, is_action: bool = False) -> OperationContract:
    """An operation on one rule with no body and no query parameters: any query key is refused with 400 (QRY-1)."""
    problems = {"conflict": ResponseContract.conflict()} if is_action else {}
    return OperationContract(
        success=ResponseContract.success(name, SoftwareRuleDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        **problems,
    )


class _OperatorView(CommandAPIView):
    permission_classes = [SOFTWARE_RULE_ACCESS]
    schema_tags = ("Agents",)

    def _act(self, command: Callable[[], Any]):
        _, error = self.validate_query()
        return error or self._execute(command, project=lambda rule: queries.get_software_rule(rule.pk))


class SoftwareRuleListCreateAPIView(AppListAPIView, _OperatorView):
    """Rules that keep a package at a version on lab computers, by package."""

    get_contract = operation(
        "SoftwareRuleList", SoftwareRuleSerializer, query=PageNumberQuerySerializer, many=True, forbidden=True
    )
    post_contract = operation(
        "SoftwareRuleCreate",
        SoftwareRuleDetailSerializer,
        request=SoftwareRuleCreateSerializer,
        created=True,
        forbidden=True,
        idempotency="required",
        parameters=[LOCATION_HEADER],
    )

    def handle_get(self, request, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: queries.RulePages(queries.list_software_rules()))

    def handle_post(self, request, **kwargs):
        # The shape of the request is checked before the key: a request that cannot be read stores no outcome.
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        return self.idempotent(lambda: self._create(serializer.validated_data))

    def _create(self, data):
        command = CreateSoftwareRuleInput(
            package_name=data["package_name"],
            version=data["version"] or "",
            scope=data["scope"],
            agent_ids=tuple(data["agent_ids"]),
            test_agent_ids=tuple(data["test_agent_ids"]),
            replaces_id=data["replaces_id"],
        )
        return self._execute(
            lambda: application.create_software_rule(command, actor=self.acting_user),
            project=lambda rule: queries.get_software_rule(rule.pk),
        )


class SoftwareRuleDetailAPIView(_OperatorView):
    """One rule, also after it has ended."""

    get_contract = _without_query("SoftwareRuleDetail")

    def handle_get(self, request, rule_id: UUID, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: queries.get_software_rule(rule_id))


class SoftwareRuleComputerListAPIView(AppListAPIView, _OperatorView):
    """How each computer stands to a rule, by name."""

    get_contract = operation(
        "SoftwareRuleComputerList",
        SoftwareRuleComputerSerializer,
        query=SoftwareRuleComputerQuerySerializer,
        many=True,
        forbidden=True,
    )

    def handle_get(self, request, rule_id: UUID, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        return self._execute(lambda: queries.list_rule_computers(rule_id, state=query.get("state", "")))


class SoftwareRulePauseAPIView(_OperatorView):
    """Stop updating. Jobs of the rule that no computer has begun are cancelled. Safe to repeat."""

    post_contract = _without_query("SoftwareRulePause", is_action=True)

    def handle_post(self, request, rule_id: UUID, **kwargs):
        return self._act(lambda: application.set_rule_paused(rule_id, is_paused=True, actor=self.acting_user))


class SoftwareRuleResumeAPIView(_OperatorView):
    """Go on updating, also where it did not work before the pause. Safe to repeat."""

    post_contract = _without_query("SoftwareRuleResume", is_action=True)

    def handle_post(self, request, rule_id: UUID, **kwargs):
        return self._act(lambda: application.set_rule_paused(rule_id, is_paused=False, actor=self.acting_user))


class SoftwareRuleEndAPIView(_OperatorView):
    """End the rule for good. The computers keep the versions they have. Safe to repeat."""

    post_contract = _without_query("SoftwareRuleEnd", is_action=True)

    def handle_post(self, request, rule_id: UUID, **kwargs):
        return self._act(lambda: application.end_software_rule(rule_id, actor=self.acting_user))
