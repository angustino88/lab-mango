"""Requisitions of the demo lab, from draft to payment.

Each requisition in ``data/procurement.json`` says how far it got (``reach``). Its steps are commands of the
procurement feature, run by the person who would do them, with the documents each step needs.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any

from tools.stubs.demo.documents import render
from tools.stubs.demo.inventory import Inventory, serial_number
from tools.stubs.demo.people import People
from tools.stubs.demo.timeline import Calendar, Event, load, moment

CURRENCY = "EUR"
COMPANY, LOAN = "company_procurement", "loan"
# The document each channel needs before the lab commits to it.
AGREEMENTS = {
    "direct_purchase": ("quotation", "Quotation"),
    "donation": ("donation_agreement", "Donation agreement"),
    "internal_transfer": ("transfer_record", "Internal transfer record"),
    LOAN: ("loan_agreement", "Rental agreement"),
}
REACHES = ("draft", "awaiting_approval", "rejected", "submitted", "ordered", "partial", "received", "returned")
CENT = Decimal("0.01")

Step = Callable[[Any], bool]


class Procurement:
    def __init__(self, calendar: Calendar, people: People, inventory: Inventory) -> None:
        self.calendar = calendar
        self.people = people
        self.inventory = inventory
        self.spec = load("procurement")

    def events(self) -> list[Event]:
        events = []
        for number, item in enumerate(self.spec["requisitions"], start=1):
            events += self._story(_Requisition(self, number, item))
        return events

    def _story(self, item: _Requisition) -> list[Event]:
        """The steps of one requisition. They count in working days, so none falls on a weekend or changes places."""
        spec = item.spec
        reach = "submitted" if spec["reach"] == "cancelled" else spec["reach"]
        goes_to = REACHES.index(reach)
        events = [Event(self.calendar.at(spec["days"], 10), "requisitions", item.create)]

        def step(workdays: int, hour: float, run: Step) -> None:
            at = moment(self.calendar.workdays_after(spec["days"], workdays), hour)
            events.append(Event(at, "requisition steps", item.when_found(run)))

        if goes_to >= REACHES.index("awaiting_approval"):
            step(0, 13, item.request_approval)
        if reach == "rejected":
            step(1, 11, lambda found: item.decide(found, "rejected"))
        if goes_to < REACHES.index("submitted"):
            return events
        step(1, 11, lambda found: item.decide(found, "approved"))
        if item.channel == COMPANY:
            step(2, 9, item.send_to_company)
            if spec["reach"] == "cancelled":
                step(6, 10, item.cancel)
        else:
            step(2, 9, item.commit)
        if goes_to < REACHES.index("ordered"):
            return events
        ordered = 5 if item.channel == COMPANY else 2
        if item.channel == COMPANY:
            step(ordered, 15, item.company_ordered)
        if "deposit" in spec:
            step(ordered + 1, 11, item.pay_deposit)
        if goes_to < REACHES.index("partial"):
            return events
        delivered = ordered + spec["lead"]
        if spec.get("partial_first") or reach == "partial":
            step(delivered - 4, 10, item.receive_part)
        if reach != "partial":
            step(delivered, 14, item.receive_rest)
            step(delivered + 3, 16, item.file_signed_receipts)
            if spec.get("paid"):
                step(delivered + 10, 11, item.pay_rest)
        if reach == "returned":
            step(delivered + spec["loan_days"], 15, item.hand_back)
        return events


class _Requisition:
    """One requisition of the story. Every step looks at the stored state first, so it can run again."""

    def __init__(self, story: Procurement, number: int, spec: dict[str, Any]) -> None:
        self.calendar = story.calendar
        self.people = story.people
        self.inventory = story.inventory
        self.spec = spec
        self.number = number
        self.channel: str = spec.get("channel", COMPANY)
        self.owner = story.people[spec["by"]]
        self.approver = story.people[spec.get("approver", "paul")]
        self.storekeeper = story.people["sam"]
        self.finance = story.people["fiona"]
        self.total = sum((Decimal(line["price"]) * line["qty"] for line in spec["lines"]), Decimal("0.00"))
        self.reference = f"{self.calendar.workday(spec['days']):%y%m}-{number:03d}"

    # Finding it again -------------------------------------------------------------------------------------

    def find(self) -> Any | None:
        from core.labs.models import Requisition

        return Requisition.objects.filter(
            creator=self.owner, notes=self.spec["notes"], request_date=self.calendar.workday(self.spec["days"])
        ).first()

    def when_found(self, step: Step) -> Callable[[], bool]:
        def run() -> bool:
            requisition = self.find()
            return requisition is not None and step(requisition)

        return run

    # Draft and approval -----------------------------------------------------------------------------------

    def create(self) -> bool:
        from core.labs.features.procurement.public import (
            CreateRequisitionInput,
            RequisitionLineInput,
            SetCollaboratorInput,
            create_requisition,
            set_requisition_collaborator,
        )
        from core.labs.models import RequisitionPriority

        if self.find() is not None:
            return False
        spec = self.spec
        priorities = dict(RequisitionPriority.objects.values_list("code", "pk"))
        lead = spec.get("needed_in")
        requisition = create_requisition(
            CreateRequisitionInput(
                request_date=self.calendar.workday(spec["days"]),
                supplier=spec.get("supplier", ""),
                total_amount=self.total,
                currency=CURRENCY,
                notes=spec["notes"],
                items=tuple(
                    RequisitionLineInput(
                        description=line["what"],
                        quantity=line["qty"],
                        unit_price=Decimal(line["price"]),
                        purpose=line["purpose"],
                        priority_id=priorities.get(line["priority"]),
                        unit=line.get("unit"),
                    )
                    for line in spec["lines"]
                ),
                needed_by_date=self.calendar.workday(spec["days"] + 42 if lead is None else lead),
                sourcing_channel=self.channel,
                loan_return_date=(
                    self.calendar.workdays_after(spec["days"], 2 + spec["lead"] + spec["loan_days"])
                    if self.channel == LOAN
                    else None
                ),
                source_name=spec.get("source", ""),
            ),
            actor=self.owner,
        )
        if "editor" in spec:
            set_requisition_collaborator(
                SetCollaboratorInput(
                    requisition_id=requisition.pk, user_id=self.people[spec["editor"]].pk, role="editor"
                ),
                actor=self.owner,
            )
        return True

    def request_approval(self, requisition: Any) -> bool:
        from core.labs.features.procurement.public import RequestApprovalInput, request_requisition_approval
        from core.labs.models import RequisitionApproval

        if requisition.status != "draft" or RequisitionApproval.objects.filter(requisition=requisition).exists():
            return False
        if self.channel == COMPANY and self.total > 1000:
            self._attach(requisition, "quotation", "Quotation", f"Q-{self.reference}")
            requisition.refresh_from_db()
        request_requisition_approval(
            RequestApprovalInput(requisition_id=requisition.pk, if_match="*", approver_ids=(self.approver.pk,)),
            actor=self.owner,
        )
        return True

    def decide(self, requisition: Any, decision: str) -> bool:
        from core.labs.features.procurement.public import (
            DecideApprovalInput,
            approval_state,
            decide_requisition_approval,
        )

        if requisition.status != "draft" or approval_state(requisition).status != "pending":
            return False
        decide_requisition_approval(
            DecideApprovalInput(
                requisition_id=requisition.pk,
                if_match="*",
                decision=decision,
                reason=self.spec.get("reject_reason", ""),
            ),
            actor=self.approver,
        )
        return True

    # Order ------------------------------------------------------------------------------------------------

    def _approved(self, requisition: Any) -> bool:
        from core.labs.features.procurement.public import approval_state

        return requisition.status == "draft" and approval_state(requisition).status == "approved"

    def _move(self, requisition: Any, to_status: str, **fields: Any) -> bool:
        from core.labs.features.procurement.public import (
            TransitionRequisitionStatusInput,
            transition_requisition_status,
        )

        transition_requisition_status(
            TransitionRequisitionStatusInput(
                requisition_id=requisition.pk, to_status=to_status, if_match="*", **fields
            ),
            actor=self.owner,
        )
        return True

    def send_to_company(self, requisition: Any) -> bool:
        return self._approved(requisition) and self._move(
            requisition, "submitted", company_request_number=f"REQ-{self.reference}"
        )

    def company_ordered(self, requisition: Any) -> bool:
        if requisition.status != "submitted":
            return False
        number = f"PO-{self.reference}"
        document = self._attach(requisition, "purchase_order", "Purchase order", number)
        return self._move(requisition, "ordered", purchase_order_number=number, document_ids=(document,))

    def commit(self, requisition: Any) -> bool:
        """The other channels have one step: the lab signs the quotation or agreement."""
        if not self._approved(requisition):
            return False
        kind, title = AGREEMENTS[self.channel]
        self._attach(requisition, kind, title, f"AG-{self.reference}")
        return self._move(requisition, "ordered")

    def cancel(self, requisition: Any) -> bool:
        if requisition.status != "submitted":
            return False
        document = self._attach(requisition, "correction", "Cancellation record", f"CX-{self.reference}")
        return self._move(requisition, "cancelled", reason=self.spec["cancel_reason"], document_ids=(document,))

    # Delivery ---------------------------------------------------------------------------------------------

    def receive_part(self, requisition: Any) -> bool:
        """The first parcel holds half of the first line."""
        if requisition.receipts.exists():
            return False
        first = requisition.items.order_by("pk").first()
        return self._receive(requisition, {first.pk: first.quantity // 2}, parcel=1)

    def receive_rest(self, requisition: Any) -> bool:
        accepted: dict[int, int] = {}
        for receipt in requisition.receipts.filter(voided_at__isnull=True).prefetch_related("lines"):
            for line in receipt.lines.all():
                accepted[line.requisition_item_id] = accepted.get(line.requisition_item_id, 0) + line.quantity_accepted
        open_lines = {item.pk: item.quantity - accepted.get(item.pk, 0) for item in requisition.items.all()}
        parcel = requisition.receipts.count() + 1
        return self._receive(requisition, {pk: count for pk, count in open_lines.items() if count > 0}, parcel=parcel)

    def _receive(self, requisition: Any, quantities: dict[int, int], *, parcel: int) -> bool:
        from django.utils import timezone

        from core.labs.features.procurement.public import (
            ReceiptLineInput,
            RecordGoodsReceiptInput,
            record_goods_receipt,
        )

        if requisition.status != "ordered" or not quantities:
            return False
        items = list(requisition.items.order_by("pk"))
        arrived: list[tuple[Any, Any, list[Any]]] = []
        for item, line in zip(items, self.spec["lines"], strict=False):
            if item.pk in quantities and "model" in line:
                bought = self.inventory.units_bought(self.spec["key"], line["model"])[: item.quantity]
                known = item.resource_allocations.count()
                arrived.append((item, line, bought[known : known + quantities[item.pk]]))
        serials = {item.pk: tuple(serial_number(unit) for unit in units) for item, _, units in arrived}
        number = f"DN-{self.reference}-{parcel}"
        document = self._attach(
            requisition,
            "delivery_note",
            "Delivery note",
            number,
            lines=[
                (item.description, quantities[item.pk], item.unit_price) for item in items if item.pk in quantities
            ],
        )
        record_goods_receipt(
            RecordGoodsReceiptInput(
                requisition_id=requisition.pk,
                if_match="*",
                received_at=timezone.now() - timedelta(minutes=40),
                lines=tuple(
                    ReceiptLineInput(item_id=pk, quantity_accepted=count, serial_numbers=serials.get(pk, ()))
                    for pk, count in quantities.items()
                ),
                document_ids=(document,),
                received_by_name=self.storekeeper.display_name,
                carrier="Saigon Express Couriers" if self.channel != "internal_transfer" else "",
                delivery_note_number=number,
            ),
            actor=self.storekeeper,
        )
        for item, line, units in arrived:
            self._register(item, Decimal(line["price"]), units)
        return True

    def file_signed_receipts(self, requisition: Any) -> bool:
        """File the signed copy of each goods receipt, a few days after the last delivery."""
        filed = False
        for receipt in requisition.receipts.filter(voided_at__isnull=True).order_by("pk"):
            if not receipt.documents.filter(document_type="goods_receipt").exists():
                number = f"{receipt.receipt_number}-signed"
                self._attach(requisition, "goods_receipt", "Goods receipt", number, receipt_id=receipt.pk)
                filed = True
        return filed

    def _register(self, item: Any, price: Decimal, units: list[Any]) -> None:
        """Put the delivered units into the inventory and link each one to the line that paid for it."""
        from django.contrib.contenttypes.models import ContentType

        from core.labs.features.procurement.public import (
            CreateRequisitionItemResourceInput,
            create_requisition_item_resource,
        )
        from core.labs.models import Equipment

        self.inventory.register(units)
        equipment_type = ContentType.objects.get_for_model(Equipment)
        for unit in units:
            create_requisition_item_resource(
                CreateRequisitionItemResourceInput(
                    requisition_item_id=item.pk,
                    resource_type_id=equipment_type.pk,
                    resource_id=self.inventory.equipment(unit.sku).pk,
                    acquisition_price=price,
                ),
                actor=self.storekeeper,
            )

    def hand_back(self, requisition: Any) -> bool:
        from django.utils import timezone

        from core.labs.features.procurement.public import RecordLoanReturnInput, record_loan_return

        if requisition.status != "received":
            return False
        document = self._attach(requisition, "return_record", "Return record", f"RT-{self.reference}")
        record_loan_return(
            RecordLoanReturnInput(
                requisition_id=requisition.pk,
                if_match="*",
                returned_at=timezone.now() - timedelta(minutes=30),
                document_ids=(document,),
                notes="Returned complete and without damage.",
            ),
            actor=self.owner,
        )
        return True

    # Money ------------------------------------------------------------------------------------------------

    @property
    def deposit(self) -> Decimal:
        return (self.total * Decimal(self.spec.get("deposit", "0"))).quantize(CENT)

    def pay_deposit(self, requisition: Any) -> bool:
        if requisition.status not in {"ordered", "received"}:
            return False
        return self._pay(requisition, self.deposit, f"TT-{self.reference}-D", "Deposit on order")

    def pay_rest(self, requisition: Any) -> bool:
        if requisition.status != "received":
            return False
        reference = f"TT-{self.reference}"
        if requisition.transactions.filter(reference=reference).exists():
            return False
        self._attach(requisition, "invoice", "Invoice", f"INV-{self.reference}")
        return self._pay(requisition, self.total - self.deposit, reference, "Invoice paid in full")

    def _pay(self, requisition: Any, amount: Decimal, reference: str, notes: str) -> bool:
        from django.utils import timezone

        from core.labs.features.procurement.public import (
            CreateRequisitionTransactionInput,
            create_requisition_transaction,
        )

        if requisition.transactions.filter(reference=reference).exists():
            return False
        create_requisition_transaction(
            CreateRequisitionTransactionInput(
                requisition_id=requisition.pk,
                transaction_type="payment",
                amount=amount,
                settled_at=timezone.now(),
                reference=reference,
                notes=notes,
            ),
            actor=self.finance,
        )
        return True

    # Documents --------------------------------------------------------------------------------------------

    def _attach(
        self, requisition: Any, kind: str, title: str, number: str, *, lines: Any = None, receipt_id: int | None = None
    ) -> int:
        """File a sample document on the requisition and return its id."""
        from django.utils import timezone

        from core.labs.features.procurement.public import UploadRequisitionDocumentInput, upload_requisition_document

        today = timezone.localdate()
        content = render(
            title=title,
            number=number,
            issued_by=self.spec.get("source") or self.spec["supplier"],
            issued_on=today,
            lines=lines or [(line["what"], line["qty"], Decimal(line["price"])) for line in self.spec["lines"]],
            currency=CURRENCY,
        )
        actor = (
            self.storekeeper
            if kind in ("delivery_note", "goods_receipt")
            else self.finance
            if kind == "invoice"
            else self.owner
        )
        return upload_requisition_document(
            UploadRequisitionDocumentInput(
                requisition_id=requisition.pk,
                document_type=kind,
                filename=f"{number}.pdf",
                content_type="application/pdf",
                file=BytesIO(content),
                reference_number=number,
                document_date=today,
                receipt_id=receipt_id,
            ),
            actor=actor,
        ).pk
