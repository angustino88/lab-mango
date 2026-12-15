"""Printable procurement records exchanged with the company and signed by the parties.

* Requisition form (phiếu đề nghị mua hàng): what the lab sends to the company's procurement.
* Goods-receipt record (biên bản giao nhận): what the lab, the delivering party and the company's procurement sign
  when goods arrive; the company uses it to match its PO and invoice before paying the vendor.

PDFs are rendered on demand from stored data (never stored). Every page carries a fingerprint (SHA-256 of the
printed content), so a signed scan uploaded back can be matched to exactly the data that was signed. Text is
bilingual (Vietnamese / English); DejaVu Sans is bundled because the built-in PDF fonts have no Vietnamese glyphs.
"""

from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.labs.features.procurement import public

_FONT_DIR = Path(__file__).resolve().parent / "fonts"
_FONT, _FONT_BOLD = "LabMangoSans", "LabMangoSans-Bold"


def _register_fonts() -> None:
    if _FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(_FONT, str(_FONT_DIR / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(_FONT_DIR / "DejaVuSans-Bold.ttf")))
        pdfmetrics.registerFontFamily(_FONT, normal=_FONT, bold=_FONT_BOLD, italic=_FONT, boldItalic=_FONT_BOLD)


_BASE = ParagraphStyle("base", fontName=_FONT, fontSize=8.5, leading=11)
_SMALL = ParagraphStyle("small", parent=_BASE, fontSize=7, leading=9, textColor=colors.HexColor("#555555"))
_TITLE = ParagraphStyle("title", parent=_BASE, fontName=_FONT_BOLD, fontSize=14, leading=18, alignment=TA_CENTER)
_SUBTITLE = ParagraphStyle(
    "subtitle", parent=_BASE, fontSize=9, alignment=TA_CENTER, textColor=colors.HexColor("#444444")
)
_HEADING = ParagraphStyle("heading", parent=_BASE, fontName=_FONT_BOLD, fontSize=9.5, spaceBefore=8, spaceAfter=4)
_CELL = ParagraphStyle("cell", parent=_BASE, fontSize=7.5, leading=9.5)
_CELL_BOLD = ParagraphStyle("cellbold", parent=_CELL, fontName=_FONT_BOLD)
_CENTER = ParagraphStyle("center", parent=_BASE, alignment=TA_CENTER)
_SMALL_CENTER = ParagraphStyle("smallcenter", parent=_SMALL, alignment=TA_CENTER)

_DISCREPANCY_LABELS = {
    "none": "Đúng như đặt hàng / As ordered",
    "substitute": "Hàng thay thế / Substitute",
    "spec_mismatch": "Sai thông số / Specification differs",
    "damaged": "Hư hỏng / Damaged",
    "wrong_item": "Sai hàng / Wrong item",
    "over_delivery": "Giao thừa / Over-delivery",
    "other": "Sai lệch khác / Other deviation",
}
_GRID = TableStyle(
    [
        ("FONTNAME", (0, 0), (-1, -1), _FONT),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEEEEE")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
)


def _p(text: Any, style: ParagraphStyle = _CELL) -> Paragraph:
    return Paragraph(escape("" if text is None else str(text)).replace("\n", "<br/>"), style)


def _label(vi: str, en: str) -> Paragraph:
    return Paragraph(f"<b>{escape(vi)}</b><br/><font size=6.5 color='#666666'>{escape(en)}</font>", _CELL)


def _user(user: Any) -> str:
    if user is None:
        return "—"
    return getattr(user, "display_name", "") or user.get_username()


def _when(value: Any) -> str:
    return timezone.localtime(value).strftime("%d/%m/%Y %H:%M") if value else "—"


_COUNTERPARTY_VI = {
    "Vendor": "Nhà cung cấp",
    "Donor": "Bên tài trợ",
    "Source unit": "Đơn vị chuyển giao",
    "Lender": "Bên cho mượn / cho thuê",
}
_CHANNEL_VI = {
    "company_procurement": "Công ty mua / Company procurement",
    "direct_purchase": "Lab tự mua / Direct purchase",
    "donation": "Tài trợ / Donation",
    "internal_transfer": "Điều chuyển nội bộ / Internal transfer",
    "loan": "Mượn / thuê · Loan / rental",
}


def _channel_reference_cells(requisition: Any, policy: Any) -> list[Paragraph]:
    if policy.uses_company_references:
        return [_label("Số tham chiếu công ty", "Company request no."), _p(requisition.company_request_number or "—")]
    if policy.requires_return_date:
        when = requisition.loan_return_date.strftime("%d/%m/%Y") if requisition.loan_return_date else "—"
        return [_label("Ngày phải trả", "Return by"), _p(when)]
    return [_label("Kênh nguồn hàng", "Sourcing channel"), _p(_CHANNEL_VI.get(policy.channel, policy.label))]


_SIGN_HINT = "(Ký, ghi rõ họ tên, ngày / Signature, full name, date)"


def _signature_table(parties: list[tuple[str, str]]) -> KeepTogether:
    width = 180 * mm / len(parties)
    table = Table(
        [
            [Paragraph(f"<b>{escape(vi)}</b><br/><font size=7>{escape(en)}</font>", _CENTER) for vi, en in parties],
            [_p(_SIGN_HINT, _SMALL_CENTER) for _ in parties],
            ["" for _ in parties],
        ],
        colWidths=[width] * len(parties),
        rowHeights=[None, None, 26 * mm],
    )
    table.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return KeepTogether([table])


def _page_decorator(*, code: str, fingerprint: str, generated_by: Any, watermark: str | None):
    generated_at = timezone.localtime()

    def _decorate(canvas, doc):
        canvas.saveState()
        canvas.setFont(_FONT, 6.5)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(15 * mm, 10 * mm, f"{code} · Mã xác thực / Record fingerprint (SHA-256): {fingerprint}")
        canvas.drawRightString(A4[0] - 15 * mm, 6.5 * mm, f"Trang / Page {doc.page}")
        canvas.drawString(
            15 * mm,
            6.5 * mm,
            f"Xuất lúc / Generated {generated_at:%d/%m/%Y %H:%M} bởi / by {_user(generated_by)} · Lab Mango",
        )
        if watermark:
            canvas.setFont(_FONT_BOLD, 54)
            canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.16))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, watermark)
        canvas.restoreState()

    return _decorate


def _document(buffer: BytesIO, *, title: str, subject: str) -> SimpleDocTemplate:
    return SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=title,
        author="Lab Mango",
        subject=subject,
        creator="Lab Mango procurement",
    )


def request_number(requisition: Any) -> str:
    """Requisition number (``RQN-000042``). Not part of any record fingerprint."""
    return requisition.requisition_number


def render_goods_receipt_pdf(*, receipt: Any, fingerprint: str, signed_count: int, generated_by: Any) -> bytes:
    """Render the receipt (with prefetched ``lines`` and ``documents``) as an A4 PDF; returns the bytes."""
    _register_fonts()
    requisition = receipt.requisition
    policy = public.channel_policy(requisition.sourcing_channel)
    buffer = BytesIO()
    _decorate = _page_decorator(
        code=receipt.receipt_number,
        fingerprint=fingerprint,
        generated_by=generated_by,
        watermark="ĐÃ HỦY / VOIDED" if receipt.voided_at is not None else None,
    )
    doc = _document(
        buffer,
        title=f"{receipt.receipt_number} – Biên bản giao nhận hàng hóa",
        subject=f"Requisition {requisition.pk} goods receipt",
    )
    story: list[Any] = [
        Paragraph("BIÊN BẢN GIAO NHẬN HÀNG HÓA / THIẾT BỊ", _TITLE),
        Paragraph(f"GOODS / EQUIPMENT RECEIPT RECORD · {_CHANNEL_VI.get(policy.channel, policy.label)}", _SUBTITLE),
        Spacer(1, 2 * mm),
        Paragraph(f"Số / No.: <b>{escape(receipt.receipt_number)}</b>", _CENTER),
        Spacer(1, 4 * mm),
    ]
    if receipt.voided_at is not None:
        story.append(
            _p(
                f"BIÊN BẢN NÀY ĐÃ BỊ HỦY / THIS RECORD WAS VOIDED on {_when(receipt.voided_at)} "
                f"by {_user(receipt.voided_by)}: {receipt.void_reason}",
                _CELL_BOLD,
            )
        )

    info = [
        [
            _label(_COUNTERPARTY_VI.get(policy.counterparty_label, "Đối tác"), policy.counterparty_label),
            _p(requisition.supplier or "—"),
            _label("Số đề nghị (Lab / công ty)", "Request no. (lab / company)"),
            _p(f"{request_number(requisition)} / {requisition.company_request_number or '—'}"),
        ],
        [
            (
                _label("Số PO của công ty", "Company PO number")
                if policy.uses_company_references
                else _label("Số PO / hợp đồng", "PO / agreement no.")
            ),
            _p(requisition.purchase_order_number or "—"),
            _label("", ""),
            _p(""),
        ],
        [
            _label("Ngày đề nghị", "Request date"),
            _p(requisition.request_date.strftime("%d/%m/%Y")),
            _label("Thời điểm nhận", "Received at"),
            _p(_when(receipt.received_at)),
        ],
        [
            _label("Số phiếu giao hàng", "Delivery note no."),
            _p(receipt.delivery_note_number or "—"),
            _label("Đơn vị vận chuyển", "Carrier"),
            _p(receipt.carrier or "—"),
        ],
        [
            _label("Người nhận hàng", "Received by"),
            _p(receipt.received_by_name or _user(receipt.recorded_by)),
            _label("Người lập phiếu", "Recorded by"),
            _p(f"{_user(receipt.recorded_by)} · {_when(receipt.recorded_at)}"),
        ],
    ]
    info_table = Table(info, colWidths=[30 * mm, 60 * mm, 30 * mm, 60 * mm])
    info_table.setStyle(TableStyle([*_GRID.getCommands(), ("BACKGROUND", (0, 0), (-1, 0), colors.white)]))
    story += [Paragraph("1. Thông tin chung / General information", _HEADING), info_table]

    header = [
        _label("#", "#"),
        _label("Hàng theo đơn đặt", "Item as ordered"),
        _label("SL đặt", "Ordered"),
        _label("SL đạt", "Accepted"),
        _label("SL loại", "Rejected"),
        _label("Số serial", "Serial numbers"),
        _label("Tình trạng / sai lệch", "Condition / deviation"),
    ]
    rows: list[list[Any]] = [header]
    deviations = 0
    for index, line in enumerate(sorted(receipt.lines.all(), key=lambda row: row.pk), start=1):
        item = line.requisition_item
        deviation = [_DISCREPANCY_LABELS.get(line.discrepancy, line.discrepancy)]
        if line.discrepancy != "none":
            deviations += 1
        if line.received_description:
            deviation.append(f"Thực nhận / Actual: {line.received_description}")
        if line.condition_notes:
            deviation.append(line.condition_notes)
        rows.append(
            [
                _p(index),
                _p(item.description),
                _p(f"{item.quantity} {item.unit or ''}".strip()),
                _p(line.quantity_accepted, _CELL_BOLD),
                _p(line.quantity_rejected),
                _p(", ".join(line.serial_numbers or []) or "—"),
                _p("\n".join(deviation), _CELL_BOLD if line.discrepancy != "none" else _CELL),
            ]
        )
    lines_table = Table(rows, colWidths=[7 * mm, 45 * mm, 15 * mm, 14 * mm, 14 * mm, 38 * mm, 47 * mm], repeatRows=1)
    lines_table.setStyle(_GRID)
    story += [Paragraph("2. Hàng hóa giao nhận / Goods delivered", _HEADING), lines_table]
    if deviations:
        story.append(Spacer(1, 2 * mm))
        story.append(
            _p(
                f"Có {deviations} dòng sai lệch so với đơn đặt hàng; hàng bị loại sẽ được trả lại nhà cung cấp. "
                f"/ {deviations} line(s) deviate from the order; rejected goods are returned to the supplier.",
                _CELL_BOLD,
            )
        )

    documents = sorted(
        (doc for doc in receipt.documents.all() if doc.uploaded_at <= receipt.recorded_at), key=lambda doc: doc.pk
    )
    doc_rows: list[list[Any]] = [
        [
            _label("Loại chứng từ", "Document type"),
            _label("Tệp / Số", "File / number"),
            _label("SHA-256", "Fingerprint"),
        ]
    ]
    for document in documents:
        doc_rows.append(
            [
                _p(document.get_document_type_display()),
                _p(
                    f"{document.original_filename}"
                    + (f" · {document.reference_number}" if document.reference_number else "")
                ),
                _p(document.sha256, _SMALL),
            ]
        )
    doc_table = Table(doc_rows, colWidths=[40 * mm, 65 * mm, 75 * mm], repeatRows=1)
    doc_table.setStyle(_GRID)
    story += [Paragraph("3. Chứng từ kèm theo / Supporting documents", _HEADING), doc_table]

    if receipt.notes:
        story += [Paragraph("4. Ghi chú / Notes", _HEADING), _p(receipt.notes, _BASE)]

    story += [
        Spacer(1, 4 * mm),
        _p(
            "Các bên xác nhận số lượng và tình trạng hàng hóa như trên. Bản có chữ ký được lưu vào Lab Mango và gửi "
            "phòng mua hàng công ty để đối chiếu với đơn đặt hàng và hóa đơn. / The parties confirm the quantities and "
            "condition above. The signed copy is stored in Lab Mango and sent to company procurement to match the PO "
            "and invoice.",
            _BASE,
        ),
        Spacer(1, 4 * mm),
    ]
    story.append(_signature_table(list(policy.receipt_signatures)))
    if signed_count:
        story.append(_p(f"Đã có {signed_count} bản ký được lưu / {signed_count} signed copy(ies) on file.", _SMALL))

    doc.build(story, onFirstPage=_decorate, onLaterPages=_decorate)
    return buffer.getvalue()


_PRIORITY_COLOURS = {"urgent": "#B42318", "high": "#B54708"}


def render_requisition_pdf(*, requisition: Any, items: list[Any], fingerprint: str, generated_by: Any) -> bytes:
    """Requisition form the lab sends to company procurement; lines carry purpose and estimated price."""
    _register_fonts()
    policy = public.channel_policy(requisition.sourcing_channel)
    buffer = BytesIO()
    code = request_number(requisition)
    status = requisition.status
    watermark = {"draft": "BẢN NHÁP / DRAFT", "cancelled": "ĐÃ HỦY / CANCELLED"}.get(status)
    doc = _document(buffer, title=f"{code} – Phiếu đề nghị mua hàng", subject=f"Requisition {requisition.pk}")
    requester = getattr(requisition, "creator", None)
    story: list[Any] = [
        Paragraph(policy.request_title[0], _TITLE),
        Paragraph(f"{policy.request_title[1]} · {_CHANNEL_VI.get(policy.channel, policy.label)}", _SUBTITLE),
        Spacer(1, 2 * mm),
        Paragraph(f"Số / No.: <b>{escape(code)}</b>", _CENTER),
        Spacer(1, 4 * mm),
    ]
    info = Table(
        [
            [
                _label("Người đề nghị", "Requested by"),
                _p(_user(requester)),
                _label("Ngày đề nghị", "Request date"),
                _p(requisition.request_date.strftime("%d/%m/%Y")),
            ],
            [
                _label("Ngày cần hàng", "Needed by"),
                _p(requisition.needed_by_date.strftime("%d/%m/%Y") if requisition.needed_by_date else "—"),
                _label(_COUNTERPARTY_VI.get(policy.counterparty_label, "Đối tác"), policy.counterparty_label),
                _p(requisition.supplier or "—"),
            ],
            [
                *_channel_reference_cells(requisition, policy),
                _label("Tiền tệ", "Currency"),
                _p(requisition.currency),
            ],
        ],
        colWidths=[32 * mm, 58 * mm, 32 * mm, 58 * mm],
    )
    info.setStyle(TableStyle([*_GRID.getCommands(), ("BACKGROUND", (0, 0), (-1, 0), colors.white)]))
    story += [Paragraph("1. Thông tin đề nghị / Request details", _HEADING), info]

    rows: list[list[Any]] = [
        [
            _label("#", "#"),
            _label("Hàng hóa / thiết bị", "Item"),
            _label("Mục đích sử dụng", "Purpose"),
            _label("Ưu tiên", "Priority"),
            _label("SL", "Qty"),
            _label("Đơn giá dự kiến", "Est. unit price"),
            _label("Thành tiền dự kiến", "Est. amount"),
        ]
    ]
    total = 0
    for index, item in enumerate(items, start=1):
        line_value = item.quantity * item.unit_price
        total += line_value
        priority = item.priority.name if item.priority_id else "—"
        colour = _PRIORITY_COLOURS.get(item.priority.code if item.priority_id else "", "#000000")
        rows.append(
            [
                _p(index),
                _p(item.description + (f"\n{item.notes}" if item.notes else "")),
                _p(item.purpose or "—"),
                Paragraph(f"<font color='{colour}'>{escape(priority)}</font>", _CELL),
                _p(f"{item.quantity} {item.unit or ''}".strip()),
                _p("Chưa rõ / TBD" if item.unit_price == 0 else f"{item.unit_price:,.2f}"),
                _p("—" if item.unit_price == 0 else f"{line_value:,.2f}"),
            ]
        )
    rows.append(
        [
            "",
            _p("Tổng dự kiến / Estimated total", _CELL_BOLD),
            "",
            "",
            "",
            "",
            _p(f"{total:,.2f} {requisition.currency}", _CELL_BOLD),
        ]
    )
    table = Table(rows, colWidths=[7 * mm, 46 * mm, 44 * mm, 16 * mm, 15 * mm, 25 * mm, 27 * mm], repeatRows=1)
    table.setStyle(TableStyle([*_GRID.getCommands(), ("SPAN", (1, -1), (5, -1))]))
    story += [Paragraph("2. Danh mục đề nghị mua / Requested items", _HEADING), table]
    if any(item.unit_price == 0 for item in items):
        story.append(
            _p(
                'Đơn giá "Chưa rõ": phòng mua hàng công ty báo giá. / "TBD" prices are quoted by company procurement.',
                _SMALL,
            )
        )
    approval = public.approval_state(requisition)
    approval_text = str(approval.status).replace("_", " ").capitalize()
    if approval.latest and approval.latest.decided_at:
        decision = approval.latest
        approval_text += f" · {_user(decision.decided_by)} · {decision.decided_at:%Y-%m-%d %H:%M %Z}"
    story += [
        Spacer(1, 3 * mm),
        _p(f"Phiên bản / Version {requisition.version} · Phê duyệt / Approval · {approval_text}", _SMALL),
    ]
    if requisition.notes:
        story += [Paragraph("3. Ghi chú / Notes", _HEADING), _p(requisition.notes, _BASE)]
    story += [
        Spacer(1, 6 * mm),
        _signature_table(list(policy.request_signatures)),
    ]
    doc.build(
        story,
        onFirstPage=_page_decorator(
            code=code, fingerprint=fingerprint, generated_by=generated_by, watermark=watermark
        ),
        onLaterPages=_page_decorator(
            code=code, fingerprint=fingerprint, generated_by=generated_by, watermark=watermark
        ),
    )
    return buffer.getvalue()


__all__ = ["render_goods_receipt_pdf", "render_requisition_pdf", "request_number"]
