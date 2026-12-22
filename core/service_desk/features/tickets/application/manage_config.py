"""Admin configuration command use cases for categories, priorities, statuses, and settings."""

from dataclasses import dataclass
from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils.text import slugify

from core.service_desk.contracts import SystemState, TicketType
from core.service_desk.exceptions import (
    ConfigurationInUseError,
    InvalidConfigurationError,
    InvalidFieldValueError,
    PermissionDeniedError,
    RecordNotFoundError,
    ServiceDeskError,
)
from core.service_desk.features.tickets.application.business_time import (
    parse_holidays,
    parse_timezone,
    parse_windows,
)
from core.service_desk.features.tickets.application.policies import can_manage_configuration, is_service_desk_agent
from core.service_desk.features.tickets.application.shared import UNSET
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.transition import TicketStatusTransition


@dataclass(frozen=True, slots=True)
class CreateCategoryInput:
    name: str
    description: str = ""
    sort_order: int = 0
    is_active: bool = True
    code: str = ""
    default_team_id: int | None = None
    default_assignee_id: int | None = None


@dataclass(frozen=True, slots=True)
class UpdateCategoryInput:
    category_id: int
    name: str | None = None
    description: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None
    code: str | None = None
    default_team_id: int | None = UNSET
    default_assignee_id: int | None = UNSET


def _resolve_team(team_id: int | None) -> ServiceDeskTeam | None:
    if team_id is None:
        return None
    team = ServiceDeskTeam.objects.filter(pk=team_id).first()
    if not team:
        raise RecordNotFoundError(f"Team {team_id} not found.")
    return team


def _resolve_delegate(user_id: int | None) -> Any | None:
    """A category delegate must be an active service desk agent when it is set."""
    if user_id is None:
        return None
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        raise RecordNotFoundError(f"User {user_id} not found.")
    if not is_service_desk_agent(user):
        raise InvalidFieldValueError("The category delegate must be a service desk agent.")
    return user


def create_category(command: CreateCategoryInput, *, actor: Any) -> TicketCategory:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage categories.")
    return TicketCategory.objects.create(
        name=command.name,
        description=command.description,
        sort_order=command.sort_order,
        is_active=command.is_active,
        code=command.code or slugify(command.name)[:50],
        default_team=_resolve_team(command.default_team_id),
        default_assignee=_resolve_delegate(command.default_assignee_id),
    )


def update_category(command: UpdateCategoryInput, *, actor: Any) -> TicketCategory:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage categories.")
    cat = TicketCategory.objects.filter(pk=command.category_id).first()
    if not cat:
        raise RecordNotFoundError(f"Category {command.category_id} not found.")

    if command.name is not None:
        cat.name = command.name
    if command.description is not None:
        cat.description = command.description
    if command.sort_order is not None:
        cat.sort_order = command.sort_order
    if command.is_active is not None:
        cat.is_active = command.is_active
    if command.code is not None:
        cat.code = command.code
    if command.default_team_id is not UNSET:
        cat.default_team = _resolve_team(command.default_team_id)
    if command.default_assignee_id is not UNSET:
        cat.default_assignee = _resolve_delegate(command.default_assignee_id)

    cat.save()
    return cat


def delete_category(category_id: int, *, actor: Any) -> None:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage categories.")
    cat = TicketCategory.objects.filter(pk=category_id).first()
    if not cat:
        raise RecordNotFoundError(f"Category {category_id} not found.")
    if Ticket.objects.filter(category=cat).exists():
        raise ConfigurationInUseError("Cannot delete category in use by existing tickets. Deactivate it instead.")
    cat.delete()


@dataclass(frozen=True, slots=True)
class CreatePriorityInput:
    name: str
    rank: int
    is_default: bool = False
    is_active: bool = True
    code: str = ""
    color_hex: str = ""
    response_target_minutes: int | None = None
    resolution_target_minutes: int | None = None


@dataclass(frozen=True, slots=True)
class UpdatePriorityInput:
    priority_id: int
    name: str | None = None
    rank: int | None = None
    is_default: bool | None = None
    is_active: bool | None = None
    code: str | None = None
    color_hex: str | None = None
    response_target_minutes: int | None = UNSET
    resolution_target_minutes: int | None = UNSET


def _validate_sla_targets(response: int | None, resolution: int | None) -> None:
    if response is not None and resolution is not None and response > resolution:
        raise InvalidConfigurationError(
            "response_target_minutes", "The response target cannot be longer than the resolution target."
        )


def create_priority(command: CreatePriorityInput, *, actor: Any) -> TicketPriority:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage priorities.")
    with transaction.atomic():
        if command.is_default:
            TicketPriority.objects.filter(is_default=True).update(is_default=False)
        _validate_sla_targets(command.response_target_minutes, command.resolution_target_minutes)
        return TicketPriority.objects.create(
            name=command.name,
            rank=command.rank,
            is_default=command.is_default,
            is_active=command.is_active,
            code=command.code or slugify(command.name)[:50],
            color_hex=command.color_hex,
            response_target_minutes=command.response_target_minutes,
            resolution_target_minutes=command.resolution_target_minutes,
        )


def update_priority(command: UpdatePriorityInput, *, actor: Any) -> TicketPriority:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage priorities.")
    pri = TicketPriority.objects.filter(pk=command.priority_id).first()
    if not pri:
        raise RecordNotFoundError(f"Priority {command.priority_id} not found.")

    with transaction.atomic():
        if command.name is not None:
            pri.name = command.name
        if command.rank is not None:
            pri.rank = command.rank
        if command.is_active is not None:
            pri.is_active = command.is_active
        if command.code is not None:
            pri.code = command.code
        if command.color_hex is not None:
            pri.color_hex = command.color_hex
        if command.response_target_minutes is not UNSET:
            pri.response_target_minutes = command.response_target_minutes
        if command.resolution_target_minutes is not UNSET:
            pri.resolution_target_minutes = command.resolution_target_minutes
        _validate_sla_targets(pri.response_target_minutes, pri.resolution_target_minutes)
        if command.is_default is not None:
            if command.is_default:
                TicketPriority.objects.exclude(pk=pri.pk).filter(is_default=True).update(is_default=False)
            pri.is_default = command.is_default
        pri.save()
    return pri


def delete_priority(priority_id: int, *, actor: Any) -> None:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage priorities.")
    pri = TicketPriority.objects.filter(pk=priority_id).first()
    if not pri:
        raise RecordNotFoundError(f"Priority {priority_id} not found.")
    if Ticket.objects.filter(priority=pri).exists():
        raise ConfigurationInUseError("Cannot delete priority in use by existing tickets. Deactivate it instead.")
    pri.delete()


@dataclass(frozen=True, slots=True)
class CreateStatusInput:
    name: str
    system_state: str
    is_initial: bool = False
    is_active: bool = True
    sort_order: int = 0
    color_hex: str = ""
    is_final: bool = False
    pauses_sla: bool = False


@dataclass(frozen=True, slots=True)
class UpdateStatusInput:
    status_id: int
    name: str | None = None
    system_state: str | None = None
    is_initial: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = None
    color_hex: str | None = None
    is_final: bool | None = None
    pauses_sla: bool | None = None


def validate_status_flags(system_state: str, *, is_final: bool, is_initial: bool, pauses_sla: bool) -> None:
    """Reject flag combinations that contradict the status's fixed system state."""
    if is_final and system_state != SystemState.DONE.value:
        raise InvalidConfigurationError("is_final", "A final (closed) status must belong to the 'done' system state.")
    if is_initial and system_state != SystemState.OPEN.value:
        raise InvalidConfigurationError("is_initial", "The initial status must belong to the 'open' system state.")
    if pauses_sla and system_state == SystemState.DONE.value:
        raise InvalidConfigurationError("pauses_sla", "A 'done' status cannot pause SLA clocks.")


def create_status(command: CreateStatusInput, *, actor: Any) -> TicketStatus:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage statuses.")
    validate_status_flags(
        command.system_state,
        is_final=command.is_final,
        is_initial=command.is_initial,
        pauses_sla=command.pauses_sla,
    )
    with transaction.atomic():
        if command.is_initial:
            TicketStatus.objects.filter(is_initial=True).update(is_initial=False)
        return TicketStatus.objects.create(
            name=command.name,
            system_state=command.system_state,
            is_initial=command.is_initial,
            is_active=command.is_active,
            sort_order=command.sort_order,
            color_hex=command.color_hex,
            is_final=command.is_final,
            pauses_sla=command.pauses_sla,
        )


def update_status(command: UpdateStatusInput, *, actor: Any) -> TicketStatus:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage statuses.")
    st = TicketStatus.objects.filter(pk=command.status_id).first()
    if not st:
        raise RecordNotFoundError(f"Status {command.status_id} not found.")

    with transaction.atomic():
        if command.name is not None:
            st.name = command.name
        if command.system_state is not None:
            st.system_state = command.system_state
        if command.sort_order is not None:
            st.sort_order = command.sort_order
        if command.is_active is not None:
            st.is_active = command.is_active
        if command.color_hex is not None:
            st.color_hex = command.color_hex
        if command.is_final is not None:
            st.is_final = command.is_final
        if command.pauses_sla is not None:
            st.pauses_sla = command.pauses_sla
        if command.is_initial is not None:
            if command.is_initial:
                TicketStatus.objects.exclude(pk=st.pk).filter(is_initial=True).update(is_initial=False)
            st.is_initial = command.is_initial
        validate_status_flags(
            st.system_state,
            is_final=st.is_final,
            is_initial=st.is_initial,
            pauses_sla=st.pauses_sla,
        )
        st.save()
    return st


@dataclass(frozen=True, slots=True)
class CreateTransitionInput:
    from_status_id: int
    to_status_id: int
    allowed_roles: list[str]
    requires_reason: bool = False
    requires_resolution: bool = False


@dataclass(frozen=True, slots=True)
class UpdateTransitionInput:
    transition_id: int
    allowed_roles: list[str] | None = None
    requires_reason: bool | None = None
    requires_resolution: bool | None = None


def create_transition(command: CreateTransitionInput, *, actor: Any) -> TicketStatusTransition:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage status transitions.")
    from_status = TicketStatus.objects.filter(pk=command.from_status_id).first()
    to_status = TicketStatus.objects.filter(pk=command.to_status_id).first()
    if not from_status or not to_status:
        raise ServiceDeskError("Invalid source or target status for transition.")

    return TicketStatusTransition.objects.create(
        from_status=from_status,
        to_status=to_status,
        allowed_roles=command.allowed_roles,
        requires_reason=command.requires_reason,
        requires_resolution=command.requires_resolution,
    )


def update_transition(command: UpdateTransitionInput, *, actor: Any) -> TicketStatusTransition:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage status transitions.")
    tr = TicketStatusTransition.objects.filter(pk=command.transition_id).first()
    if not tr:
        raise RecordNotFoundError(f"Transition {command.transition_id} not found.")

    if command.allowed_roles is not None:
        tr.allowed_roles = command.allowed_roles
    if command.requires_reason is not None:
        tr.requires_reason = command.requires_reason
    if command.requires_resolution is not None:
        tr.requires_resolution = command.requires_resolution
    tr.save()
    return tr


def delete_transition(transition_id: int, *, actor: Any) -> None:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can manage status transitions.")
    TicketStatusTransition.objects.filter(pk=transition_id).delete()


@dataclass(frozen=True, slots=True)
class UpdateSettingsInput:
    reopen_window_days: int | None = None
    auto_close_days: int | None = None
    max_attachment_size_bytes: int | None = None
    allowed_attachment_extensions: list[str] | None = None
    max_attachments_per_ticket: int | None = None
    comment_edit_window_minutes: int | None = None
    requesters_can_set_priority: bool | None = None
    sla_enabled: bool | None = None
    sla_at_risk_percent: int | None = None
    csat_enabled: bool | None = None
    csat_window_days: int | None = None
    default_ticket_type: str | None = None
    sla_escalation_percent: int | None = None
    business_hours_enabled: bool | None = None
    business_timezone: str | None = None
    business_hours: list[dict[str, Any]] | None = None
    holidays: list[dict[str, Any]] | None = None
    repair_verification_required: bool | None = None


def validate_sla_settings(settings: ServiceDeskSettings) -> None:
    """Rules shared by the API and Django admin; raises :class:`InvalidConfigurationError` naming the field."""
    if not 1 <= settings.sla_at_risk_percent <= 100:
        raise InvalidConfigurationError(
            "sla_at_risk_percent", "sla_at_risk_percent must be between 1 and 100.", detail_code="min_value"
        )
    if not settings.sla_at_risk_percent <= settings.sla_escalation_percent <= 100:
        raise InvalidConfigurationError(
            "sla_escalation_percent",
            "sla_escalation_percent must be between sla_at_risk_percent and 100.",
            detail_code="min_value",
        )
    for field, parse in (
        ("business_timezone", parse_timezone),
        ("business_hours", parse_windows),
        ("holidays", parse_holidays),
    ):
        try:
            parse(getattr(settings, field))
        except ValueError as error:
            raise InvalidConfigurationError(field, str(error)) from error


def update_settings(command: UpdateSettingsInput, *, actor: Any) -> ServiceDeskSettings:
    if not can_manage_configuration(actor):
        raise PermissionDeniedError("Only administrators can update service desk settings.")
    settings = ServiceDeskSettings.get_solo()

    if command.reopen_window_days is not None:
        settings.reopen_window_days = command.reopen_window_days
    if command.auto_close_days is not None:
        settings.auto_close_days = command.auto_close_days
    if command.max_attachment_size_bytes is not None:
        settings.max_attachment_size_bytes = command.max_attachment_size_bytes
    if command.allowed_attachment_extensions is not None:
        settings.allowed_attachment_extensions = command.allowed_attachment_extensions
    if command.max_attachments_per_ticket is not None:
        settings.max_attachments_per_ticket = command.max_attachments_per_ticket
    if command.comment_edit_window_minutes is not None:
        settings.comment_edit_window_minutes = command.comment_edit_window_minutes

    for field in (
        "requesters_can_set_priority",
        "sla_enabled",
        "sla_at_risk_percent",
        "csat_enabled",
        "csat_window_days",
        "default_ticket_type",
        "sla_escalation_percent",
        "business_hours_enabled",
        "business_timezone",
        "business_hours",
        "holidays",
        "repair_verification_required",
    ):
        value = getattr(command, field)
        if value is not None:
            setattr(settings, field, value)
    if command.sla_at_risk_percent is not None and command.sla_escalation_percent is None:
        # Raising the first threshold alone never leaves the escalation before it.
        settings.sla_escalation_percent = max(settings.sla_escalation_percent, settings.sla_at_risk_percent)
    validate_sla_settings(settings)
    if settings.default_ticket_type not in {t.value for t in TicketType}:
        raise InvalidConfigurationError(
            "default_ticket_type",
            f"Invalid default ticket type '{settings.default_ticket_type}'.",
            detail_code="invalid_choice",
        )

    settings.updated_by = actor
    settings.save()
    return settings
