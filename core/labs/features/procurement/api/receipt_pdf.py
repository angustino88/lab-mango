"""Printable goods-receipt record (biên bản giao nhận) for signature by the delivering and receiving parties.

The PDF is a presentation of one goods receipt, rendered on demand from the stored data (never stored itself).
Every page carries the receipt's record fingerprint (SHA-256 of the printed content), so a signed scan uploaded
back to the receipt can be matched to exactly the data that was signed. Text is bilingual (Vietnamese / English);
DejaVu Sans is bundled because the built-in PDF fonts have no Vietnamese glyphs.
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


def render_goods_receipt_pdf(*, receipt: Any, fingerprint: str, signed_count: int, generated_by: Any) -> bytes:
    """Render the receipt (with prefetched ``lines`` and ``documents``) as an A4 PDF; returns the bytes."""
    _register_fonts()
    purchase = receipt.purchase
    buffer = BytesIO()
    generated_at = timezone.localtime()

    def _decorate(canvas, doc):
        canvas.saveState()
        canvas.setFont(_FONT, 6.5)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(
            15 * mm, 10 * mm, f"{receipt.receipt_number} · Mã xác thực / Record fingerprint (SHA-256): {fingerprint}"
        )
        canvas.drawRightString(A4[0] - 15 * mm, 6.5 * mm, f"Trang / Page {doc.page}")
        canvas.drawString(
            15 * mm,
            6.5 * mm,
            f"Xuất lúc / Generated {generated_at:%d/%m/%Y %H:%M} bởi / by {_user(generated_by)} · Lab Mango",
        )
        if receipt.voided_at is not None:
            canvas.setFont(_FONT_BOLD, 60)
            canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.18))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "ĐÃ HỦY / VOIDED")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=f"{receipt.receipt_number} – Biên bản giao nhận hàng hóa",
        author="Lab Mango",
        subject=f"Purchase {purchase.pk} goods receipt",
        creator="Lab Mango procurement",
    )
    story: list[Any] = [
        Paragraph("BIÊN BẢN GIAO NHẬN HÀNG HÓA / THIẾT BỊ", _TITLE),
        Paragraph("GOODS / EQUIPMENT RECEIPT RECORD", _SUBTITLE),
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
            _label("Nhà cung cấp", "Supplier"),
            _p(purchase.supplier),
            _label("Số đơn hàng (PO)", "PO number"),
            _p(purchase.purchase_order_number or f"#{purchase.pk}"),
        ],
        [
            _label("Ngày đặt hàng", "Order date"),
            _p(purchase.purchase_date.strftime("%d/%m/%Y")),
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
        item = line.purchase_item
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
            "Hai bên xác nhận số lượng và tình trạng hàng hóa như trên. Biên bản được lập thành các bản có giá trị "
            "như nhau; bản có chữ ký được lưu lại vào hệ thống. / Both parties confirm the quantities and condition "
            "above. The signed copy is uploaded back to this receipt in Lab Mango.",
            _BASE,
        ),
        Spacer(1, 4 * mm),
    ]
    signature = Table(
        [
            [
                Paragraph(
                    "<b>ĐẠI DIỆN BÊN GIAO</b><br/><font size=7>Delivering party (supplier / carrier)</font>", _CENTER
                ),
                Paragraph("<b>ĐẠI DIỆN BÊN NHẬN</b><br/><font size=7>Receiving party</font>", _CENTER),
                Paragraph("<b>NGƯỜI KIỂM TRA / PHÒNG LAB</b><br/><font size=7>Inspected by / Lab</font>", _CENTER),
            ],
            [_p("(Ký, ghi rõ họ tên, ngày / Signature, full name, date)", _SMALL_CENTER)] * 3,
            ["", "", ""],
        ],
        colWidths=[60 * mm] * 3,
        rowHeights=[None, None, 28 * mm],
    )
    signature.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(KeepTogether([signature]))
    if signed_count:
        story.append(_p(f"Đã có {signed_count} bản ký được lưu / {signed_count} signed copy(ies) on file.", _SMALL))

    doc.build(story, onFirstPage=_decorate, onLaterPages=_decorate)
    return buffer.getvalue()


__all__ = ["render_goods_receipt_pdf"]
