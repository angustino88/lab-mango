"""Atomic requisition and acquisition-cost allocation commands."""

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import Q, Sum

from core.common.domain.money import check_currency, check_settlement
from core.labs.features.currencies.public import resolve_new_record_currency
from core.labs.features.procurement.application.audit import record_requisition_audit
from core.labs.features.procurement.application.collaboration import (
    Capability,
    require_draft_editor,
    require_requisition_capability,
)
from core.labs.features.procurement.exceptions import (
    RequisitionAllocationConflict,
    RequisitionChannelForbidden,
    RequisitionDraftConflict,
    RequisitionDraftValidationFailed,
    RequisitionETagRequired,
    RequisitionLocked,
    RequisitionNotFound,
    RequisitionPreconditionFailed,
)
from core.labs.models import (
    Department,
    GoodsReceiptLine,
    Group,
    Requisition,
    RequisitionAuditAction,
    RequisitionItem,
    RequisitionItemResource,
    RequisitionPriority,
    RequisitionTransaction,
)
from core.labs.models.procurement.requisition import REQUISITION_RESOURCE_MODELS, RequisitionStatus, SourcingChannel
from core.users.public import LabsPermission, has_permission


def _save_actor_stamped(instance, actor):
    """Save through the actor-aware base so created_by / modified_by are stamped."""
    instance.save(actor=actor)


@dataclass(frozen=True)
class RequisitionLineInput:
    description: str
    quantity: int = 1
    unit_price: Decimal = Decimal("0.00")
    notes: str = ""
    purpose: str | None = None
    priority_id: int | None = None
    unit: str | None = None


@dataclass(frozen=True)
class CreateRequisitionItemInput:
    requisition_id: int
    description: str
    quantity: int = 1
    unit_price: Decimal = Decimal("0.00")
    notes: str = ""
    currency: str | None = None  # the submitted unit price's currency; must be the requisition's (FMT-2)
    purpose: str | None = None
    priority_id: int | None = None
    unit: str | None = None
    request_id: str = ""


@dataclass(frozen=True)
class CreateRequisitionInput:
    request_date: date  # request date
    supplier: str = ""  # suggested supplier; the company chooses the vendor
    total_amount: Decimal = Decimal("0.00")  # 0.00 = price not yet known (M5)
    purchase_order_number: str = ""
    currency: str | None = None  # None: the admin-chosen default currency
    status: str = "draft"
    notes: str = ""
    items: tuple[RequisitionLineInput, ...] = field(default_factory=tuple)
    needed_by_date: date | None = None
    sourcing_channel: str = "company_procurement"
    loan_return_date: date | None = None
    request_id: str = ""
    # Internal transfer: the department (and optionally its group) the goods come from.
    source_department_id: int | None = None
    source_group_id: int | None = None
    # ... or a Lab Mango user, or a typed-in team or person outside Lab Mango (one kind only).
    source_user_id: int | None = None
    source_name: str = ""
    # Set by ``duplicate_requisition``: the requisition this draft was copied from (recorded in the audit trail).
    duplicated_from: int | None = None


@dataclass(frozen=True)
class DuplicateRequisitionInput:
    requisition_id: int
    request_date: date
    request_id: str = ""


@dataclass(frozen=True)
class CreateRequisitionItemResourceInput:
    requisition_item_id: int
    resource_type_id: int
    resource_id: int
    acquisition_price: Decimal
    currency: str | None = None  # must be the requisition's (FMT-2)
    request_id: str = ""


@dataclass(frozen=True)
class CreateRequisitionTransactionInput:
    requisition_id: int
    transaction_type: str
    amount: Decimal
    settled_at: datetime
    reference: str = ""
    notes: str = ""
    currency: str | None = None  # must be the requisition's (FMT-2)
    request_id: str = ""


@dataclass(frozen=True)
class DraftLineInput:
    description: str
    quantity: int
    unit_price: Decimal
    notes: str = ""
    purpose: str | None = None
    priority_id: int | None = None
    unit: str | None = None
    currency: str | None = None  # must be the requisition's (FMT-2)


@dataclass(frozen=True)
class UpdateRequisitionDraftInput:
    requisition_id: int
    if_match: str | None
    changes: dict[str, object]
    request_id: str


@dataclass(frozen=True)
class CreateDraftLineInput:
    requisition_id: int
    if_match: str | None
    line: DraftLineInput
    request_id: str


@dataclass(frozen=True)
class UpdateDraftLineInput:
    requisition_id: int
    item_id: int
    if_match: str | None
    changes: dict[str, object]
    request_id: str


@dataclass(frozen=True)
class DeleteDraftLineInput:
    requisition_id: int
    item_id: int
    if_match: str | None
    request_id: str


def requisition_etag(requisition: Requisition) -> str:
    return f'"requisition-{requisition.pk}-v{requisition.version}"'


def item_etag(item: RequisitionItem) -> str:
    return f'"item-{item.pk}-v{item.version}"'


def _require_match(if_match: str | None, current: str, *, allow_wildcard: bool = True) -> None:
    if if_match is None:
        raise RequisitionETagRequired("If-Match is required for this operation.")
    tags = _parse_if_match(if_match)
    if tags == "*":
        if not allow_wildcard:
            # Draft edits are collaborative: a wildcard would silently overwrite another person's save.
            raise RequisitionETagRequired("If-Match must name the version you edited; '*' is not accepted.")
        return
    if current in tags:
        return
    raise RequisitionPreconditionFailed("The requisition draft has changed; reload and retry.")


def _parse_if_match(value: str) -> list[str] | str:
    tags: list[str] = []
    index = 0
    length = len(value)
    while index < length:
        while index < length and value[index] in " \t":
            index += 1
        if index == length:
            break
        if value[index] == "*":
            index += 1
            while index < length and value[index] in " \t":
                index += 1
            if index != length or tags:
                raise RequisitionDraftValidationFailed("If-Match must contain valid entity tags.")
            return "*"
        start = index
        if value.startswith("W/", index):
            index += 2
        if index >= length or value[index] != '"':
            raise RequisitionDraftValidationFailed("If-Match must contain quoted entity tags.")
        index += 1
        while index < length and value[index] != '"':
            if value[index] in "\r\n":
                raise RequisitionDraftValidationFailed("If-Match contains an invalid entity tag.")
            index += 1
        if index == length:
            raise RequisitionDraftValidationFailed("If-Match contains an unterminated entity tag.")
        index += 1
        # Our tags name a record version, not response bytes. GZipMiddleware marks them weak (`W/"…"`) on
        # compressed responses, so a client that echoes the header it received must still match.
        tags.append(value[start:index].removeprefix("W/"))
        while index < length and value[index] in " \t":
            index += 1
        if index < length:
            if value[index] != ",":
                raise RequisitionDraftValidationFailed("If-Match must separate entity tags with commas.")
            index += 1
            if index == length:
                raise RequisitionDraftValidationFailed("If-Match must end with an entity tag.")
    if not tags:
        raise RequisitionDraftValidationFailed("If-Match must contain at least one entity tag.")
    return tags


def _set_lock_timeout() -> None:
    if connection.vendor == "postgresql":
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '3s'")
        except DatabaseError as exc:
            raise RequisitionDraftConflict("Requisition is busy; retry the request.") from exc


def _validate_draft_line(
    line: DraftLineInput, *, existing_priority_id: int | None = None
) -> RequisitionPriority | None:
    errors: dict[str, str] = {}
    if not line.description.strip() or len(line.description) > 255:
        errors["description"] = "Enter a description of at most 255 characters."
    if line.quantity < 1 or line.quantity > 1_000_000:
        errors["quantity"] = "Quantity must be between 1 and 1,000,000."
    if not line.unit_price.is_finite() or line.unit_price < 0 or line.unit_price.as_tuple().exponent < -2:
        errors["unit_price"] = "Unit price must be non-negative with at most two decimal places."
    if len(str(line.unit_price).replace(".", "").replace("-", "")) > 14:
        errors["unit_price"] = "Unit price exceeds the supported precision."
    if line.notes and len(line.notes) > 2_000:
        errors["notes"] = "Remark must be at most 2,000 characters."
    if line.purpose is not None:
        line_purpose = line.purpose.strip()
        if len(line_purpose) > 2_000 or (
            line_purpose and any(ord(char) < 32 and char not in "\t\n\r" for char in line_purpose)
        ):
            errors["purpose"] = "Purpose must be at most 2,000 characters and contain no control characters."
        elif not line_purpose:
            errors["purpose"] = "Purpose cannot be blank when provided."
    if line.unit is not None and not line.unit.strip():
        errors["unit"] = "Unit cannot be blank when provided."
    if line.unit is not None and len(line.unit.strip()) > 32:
        errors["unit"] = "Unit must be at most 32 characters."
    priority = None
    if line.priority_id is not None:
        priority = RequisitionPriority.objects.filter(pk=line.priority_id).first()
        if priority is None or (not priority.is_active and line.priority_id != existing_priority_id):
            errors["priority_id"] = "Select an active requisition priority."
    if errors:
        raise RequisitionDraftValidationFailed("Requisition line validation failed.", details=errors)
    return priority


def _unit_ref(unit) -> dict[str, object] | None:
    return {"id": unit.pk, "name": unit.name} if unit is not None else None


def _person_name(user) -> str:
    return getattr(user, "display_name", "") or user.get_full_name() or user.get_username()


@dataclass(frozen=True)
class TransferSource:
    """Where an internal transfer comes from: a department (and group), a Lab Mango user, or a typed-in name."""

    department: Department | None = None
    group: Group | None = None
    user: object | None = None
    name: str = ""

    @property
    def is_set(self) -> bool:
        return self.department is not None or self.user is not None or bool(self.name)

    @property
    def label(self) -> str:
        """How the source reads wherever the counterparty is shown ("EDS · EDS1", "Nam Tran", "Partner lab")."""
        if self.department is not None:
            return f"{self.department.name} · {self.group.name}" if self.group is not None else self.department.name
        if self.user is not None:
            return _person_name(self.user)
        return self.name

    def as_fields(self) -> dict[str, object]:
        return {
            "source_department": self.department,
            "source_group": self.group,
            "source_user": self.user,
            "source_name": self.name,
        }


MAX_SOURCE_NAME_LENGTH = 255
SOURCE_FIELDS = ("source_department_id", "source_group_id", "source_user_id", "source_name")


def require_channel_allowed(channel: str, actor) -> None:
    """Who may request what: requesters any channel; someone who only receives goods only internal transfers.

    API keys (no actor) are admitted by the view's policy as before.
    """
    if actor is None or channel == SourcingChannel.INTERNAL_TRANSFER:
        return
    if not has_permission(actor, LabsPermission.PROCUREMENT_REQUEST):
        raise RequisitionChannelForbidden(
            "You may raise internal transfers only; purchases, donations and loans are requested by the lab's "
            "requesters.",
            details={"sourcing_channel": "Only internal_transfer."},
        )


def has_transfer_source(requisition: Requisition) -> bool:
    return bool(requisition.source_department_id or requisition.source_user_id or requisition.source_name)


def resolve_transfer_source(
    channel: str,
    *,
    department_id: int | None = None,
    group_id: int | None = None,
    user_id: int | None = None,
    name: str | None = None,
    current: Requisition | None = None,
) -> TransferSource:
    """Where an internal transfer comes from, as one of three kinds (at most one):

    * a department from the organisation's list, optionally one of its groups (a group alone names its
      department);
    * a Lab Mango user;
    * a typed-in name, for a team or a person outside Lab Mango.

    Only an internal transfer names a source. Departments, groups and users must be active (one already on the
    requisition stays valid if it was deactivated later).
    """
    name = (name or "").strip()
    if department_id is None and group_id is None and user_id is None and not name:
        return TransferSource()
    if channel != SourcingChannel.INTERNAL_TRANSFER:
        raise RequisitionDraftValidationFailed(
            "Only an internal transfer names where the goods come from.",
            details={"source": "Only for internal transfers."},
        )
    kinds = sum((department_id is not None or group_id is not None, user_id is not None, bool(name)))
    if kinds > 1:
        raise RequisitionDraftValidationFailed(
            "Name one source: a department or group, a user, or a typed-in name.",
            details={"source": "One kind of source only."},
        )
    if len(name) > MAX_SOURCE_NAME_LENGTH:
        raise RequisitionDraftValidationFailed(
            "The source name is too long.", details={"source_name": f"At most {MAX_SOURCE_NAME_LENGTH} characters."}
        )
    if name:
        return TransferSource(name=name)
    if user_id is not None:
        user = get_user_model().objects.filter(pk=user_id).first()
        kept = current.source_user_id if current is not None else None
        if user is None or (not user.is_active and user.pk != kept):
            raise RequisitionDraftValidationFailed(
                "Select an active user.", details={"source_user_id": "Unknown or inactive user."}
            )
        return TransferSource(user=user)
    kept_department = current.source_department_id if current is not None else None
    kept_group = current.source_group_id if current is not None else None
    group = None
    if group_id is not None:
        group = Group.objects.select_related("department").filter(pk=group_id).first()
        if group is None or (not group.active and group.pk != kept_group):
            raise RequisitionDraftValidationFailed(
                "Select an active group.", details={"source_group_id": "Unknown or inactive group."}
            )
        if group.department_id is None:
            raise RequisitionDraftValidationFailed(
                "The group belongs to no department; choose the department instead.",
                details={"source_group_id": "Group without a department."},
            )
        if department_id is None:
            department_id = group.department_id
        elif group.department_id != department_id:
            raise RequisitionDraftValidationFailed(
                f"{group.name} is not a group of the selected department.",
                details={"source_group_id": "Not a group of the selected department."},
            )
    department = Department.objects.filter(pk=department_id).first()
    if department is None or (not department.active and department.pk != kept_department):
        raise RequisitionDraftValidationFailed(
            "Select an active department.", details={"source_department_id": "Unknown or inactive department."}
        )
    return TransferSource(department=department, group=group)


def _audit_snapshot(requisition: Requisition, item: RequisitionItem | None = None) -> dict[str, object]:
    result: dict[str, object] = {
        "supplier": requisition.supplier,
        "request_date": requisition.request_date.isoformat() if requisition.request_date else None,
        "purchase_order_number": requisition.purchase_order_number,
        "currency": requisition.currency,
        "total_amount": format(requisition.total_amount, ".2f"),
        "notes": requisition.notes,
        "needed_by_date": requisition.needed_by_date.isoformat() if requisition.needed_by_date else None,
        "company_request_number": requisition.company_request_number,
        "sourcing_channel": requisition.sourcing_channel,
        "loan_return_date": requisition.loan_return_date.isoformat() if requisition.loan_return_date else None,
        "source_department": _unit_ref(requisition.source_department),
        "source_group": _unit_ref(requisition.source_group),
        "source_user": (
            {"id": requisition.source_user_id, "name": _person_name(requisition.source_user)}
            if requisition.source_user_id
            else None
        ),
        "source_name": requisition.source_name,
    }
    if item is not None:
        result.update(
            {
                "quantity": item.quantity,
                "unit_price": format(item.unit_price, ".2f"),
                "line_value": format(item.quantity * item.unit_price, ".2f"),
                "description": item.description,
                "notes": item.notes,
                "purpose": item.purpose,
                "unit": item.unit,
                "priority": ({"id": item.priority_id, "code": item.priority.code} if item.priority_id else None),
            }
        )
    return result


def _record_audit(
    *,
    requisition: Requisition,
    item: RequisitionItem | None,
    item_id: int | None = None,
    action: str,
    actor,
    request_id: str,
    before,
    after,
) -> None:
    record_requisition_audit(
        requisition=requisition,
        item_id=item.pk if item else item_id,
        entity_type="requisition_item" if (item or item_id) else "requisition",
        entity_id=item.pk if item else (item_id or requisition.pk),
        action=action,
        actor=actor,
        request_id=request_id,
        before=before,
        after=after,
    )


def _locked_draft(requisition_id: int, actor) -> Requisition:
    _set_lock_timeout()
    try:
        requisition = Requisition.objects.select_for_update().filter(pk=requisition_id).first()
    except DatabaseError as exc:
        if "lock timeout" in str(exc).lower() or getattr(exc.__cause__, "pgcode", None) == "55P03":
            raise RequisitionDraftConflict("Requisition is busy; retry the request.") from exc
        raise
    if requisition is None:
        raise RequisitionNotFound("Requisition not found.")
    if requisition.status != RequisitionStatus.DRAFT:
        raise RequisitionDraftConflict("Only draft requisitions can be edited.")
    require_draft_editor(requisition, actor)
    return requisition


def _apply_transfer_source(requisition: Requisition, changes: dict[str, object]) -> None:
    """Resolve a draft's source after a change of channel or source, in place in ``changes``.

    Any source field in the change replaces the whole source with the fields sent (a new department without a
    group clears the group); leaving the transfer channel drops it. While a transfer names a source, ``supplier``
    (the counterparty shown everywhere) is its label.
    """
    sent = {key: changes.pop(key) for key in SOURCE_FIELDS if key in changes}
    channel = changes.get("sourcing_channel", requisition.sourcing_channel)
    if not sent:
        if channel == SourcingChannel.INTERNAL_TRANSFER:
            if has_transfer_source(requisition) and "supplier" in changes:
                changes["supplier"] = requisition.supplier  # the source's label stays the counterparty
            return
        if not has_transfer_source(requisition):
            return
    source = resolve_transfer_source(
        channel,
        department_id=sent.get("source_department_id"),
        group_id=sent.get("source_group_id"),
        user_id=sent.get("source_user_id"),
        name=sent.get("source_name"),
        current=requisition,
    )
    changes.update(source.as_fields())
    if source.is_set:
        changes["supplier"] = source.label
    elif has_transfer_source(requisition):
        changes["supplier"] = ""


@transaction.atomic
def update_requisition_draft(command: UpdateRequisitionDraftInput, *, actor) -> Requisition:
    requisition = _locked_draft(command.requisition_id, actor)
    _require_match(command.if_match, requisition_etag(requisition), allow_wildcard=False)
    allowed = {
        "supplier",
        "request_date",
        "purchase_order_number",
        "currency",
        "total_amount",
        "notes",
        "needed_by_date",
        "sourcing_channel",
        "loan_return_date",
        *SOURCE_FIELDS,
    }
    if set(command.changes) - allowed:
        raise RequisitionDraftValidationFailed("Unsupported requisition fields.")
    before = _audit_snapshot(requisition)
    if "sourcing_channel" in command.changes:
        require_channel_allowed(str(command.changes["sourcing_channel"]), actor)
    _apply_transfer_source(requisition, command.changes)
    if "currency" in command.changes:
        if not isinstance(command.changes["currency"], str):
            raise RequisitionDraftValidationFailed(
                "Currency must be a valid ISO 4217 code.", details={"currency": "Invalid currency."}
            )
        try:
            Requisition._meta.get_field("currency").run_validators(command.changes["currency"])
        except ValidationError as exc:
            raise RequisitionDraftValidationFailed(
                "Currency must be a valid ISO 4217 code.", details={"currency": "Invalid currency."}
            ) from exc
    currency = command.changes.get("currency", requisition.currency)
    if currency != requisition.currency:
        try:
            resolve_new_record_currency(currency)
        except ValidationError as exc:
            raise RequisitionDraftValidationFailed(
                f"{currency} is not an available currency.", details={"currency": "Unavailable currency."}
            ) from exc
    if currency != requisition.currency and (
        requisition.items.filter(resource_allocations__isnull=False).exists() or requisition.transactions.exists()
    ):
        raise RequisitionDraftConflict("Currency cannot change after allocation or transaction activity.")
    if "total_amount" in command.changes:
        try:
            total_amount = Decimal(command.changes["total_amount"])
        except (TypeError, ValueError, ArithmeticError) as exc:
            raise RequisitionDraftValidationFailed(
                "Requisition total must be a decimal amount.", details={"total_amount": "Invalid decimal."}
            ) from exc
        if not total_amount.is_finite() or total_amount < 0 or total_amount.as_tuple().exponent < -2:
            raise RequisitionDraftValidationFailed(
                "Requisition total must be non-negative with at most two decimal places.",
                details={"total_amount": "Invalid amount."},
            )
        command.changes["total_amount"] = total_amount
    if "supplier" in command.changes and len(str(command.changes["supplier"])) > 255:
        raise RequisitionDraftValidationFailed(
            "Supplier is too long.", details={"supplier": "At most 255 characters."}
        )
    if "sourcing_channel" in command.changes and command.changes["sourcing_channel"] not in SourcingChannel.values:
        raise RequisitionDraftValidationFailed(
            "Select a valid sourcing channel.", details={"sourcing_channel": "Invalid choice."}
        )
    if "purchase_order_number" in command.changes and len(str(command.changes["purchase_order_number"])) > 100:
        raise RequisitionDraftValidationFailed(
            "Purchase order number is too long.", details={"purchase_order_number": "At most 100 characters."}
        )
    if "notes" in command.changes and len(str(command.changes["notes"])) > 2_000:
        raise RequisitionDraftValidationFailed(
            "Notes must be at most 2,000 characters.", details={"notes": "Too long."}
        )
    requisition.last_modified_by = actor
    changed = False
    for field_name, value in command.changes.items():
        if getattr(requisition, field_name) != value:
            setattr(requisition, field_name, value)
            changed = True
    if changed:
        requisition.version += 1
        update_fields = set(command.changes) | {"version", "last_modified_by", "modified"}
        requisition.save(actor=actor, update_fields=update_fields)
        after = _audit_snapshot(requisition)
        _record_audit(
            requisition=requisition,
            item=None,
            action="update",
            actor=actor,
            request_id=command.request_id,
            before=before,
            after=after,
        )
    return requisition


# Lines per requisition. Every path that adds lines enforces it, so the unpaginated line list (the sheet, the
# Excel export) always holds every line; a bigger request is split into several requisitions.
MAX_REQUISITION_LINES = 500


def require_line_capacity(requisition: Requisition, *, adding: int = 1, existing: int | None = None) -> None:
    count = requisition.items.count() if existing is None else existing
    if count + adding > MAX_REQUISITION_LINES:
        raise RequisitionDraftValidationFailed(
            f"A requisition holds at most {MAX_REQUISITION_LINES} lines (it has {count}); split the request into "
            "another requisition.",
            details={"items": "Line limit exceeded."},
        )


@transaction.atomic
def create_draft_line(command: CreateDraftLineInput, *, actor) -> RequisitionItem:
    requisition = _locked_draft(command.requisition_id, actor)
    check_currency(command.line.currency, requisition.currency, field="unit_price")
    require_line_capacity(requisition)
    priority = _validate_draft_line(command.line)
    item = RequisitionItem(
        requisition=requisition,
        description=command.line.description.strip(),
        quantity=command.line.quantity,
        unit_price=command.line.unit_price,
        notes=command.line.notes.strip(),
        purpose=command.line.purpose.strip() if command.line.purpose else command.line.purpose,
        priority=priority,
        unit=command.line.unit.strip() if command.line.unit else command.line.unit,
        creator=actor,
        last_modified_by=actor,
    )
    item.full_clean()
    item.save(actor=actor)
    requisition.version += 1
    requisition.last_modified_by = actor
    requisition.save(actor=actor)
    _record_audit(
        requisition=requisition,
        item=item,
        action="create",
        actor=actor,
        request_id=command.request_id,
        before=None,
        after=_audit_snapshot(requisition, item),
    )
    return item


@transaction.atomic
def update_draft_line(command: UpdateDraftLineInput, *, actor) -> RequisitionItem:
    requisition = _locked_draft(command.requisition_id, actor)
    changes = dict(command.changes)
    check_currency(changes.pop("currency", None), requisition.currency, field="unit_price")
    command = replace(command, changes=changes)
    item = (
        RequisitionItem.objects.select_for_update().filter(pk=command.item_id, requisition_id=requisition.pk).first()
    )
    if item is None:
        raise RequisitionNotFound("Requisition line not found.")
    _require_match(command.if_match, item_etag(item), allow_wildcard=False)
    if item.resource_allocations.exists():
        raise RequisitionDraftConflict("Allocated requisition lines cannot be edited.")
    allowed = {"description", "quantity", "unit_price", "notes", "purpose", "priority_id", "unit"}
    if set(command.changes) - allowed:
        raise RequisitionDraftValidationFailed("Unsupported requisition line fields.")
    before = _audit_snapshot(requisition, item)
    values = {
        "description": item.description,
        "quantity": item.quantity,
        "unit_price": item.unit_price,
        "notes": item.notes,
        "purpose": item.purpose,
        "priority_id": item.priority_id,
        "unit": item.unit,
    }
    values.update(command.changes)
    if "priority_id" in values:
        values["priority_id"] = int(values["priority_id"]) if values["priority_id"] is not None else None
    line = DraftLineInput(**values)
    priority = _validate_draft_line(line, existing_priority_id=item.priority_id)
    changed = any(getattr(item, key) != value for key, value in command.changes.items() if key != "priority_id")
    changed = changed or ("priority_id" in command.changes and item.priority_id != command.changes["priority_id"])
    if changed:
        item.description = line.description.strip()
        item.quantity = line.quantity
        item.unit_price = line.unit_price
        item.notes = line.notes.strip()
        item.purpose = line.purpose.strip() if line.purpose else line.purpose
        item.priority = priority
        item.unit = line.unit.strip() if line.unit else line.unit
        item.version += 1
        item.last_modified_by = actor
        item_update_fields = set(command.changes)
        if "priority_id" in item_update_fields:
            item_update_fields.remove("priority_id")
            item_update_fields.add("priority")
        item_update_fields.update({"version", "last_modified_by", "modified"})
        item.full_clean()
        item.save(actor=actor, update_fields=item_update_fields)
        requisition.version += 1
        requisition.last_modified_by = actor
        requisition.save(actor=actor)
        after = _audit_snapshot(requisition, item)
        _record_audit(
            requisition=requisition,
            item=item,
            action="update",
            actor=actor,
            request_id=command.request_id,
            before=before,
            after=after,
        )
    return item


@transaction.atomic
def delete_draft_line(command: DeleteDraftLineInput, *, actor) -> None:
    requisition = _locked_draft(command.requisition_id, actor)
    item = (
        RequisitionItem.objects.select_for_update().filter(pk=command.item_id, requisition_id=requisition.pk).first()
    )
    if item is None:
        raise RequisitionNotFound("Requisition line not found.")
    _require_match(command.if_match, item_etag(item), allow_wildcard=False)
    if item.resource_allocations.exists():
        raise RequisitionDraftConflict("Allocated requisition lines cannot be removed.")
    before = _audit_snapshot(requisition, item)
    item_id = item.pk
    item.delete()
    requisition.version += 1
    requisition.last_modified_by = actor
    requisition.save(actor=actor)
    _record_audit(
        requisition=requisition,
        item=None,
        item_id=item_id,
        action="delete",
        actor=actor,
        request_id=command.request_id,
        before=before,
        after=None,
    )


@transaction.atomic
def create_requisition(command: CreateRequisitionInput, *, actor) -> Requisition:
    if command.total_amount < 0:
        raise ValidationError({"total_amount": "Requisition total must be non-negative."})
    currency = resolve_new_record_currency(command.currency)
    if command.status not in RequisitionStatus.values:
        raise ValidationError({"status": "Select a valid requisition status."})
    if command.sourcing_channel not in SourcingChannel.values:
        raise ValidationError({"sourcing_channel": "Select a valid sourcing channel."})
    if command.status != RequisitionStatus.DRAFT:
        # A request is sent to the company, ordered by the company and received with evidence through the
        # lifecycle commands; creating it directly in a later state would bypass those records.
        raise ValidationError({"status": "A requisition starts as a draft; send it to the company when ready."})
    require_channel_allowed(command.sourcing_channel, actor)
    source = resolve_transfer_source(
        command.sourcing_channel,
        department_id=command.source_department_id,
        group_id=command.source_group_id,
        user_id=command.source_user_id,
        name=command.source_name,
    )
    requisition = Requisition(
        supplier=source.label or command.supplier.strip(),
        **source.as_fields(),
        needed_by_date=command.needed_by_date,
        sourcing_channel=command.sourcing_channel,
        loan_return_date=command.loan_return_date,
        purchase_order_number=command.purchase_order_number,
        request_date=command.request_date,
        currency=currency,
        total_amount=command.total_amount,
        status=command.status,
        notes=command.notes,
        creator=actor,
        last_modified_by=actor,
    )
    _save_actor_stamped(requisition, actor)
    require_line_capacity(requisition, adding=len(command.items), existing=0)
    for item_input in command.items:
        if not item_input.description.strip() or item_input.quantity < 1 or item_input.unit_price < 0:
            raise ValidationError({"items": "Requisition item descriptions, quantities, and prices are invalid."})
        priority = _validate_draft_line(
            DraftLineInput(
                description=item_input.description,
                quantity=item_input.quantity,
                unit_price=item_input.unit_price,
                notes=item_input.notes,
                purpose=item_input.purpose,
                priority_id=item_input.priority_id,
                unit=item_input.unit,
            )
        )
        item = RequisitionItem(
            requisition=requisition,
            description=item_input.description,
            quantity=item_input.quantity,
            unit_price=item_input.unit_price,
            notes=item_input.notes,
            purpose=item_input.purpose.strip() if item_input.purpose else item_input.purpose,
            priority=priority,
            unit=item_input.unit.strip() if item_input.unit else item_input.unit,
            creator=actor,
            last_modified_by=actor,
        )
        _save_actor_stamped(item, actor)
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.CREATE,
        entity_type="requisition",
        entity_id=requisition.pk,
        actor=actor,
        request_id=command.request_id,
        after={
            **_audit_snapshot(requisition),
            "status": requisition.status,
            **({"duplicated_from": command.duplicated_from} if command.duplicated_from else {}),
            "lines": [
                {
                    "description": line.description,
                    "quantity": line.quantity,
                    "unit_price": format(line.unit_price, ".2f"),
                    "purpose": line.purpose,
                }
                for line in command.items
            ],
        },
    )
    return requisition


@transaction.atomic
def duplicate_requisition(command: DuplicateRequisitionInput, *, actor) -> Requisition:
    """Start a new draft from an existing requisition: a repeat order without retyping it.

    The new draft belongs to the caller and copies the header (supplier, channel, currency, notes) and every line
    as it stands now (description, quantity, unit, price, purpose, priority, notes). A line that was replaced is
    left out (its replacement is copied); dates, references, receipts, documents, collaborators and approvals are
    not copied. The caller must be able to read the source; the view also requires the right to create requests.
    """
    source = Requisition.objects.filter(pk=command.requisition_id).first()
    if source is None:
        raise RequisitionNotFound("Requisition not found.")
    require_requisition_capability(source, actor, Capability.READ)
    lines = [
        RequisitionLineInput(
            description=item.description,
            quantity=item.quantity,
            unit_price=item.unit_price,
            notes=item.notes,
            purpose=item.purpose,
            priority_id=item.priority_id,
            unit=item.unit,
        )
        for item in source.items.filter(replacements__isnull=True).order_by("pk")
    ]
    return create_requisition(
        CreateRequisitionInput(
            request_date=command.request_date,
            supplier=source.supplier,
            currency=source.currency,
            notes=source.notes,
            items=tuple(lines),
            sourcing_channel=source.sourcing_channel,
            # The source is copied while it is still in use; otherwise the new draft asks for one again.
            source_department_id=source.source_department_id
            if source.source_department and source.source_department.active
            else None,
            source_group_id=source.source_group_id
            if source.source_group and source.source_group.active and source.source_department.active
            else None,
            source_user_id=source.source_user_id if source.source_user and source.source_user.is_active else None,
            source_name=source.source_name,
            request_id=command.request_id,
            duplicated_from=source.pk,
        ),
        actor=actor,
    )


@transaction.atomic
def create_requisition_item(command: CreateRequisitionItemInput, *, actor) -> RequisitionItem:
    requisition = Requisition.objects.select_for_update().get(pk=command.requisition_id)
    check_currency(command.currency, requisition.currency, field="unit_price")
    if requisition.status != RequisitionStatus.DRAFT:
        raise RequisitionLocked(
            "Lines can only be added to a draft requisition; an ordered requisition is a commitment."
        )
    require_draft_editor(requisition, actor)
    require_line_capacity(requisition)
    if not command.description.strip() or command.quantity < 1 or command.unit_price < 0:
        raise ValidationError({"items": "Requisition item descriptions, quantities, and prices are invalid."})
    # The route's serializer accepts the draft metadata; validate it with the same rules as draft lines.
    priority = _validate_draft_line(
        DraftLineInput(
            description=command.description,
            quantity=command.quantity,
            unit_price=command.unit_price,
            notes=command.notes,
            purpose=command.purpose,
            priority_id=command.priority_id,
            unit=command.unit,
        )
    )
    item = RequisitionItem(
        requisition=requisition,
        description=command.description,
        quantity=command.quantity,
        unit_price=command.unit_price,
        notes=command.notes,
        purpose=command.purpose.strip() if command.purpose else command.purpose,
        priority=priority,
        unit=command.unit.strip() if command.unit else command.unit,
        creator=actor,
        last_modified_by=actor,
    )
    item.full_clean()
    _save_actor_stamped(item, actor)
    requisition.version += 1
    requisition.save(actor=actor, update_fields={"version", "modified"})
    _record_audit(
        requisition=requisition,
        item=item,
        action=RequisitionAuditAction.CREATE,
        actor=actor,
        request_id=command.request_id,
        before=None,
        after=_audit_snapshot(requisition, item),
    )
    return item


@transaction.atomic
def create_requisition_item_resource(
    command: CreateRequisitionItemResourceInput,
    *,
    actor,
) -> RequisitionItemResource:
    # All requisition writers acquire the aggregate root before its lines. Fetch the
    # parent id without a lock, then lock parent and line in the shared order.
    item_requisition_id = RequisitionItem.objects.values_list("requisition_id", flat=True).get(
        pk=command.requisition_item_id
    )
    requisition = Requisition.objects.select_for_update().get(pk=item_requisition_id)
    check_currency(command.currency, requisition.currency, field="acquisition_price")
    item = RequisitionItem.objects.select_for_update().get(
        pk=command.requisition_item_id, requisition_id=requisition.pk
    )
    if requisition.status == RequisitionStatus.CANCELLED:
        raise RequisitionLocked("Resources cannot be allocated to a cancelled requisition.")
    # Traceability: a resource is registered against a requisition line only for units that were received and
    # accepted on an active goods receipt (backed by evidence documents).
    accepted = sum(
        GoodsReceiptLine.objects.filter(requisition_item=item, receipt__voided_at__isnull=True).values_list(
            "quantity_accepted", flat=True
        )
    )
    if item.resource_allocations.count() >= accepted:
        raise RequisitionAllocationConflict(
            "Record a goods receipt for this line before allocating resources "
            f"({accepted} unit(s) accepted, all already allocated)."
        )
    resource_type = ContentType.objects.get(pk=command.resource_type_id)
    if (resource_type.app_label, resource_type.model) not in REQUISITION_RESOURCE_MODELS:
        raise ValidationError({"resource_type": "This resource type cannot be allocated to a requisition item."})
    allocation = RequisitionItemResource(
        requisition_item=item,
        resource_type=resource_type,
        resource_id=command.resource_id,
        acquisition_price=command.acquisition_price,
        creator=actor,
        last_modified_by=actor,
    )
    allocation.full_clean()
    try:
        with transaction.atomic():
            _save_actor_stamped(allocation, actor)
    except IntegrityError as exc:
        # Only the named uniqueness guard represents a duplicate-resource race.
        cause = exc.__cause__
        constraint_name = getattr(getattr(cause, "diag", None), "constraint_name", None)
        if constraint_name != "requisition_resource_unique":
            raise
        raise RequisitionAllocationConflict("The resource is already allocated to a requisition.") from exc
    record_requisition_audit(
        requisition=requisition,
        item_id=item.pk,
        action=RequisitionAuditAction.ALLOCATE,
        entity_type="requisition_item_resource",
        entity_id=allocation.pk,
        actor=actor,
        request_id=command.request_id,
        after={
            "resource_kind": resource_type.model,
            "resource_id": allocation.resource_id,
            "acquisition_price": format(allocation.acquisition_price, ".2f"),
        },
    )
    return allocation


@transaction.atomic
def create_requisition_transaction(
    command: CreateRequisitionTransactionInput,
    *,
    actor,
) -> RequisitionTransaction:
    requisition = Requisition.objects.select_for_update().get(pk=command.requisition_id)
    check_currency(command.currency, requisition.currency, field="total")
    # The requisition row lock above serializes every settlement of this requisition, so the sums are current.
    totals = RequisitionTransaction.objects.filter(requisition=requisition).aggregate(
        paid=Sum("amount", filter=Q(transaction_type="payment"), default=Decimal("0.00")),
        refunded=Sum("amount", filter=Q(transaction_type="refund"), default=Decimal("0.00")),
    )
    check_settlement(
        transaction_type=command.transaction_type,
        amount=command.amount,
        paid=totals["paid"],
        refunded=totals["refunded"],
        owed=requisition.total_amount,
        currency=requisition.currency,
        field="total",
    )
    record = RequisitionTransaction(
        requisition=requisition,
        transaction_type=command.transaction_type,
        amount=command.amount,
        settled_at=command.settled_at,
        reference=command.reference,
        notes=command.notes,
        creator=actor,
        last_modified_by=actor,
    )
    record.full_clean()
    _save_actor_stamped(record, actor)
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.TRANSACTION,
        entity_type="requisition_transaction",
        entity_id=record.pk,
        actor=actor,
        request_id=command.request_id,
        after={
            "transaction_type": record.transaction_type,
            "amount": format(record.amount, ".2f"),
            "settled_at": record.settled_at.isoformat(),
            "reference": record.reference,
        },
    )
    return record


__all__ = [
    "MAX_REQUISITION_LINES",
    "DuplicateRequisitionInput",
    "duplicate_requisition",
    "CreateDraftLineInput",
    "CreateRequisitionInput",
    "CreateRequisitionItemInput",
    "CreateRequisitionItemResourceInput",
    "CreateRequisitionTransactionInput",
    "DeleteDraftLineInput",
    "DraftLineInput",
    "RequisitionLineInput",
    "UpdateDraftLineInput",
    "UpdateRequisitionDraftInput",
    "create_draft_line",
    "create_requisition",
    "create_requisition_item",
    "create_requisition_item_resource",
    "create_requisition_transaction",
    "delete_draft_line",
    "item_etag",
    "requisition_etag",
    "update_draft_line",
    "update_requisition_draft",
]
