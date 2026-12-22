"""Request templates: validate their configuration, and turn a requester's answers into a ticket snapshot."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.common.domain.errors import DetailMessage
from core.service_desk.contracts import ActivityEventType, RequestFieldType
from core.service_desk.exceptions import (
    InvalidFormAnswersError,
    PermissionDeniedError,
    RecordNotFoundError,
)
from core.service_desk.features.tickets.application.policies import can_triage_ticket
from core.service_desk.features.tickets.application.shared import (
    actor_display_name,
    actor_or_none,
    get_ticket_for_actor,
)
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.checklist import TicketChecklistItem
from core.service_desk.models.request_template import RequestTemplate
from core.service_desk.models.ticket import Ticket

MAX_FIELDS = 20
MAX_CHECKLIST_ITEMS = 30
MAX_OPTIONS = 50
TEXT_MAX_LENGTH = 255
TEXTAREA_MAX_LENGTH = 4000
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,49}$")
_FIELD_KEYS = {"key", "label", "type", "is_required", "help_text", "options"}
_FIELD_TYPES = {t.value for t in RequestFieldType}


def _clean_text(value: Any, name: str, *, max_length: int, required: bool = False) -> str:
    if not isinstance(value, str) or len(value.strip()) > max_length:
        raise ValueError(f"{name} must be text of at most {max_length} characters.")
    if required and not value.strip():
        raise ValueError(f"{name} is required.")
    return value.strip()


def clean_template_fields(rows: Any) -> list[dict[str, Any]]:
    """Validate and normalize a template's questions; raises ``ValueError`` with a message for the administrator."""
    if not isinstance(rows, list) or len(rows) > MAX_FIELDS:
        raise ValueError(f"Questions are a list of at most {MAX_FIELDS} entries.")
    cleaned: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, Mapping) or not set(row) <= _FIELD_KEYS:
            raise ValueError(f"Question {index} may only use: {', '.join(sorted(_FIELD_KEYS))}.")
        key = row.get("key")
        if not isinstance(key, str) or not _KEY.match(key):
            raise ValueError(f"Question {index} needs a key such as access_reason (lower case, digits, underscore).")
        if any(key == field["key"] for field in cleaned):
            raise ValueError(f"The question key '{key}' is used twice.")
        if row.get("type") not in _FIELD_TYPES:
            raise ValueError(f"Question '{key}' needs a type: {', '.join(sorted(_FIELD_TYPES))}.")
        is_required = row.get("is_required", False)
        if not isinstance(is_required, bool):
            raise ValueError(f"is_required of question '{key}' must be true or false.")
        options = row.get("options", [])
        if not isinstance(options, list) or len(options) > MAX_OPTIONS:
            raise ValueError(f"Options of question '{key}' are a list of at most {MAX_OPTIONS} texts.")
        options = [
            _clean_text(option, f"Options of question '{key}'", max_length=100, required=True) for option in options
        ]
        if (row["type"] == RequestFieldType.SELECT.value) != bool(options):
            raise ValueError(f"Question '{key}': only a select question has options, and it needs at least one.")
        cleaned.append(
            {
                "key": key,
                "label": _clean_text(row.get("label"), f"Label of question '{key}'", max_length=150, required=True),
                "type": row["type"],
                "is_required": is_required,
                "help_text": _clean_text(row.get("help_text", ""), f"Help of question '{key}'", max_length=255),
                "options": options,
            }
        )
    return cleaned


def clean_checklist(rows: Any) -> list[str]:
    if not isinstance(rows, list) or len(rows) > MAX_CHECKLIST_ITEMS:
        raise ValueError(f"The checklist is a list of at most {MAX_CHECKLIST_ITEMS} steps.")
    return [_clean_text(row, "A checklist step", max_length=255, required=True) for row in rows]


def _clean_answer(field: Mapping[str, Any], value: Any) -> tuple[Any, tuple[str, str] | None]:
    """``(stored value, None)`` or ``(None, (code, message))``."""
    kind = field["type"]
    if isinstance(value, str):
        value = value.strip()
    if value in (None, "") or (kind == RequestFieldType.CHECKBOX.value and value is False):
        if field["is_required"]:
            return None, ("required", f"Answer '{field['label']}'.")
        return (False if kind == RequestFieldType.CHECKBOX.value else ""), None
    if kind == RequestFieldType.CHECKBOX.value:
        return (True, None) if value is True else (None, ("invalid_type", "Send true or false."))
    if kind == RequestFieldType.NUMBER.value:
        if isinstance(value, bool) or not isinstance(value, int | float) or abs(value) > 1e12:
            return None, ("invalid_type", "Enter a number.")
        return value, None
    if not isinstance(value, str):
        return None, ("invalid_type", "Enter text.")
    if "\x00" in value:
        return None, ("invalid", "Remove the null character.")
    if kind == RequestFieldType.DATE.value:
        try:
            return date.fromisoformat(value).isoformat(), None
        except ValueError:
            return None, ("invalid", "Enter a date as YYYY-MM-DD.")
    if kind == RequestFieldType.SELECT.value:
        if value not in field["options"]:
            return None, ("invalid_choice", "Choose one of the options.")
        return value, None
    limit = TEXT_MAX_LENGTH if kind == RequestFieldType.TEXT.value else TEXTAREA_MAX_LENGTH
    if len(value) > limit:
        return None, ("max_length", f"Use at most {limit} characters.")
    return value, None


def snapshot_answers(template: RequestTemplate, answers: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The answers as stored on the ticket, in question order; raises ``InvalidFormAnswersError`` (422) per question."""
    problems: dict[str, DetailMessage] = {}
    known = {field["key"] for field in template.fields}
    for key in answers:
        if key not in known:
            problems[key] = DetailMessage("This request has no such question.", "unknown_field")
    snapshot = []
    for field in template.fields:
        value, problem = _clean_answer(field, answers.get(field["key"]))
        if problem is not None:
            problems[field["key"]] = DetailMessage(problem[1], problem[0])
        snapshot.append({"key": field["key"], "label": field["label"], "value": value})
    if problems:
        raise InvalidFormAnswersError(problems)
    return snapshot


@dataclass(frozen=True, slots=True)
class SetChecklistItemInput:
    ticket_key: str
    item_id: int
    is_done: bool


def set_checklist_item(command: SetChecklistItemInput, *, actor: Any) -> TicketChecklistItem:
    """Tick or untick a fulfilment step (agents). Race guard: the item row lock; setting the same state is a no-op."""
    ticket = get_ticket_for_actor(command.ticket_key, actor)
    if not can_triage_ticket(actor):
        raise PermissionDeniedError("Only service desk agents and administrators can update the checklist.")
    with transaction.atomic():
        item = TicketChecklistItem.objects.select_for_update().filter(pk=command.item_id, ticket=ticket).first()
        if item is None:
            raise RecordNotFoundError(f"Checklist item {command.item_id} not found.")
        if (item.done_at is not None) == command.is_done:
            return item
        item.done_at = timezone.now() if command.is_done else None
        item.done_by = actor_or_none(actor) if command.is_done else None
        item.save(update_fields=["done_at", "done_by"])
        TicketActivity.objects.create(
            ticket=ticket,
            event_type=ActivityEventType.CHECKLIST_UPDATED.value,
            actor=actor_or_none(actor),
            actor_name=actor_display_name(actor),
            payload={"item": item.text, "is_done": command.is_done},
        )
    return item


def copy_checklist(ticket: Ticket, template: RequestTemplate) -> None:
    TicketChecklistItem.objects.bulk_create(
        TicketChecklistItem(ticket=ticket, position=position, text=text)
        for position, text in enumerate(template.checklist, start=1)
    )
