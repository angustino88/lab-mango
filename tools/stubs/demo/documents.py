"""The PDFs attached to demo requisitions: quotations, orders, delivery notes and so on. Every page says it is a
sample, and the companies on it are invented."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from io import BytesIO

SAMPLE_NOTE = "Sample document for the Lab Mango demo. Not a real business record."

Line = tuple[str, int, Decimal]  # what, how many, unit price


def render(
    *, title: str, number: str, issued_by: str, issued_on: date, lines: Sequence[Line], currency: str, note: str = ""
) -> bytes:
    """One A4 page: a heading, the parties, a table of lines with a total, and the sample note."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen.canvas import Canvas

    buffer = BytesIO()
    page = Canvas(buffer, pagesize=A4, invariant=1)
    page.setTitle(f"{title} {number}")
    width, height = A4
    left, right, y = 56, width - 56, height - 72

    page.setFont("Helvetica-Bold", 18)
    page.drawString(left, y, title)
    page.setFont("Helvetica", 10)
    page.drawRightString(right, y, issued_by)
    for label, value in (("Number", number), ("Date", issued_on.isoformat()), ("To", "Lab Mango demo laboratory")):
        y -= 18 if label != "Number" else 30
        page.drawString(left, y, f"{label}:")
        page.drawString(left + 60, y, value)

    y -= 34
    page.setFont("Helvetica-Bold", 10)
    page.drawString(left, y, "Item")
    for x, text in ((right - 170, "Quantity"), (right - 85, "Unit price"), (right, f"Total {currency}")):
        page.drawRightString(x, y, text)
    page.line(left, y - 6, right, y - 6)
    page.setFont("Helvetica", 10)
    for what, quantity, price in lines:
        y -= 22
        page.drawString(left, y, what[:58])
        for x, text in (
            (right - 170, str(quantity)),
            (right - 85, f"{price:,.2f}"),
            (right, f"{price * quantity:,.2f}"),
        ):
            page.drawRightString(x, y, text)
    y -= 14
    page.line(left, y, right, y)
    page.setFont("Helvetica-Bold", 10)
    page.drawRightString(right, y - 16, f"{sum((price * quantity for _, quantity, price in lines), Decimal(0)):,.2f}")
    page.setFont("Helvetica", 10)
    if note:
        page.drawString(left, y - 48, note[:100])
    page.setFont("Helvetica-Oblique", 9)
    page.drawCentredString(width / 2, 48, SAMPLE_NOTE)
    page.showPage()
    page.save()
    return buffer.getvalue()
