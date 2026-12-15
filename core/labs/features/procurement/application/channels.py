"""Sourcing channels: how goods reach the lab, and the rules that differ per channel.

Everything after the commitment step is shared by every channel: goods receipts (GRN), deviations, evidence
documents, voids, price revisions, resource allocation and the hash-chained audit trail. A channel only decides

* which status transitions exist before goods can be received (``transitions``),
* which document must be attached before the commitment step (``commit_evidence``),
* which extra facts the commitment needs (a loan's return date),
* the words shown for each status and action, and who signs the printed records.

Adding a channel means adding a ``SourcingChannel`` value and one ``ChannelPolicy`` entry here; there is no
"force" path that skips a channel's evidence.
"""

from dataclasses import dataclass

from core.labs.models import RequisitionDocumentType, RequisitionStatus, SourcingChannel

_D, _S, _O, _R, _C, _RET = (
    RequisitionStatus.DRAFT,
    RequisitionStatus.SUBMITTED,
    RequisitionStatus.ORDERED,
    RequisitionStatus.RECEIVED,
    RequisitionStatus.CANCELLED,
    RequisitionStatus.RETURNED,
)


@dataclass(frozen=True)
class ChannelPolicy:
    channel: str
    label: str
    # status -> statuses a user may request; RECEIVED is reached only through goods receipts.
    transitions: dict[str, frozenset[str]]
    # Statuses in which goods receipts may be recorded.
    receivable: frozenset[str]
    # The status that commits the request (lines locked, ready to receive) and the evidence it needs.
    commit_status: str
    commit_evidence: frozenset[str]
    status_labels: dict[str, str]
    action_labels: dict[str, str]
    # Name of the counterparty stored in ``Requisition.supplier`` (vendor, donor, source unit, lender).
    counterparty_label: str
    # Signature blocks (Vietnamese, English) of the printed request form and goods-receipt record.
    request_signatures: tuple[tuple[str, str], ...]
    receipt_signatures: tuple[tuple[str, str], ...]
    request_title: tuple[str, str]
    requires_return_date: bool = False
    uses_company_references: bool = False
    # Loans end by handing the equipment back (``record_loan_return``); the status becomes ``returned``.
    is_returnable: bool = False


_RECEIVER = ("ĐẠI DIỆN BÊN NHẬN (LAB)", "Receiving party (lab)")
_INSPECTOR = ("NGƯỜI KIỂM TRA", "Inspected by")
_REQUESTER = ("NGƯỜI ĐỀ NGHỊ", "Requested by")
_LAB_MANAGER = ("TRƯỞNG PHÒNG LAB (DUYỆT)", "Lab manager (approval)")
_COMMON_STATUS: dict[str, str] = {_D: "Draft", _R: "Received", _C: "Cancelled"}

POLICIES: dict[str, ChannelPolicy] = {
    SourcingChannel.COMPANY_PROCUREMENT: ChannelPolicy(
        channel=SourcingChannel.COMPANY_PROCUREMENT,
        label="Company procurement",
        transitions={
            _D: frozenset({_S, _C}),
            # The company may order it, return it to the lab for revision or reject it.
            _S: frozenset({_O, _D, _C}),
            _O: frozenset({_C}),
            _R: frozenset(),
            _C: frozenset(),
        },
        # The company may deliver before reporting its PO.
        receivable=frozenset({_S, _O}),
        commit_status=_S,
        commit_evidence=frozenset(),
        status_labels={**_COMMON_STATUS, _S: "Sent to company", _O: "Ordered by company"},
        action_labels={_S: "Send to company", _O: "Ordered by company", _D: "Return to draft", _C: "Cancel"},
        counterparty_label="Vendor",
        request_signatures=(
            _REQUESTER,
            _LAB_MANAGER,
            ("PHÒNG MUA HÀNG (TIẾP NHẬN)", "Company procurement (received)"),
        ),
        receipt_signatures=(
            ("ĐẠI DIỆN BÊN GIAO", "Delivering party (vendor / carrier)"),
            ("PHÒNG MUA HÀNG CÔNG TY", "Company procurement"),
            _RECEIVER,
            _INSPECTOR,
        ),
        request_title=("PHIẾU ĐỀ NGHỊ MUA HÀNG", "PURCHASE REQUISITION"),
        uses_company_references=True,
    ),
    SourcingChannel.DIRECT_PURCHASE: ChannelPolicy(
        channel=SourcingChannel.DIRECT_PURCHASE,
        label="Direct purchase by the lab",
        transitions={_D: frozenset({_O, _C}), _O: frozenset({_C}), _R: frozenset(), _C: frozenset()},
        receivable=frozenset({_O}),
        commit_status=_O,
        commit_evidence=frozenset(
            {
                RequisitionDocumentType.QUOTATION,
                RequisitionDocumentType.PURCHASE_ORDER,
                RequisitionDocumentType.ORDER_CONFIRMATION,
                RequisitionDocumentType.CONTRACT,
            }
        ),
        status_labels={**_COMMON_STATUS, _O: "Ordered by lab"},
        action_labels={_O: "Place order", _C: "Cancel"},
        counterparty_label="Vendor",
        request_signatures=(_REQUESTER, _LAB_MANAGER, ("KẾ TOÁN / TẠM ỨNG", "Accounting / cash advance")),
        receipt_signatures=(
            ("ĐẠI DIỆN BÊN GIAO", "Delivering party (vendor / carrier)"),
            _RECEIVER,
            _INSPECTOR,
            _LAB_MANAGER,
        ),
        request_title=("PHIẾU ĐỀ NGHỊ MUA HÀNG (LAB TỰ MUA)", "DIRECT PURCHASE REQUISITION"),
    ),
    SourcingChannel.DONATION: ChannelPolicy(
        channel=SourcingChannel.DONATION,
        label="Donation / sponsorship",
        transitions={_D: frozenset({_O, _C}), _O: frozenset({_C}), _R: frozenset(), _C: frozenset()},
        receivable=frozenset({_O}),
        commit_status=_O,
        commit_evidence=frozenset({RequisitionDocumentType.DONATION_AGREEMENT, RequisitionDocumentType.CONTRACT}),
        status_labels={**_COMMON_STATUS, _O: "Donation accepted"},
        action_labels={_O: "Accept donation", _C: "Cancel"},
        counterparty_label="Donor",
        request_signatures=(_REQUESTER, _LAB_MANAGER, ("ĐẠI DIỆN BÊN TÀI TRỢ", "Donor representative")),
        receipt_signatures=(("ĐẠI DIỆN BÊN TÀI TRỢ", "Donor representative"), _RECEIVER, _INSPECTOR),
        request_title=("PHIẾU TIẾP NHẬN TÀI TRỢ", "DONATION INTAKE"),
    ),
    SourcingChannel.INTERNAL_TRANSFER: ChannelPolicy(
        channel=SourcingChannel.INTERNAL_TRANSFER,
        label="Internal transfer",
        transitions={_D: frozenset({_O, _C}), _O: frozenset({_C}), _R: frozenset(), _C: frozenset()},
        receivable=frozenset({_O}),
        commit_status=_O,
        commit_evidence=frozenset({RequisitionDocumentType.TRANSFER_RECORD}),
        status_labels={**_COMMON_STATUS, _O: "Transfer approved"},
        action_labels={_O: "Approve transfer", _C: "Cancel"},
        counterparty_label="Source unit",
        request_signatures=(_REQUESTER, _LAB_MANAGER, ("ĐƠN VỊ CHUYỂN GIAO", "Transferring unit")),
        receipt_signatures=(("ĐƠN VỊ CHUYỂN GIAO", "Transferring unit"), _RECEIVER, _INSPECTOR),
        request_title=("PHIẾU ĐỀ NGHỊ ĐIỀU CHUYỂN THIẾT BỊ", "INTERNAL TRANSFER REQUEST"),
    ),
    SourcingChannel.LOAN: ChannelPolicy(
        channel=SourcingChannel.LOAN,
        label="Loan / rental",
        transitions={
            _D: frozenset({_O, _C}),
            _O: frozenset({_C}),
            _R: frozenset(),
            _C: frozenset(),
            _RET: frozenset(),
        },
        receivable=frozenset({_O}),
        commit_status=_O,
        commit_evidence=frozenset({RequisitionDocumentType.LOAN_AGREEMENT, RequisitionDocumentType.CONTRACT}),
        status_labels={**_COMMON_STATUS, _O: "Loan agreed", _RET: "Returned to lender"},
        action_labels={_O: "Confirm loan", _C: "Cancel"},
        counterparty_label="Lender",
        request_signatures=(_REQUESTER, _LAB_MANAGER, ("ĐẠI DIỆN BÊN CHO MƯỢN", "Lender representative")),
        receipt_signatures=(("ĐẠI DIỆN BÊN CHO MƯỢN", "Lender representative"), _RECEIVER, _INSPECTOR),
        request_title=("PHIẾU ĐỀ NGHỊ MƯỢN / THUÊ THIẾT BỊ", "LOAN / RENTAL REQUEST"),
        requires_return_date=True,
        is_returnable=True,
    ),
}


def channel_policy(channel: str) -> ChannelPolicy:
    """Policy of a stored channel; unknown values fall back to company procurement (the historic flow)."""
    return POLICIES.get(channel, POLICIES[SourcingChannel.COMPANY_PROCUREMENT])


def allowed_transitions(channel: str, status: str) -> frozenset[str]:
    return channel_policy(channel).transitions.get(status, frozenset())


__all__ = ["POLICIES", "ChannelPolicy", "allowed_transitions", "channel_policy"]
