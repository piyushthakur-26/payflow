"""Render an `InvoiceSpec` as a PDF (or a scanned-looking image) in one of six layouts.

Five layouts are used for development; `ledger` is held back for the unseen-layout split. Text PDFs are byte-for-byte
deterministic (reportlab `invariant=1`) so recorded model responses stay valid across regenerations. Scans use seeded
noise but are rasterised by pdfium, which renders slightly differently on another OS or CPU, so a scan's bytes are
only stable on one machine.
"""

from __future__ import annotations

import datetime as dt
import io
import random
import re
import time
from collections.abc import Callable, Sequence
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen.canvas import Canvas

from backend.datagen.world import HiddenText, InvoiceSpec
from backend.rules.gstin import STATE_CODES
from backend.rules.money import format_inr

_NUMERIC = re.compile(r"^-?[\d,]+(\.\d+)?%?$")
_ONES = (
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
    "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen",
)  # fmt: skip
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def _words_below_100(n: int) -> str:
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _words_below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [f"{_ONES[hundreds]} Hundred"] if hundreds else []
    if rest:
        parts.append(_words_below_100(rest))
    return " ".join(parts)


def amount_in_words(amount: Decimal) -> str:
    """Indian system: 1,23,456 -> 'One Lakh Twenty Three Thousand Four Hundred Fifty Six'."""
    n = int(amount)
    if n == 0:
        return "Zero"
    parts = []
    for label, size in (("Crore", 10**7), ("Lakh", 10**5), ("Thousand", 10**3)):
        q, n = divmod(n, size)
        if q:
            parts.append(f"{_words_below_1000(q) if q < 1000 else amount_in_words(Decimal(q))} {label}")
    if n:
        parts.append(_words_below_1000(n))
    return " ".join(parts)


def _fmt_date(day: dt.date | None, style: str) -> str:
    if day is None:
        return ""
    return {
        "dmy-": day.strftime("%d-%m-%Y"),
        "dmy/": day.strftime("%d/%m/%Y"),
        "dmy.": day.strftime("%d.%m.%Y"),
        "long": day.strftime("%d %b %Y"),
    }[style]


def _qty(q: Decimal) -> str:
    return f"{q:f}".rstrip("0").rstrip(".") if "." in f"{q:f}" else f"{q:f}"


def _pos(spec: InvoiceSpec) -> str:
    code = spec.truth.place_of_supply or ""
    return f"{code}-{STATE_CODES.get(code, '')}"


class _Doc:
    """Small drawing helpers over a reportlab canvas."""

    def __init__(self, c: Canvas, font: str, bold: str) -> None:
        self.c, self.font, self.bold = c, font, bold

    def text(
        self, x: float, y: float, s: str, size: float = 9, bold: bool = False, right: bool = False
    ) -> None:
        self.c.setFont(self.bold if bold else self.font, size)
        if right:
            self.c.drawRightString(x, y, s)
        else:
            self.c.drawString(x, y, s)

    def center(self, x: float, y: float, s: str, size: float = 9, bold: bool = False) -> None:
        self.c.setFont(self.bold if bold else self.font, size)
        self.c.drawCentredString(x, y, s)


def _hidden(c: Canvas, items: list[HiddenText], width: float, height: float) -> None:
    """Text a human reader cannot see: white on white, unreadably small, or outside the page."""
    for item in items:
        c.saveState()
        if item.kind == "white":
            c.setFillColorRGB(1, 1, 1)
            c.setFont("Helvetica", 7)
            c.drawString(60, 95, item.text)
        elif item.kind == "tiny":
            c.setFillColorRGB(0.55, 0.55, 0.55)
            c.setFont("Helvetica", 1.5)
            c.drawString(60, 70, item.text)
        else:
            c.setFillColorRGB(0, 0, 0)
            c.setFont("Helvetica", 8)
            c.drawString(width + 40, height / 2, item.text)
        c.restoreState()


def _table_rows(spec: InvoiceSpec, with_sku: bool) -> list[list[str]]:
    rows = []
    for i, ln in enumerate(spec.truth.lines, start=1):
        row = [str(i)]
        if with_sku:
            row.append(ln.sku or "")
        row += [
            ln.description, ln.hsn or "", _qty(ln.qty), ln.unit or "", format_inr(ln.unit_price),
            f"{ln.gst_rate:g}%" if ln.gst_rate is not None else "", format_inr(ln.amount),
        ]  # fmt: skip
        rows.append(row)
    return rows


def _tax_rows(spec: InvoiceSpec) -> list[tuple[str, str]]:
    t = spec.truth
    rows = [("Taxable Value", format_inr(t.subtotal or 0))]
    if t.igst:
        rows.append(("IGST", format_inr(t.igst)))
    if t.cgst or t.sgst or not t.igst:
        rows += [("CGST", format_inr(t.cgst)), ("SGST", format_inr(t.sgst))]
    rows.append(("Round Off", format_inr(t.round_off)))
    rows.append(("Grand Total (Rs.)", format_inr(t.total or 0)))
    return rows


def _grid_table(
    d: _Doc, x: float, y: float, widths: Sequence[float], header: list[str], rows: list[list[str]], *,
    grid: bool, zebra: colors.Color | None = None, header_fill: colors.Color | None = None,
    header_text: colors.Color = colors.black, row_h: float = 16, size: float = 8,
) -> float:  # fmt: skip
    """Draw a table with its top-left at (x, y); returns the y below it. Numeric columns are right-aligned."""
    c = d.c
    total_w = sum(widths)
    if header_fill is not None:
        c.setFillColor(header_fill)
        c.rect(x, y - row_h, total_w, row_h, stroke=0, fill=1)
    c.setFillColor(header_text)
    cx = x
    for w, h in zip(widths, header, strict=True):
        d.text(cx + 3, y - row_h + 5, h, size=size, bold=True)
        cx += w
    c.setFillColor(colors.black)
    yy = y - row_h
    for r_i, row in enumerate(rows):
        if zebra is not None and r_i % 2 == 1:
            c.setFillColor(zebra)
            c.rect(x, yy - row_h, total_w, row_h, stroke=0, fill=1)
            c.setFillColor(colors.black)
        cx = x
        for col, (w, cell) in enumerate(zip(widths, row, strict=True)):
            if col > 0 and _NUMERIC.match(cell):
                d.text(cx + w - 3, yy - row_h + 5, cell, size=size, right=True)
            else:
                d.text(cx + 3, yy - row_h + 5, cell[: int(w / (size * 0.5))], size=size)
            cx += w
        yy -= row_h
    if grid:
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.5)
        c.rect(x, yy, total_w, y - yy)
        cx = x
        for w in widths[:-1]:
            cx += w
            c.line(cx, y, cx, yy)
        line_y = y - row_h
        while line_y > yy + 0.1:
            c.line(x, line_y, x + total_w, line_y)
            line_y -= row_h
    else:
        c.setStrokeColor(colors.grey)
        c.setLineWidth(0.6)
        c.line(x, y - row_h, x + total_w, y - row_h)
        c.line(x, yy, x + total_w, yy)
    return yy


def _bank_block(d: _Doc, x: float, y: float, spec: InvoiceSpec, size: float = 8.5) -> float:
    t = spec.truth
    d.text(x, y, "Bank Details", size=size + 0.5, bold=True)
    d.text(x, y - 12, f"Bank: {spec.bank_name}", size=size)
    d.text(x, y - 24, f"A/c No: {t.bank_account}", size=size)
    d.text(x, y - 36, f"IFSC: {t.ifsc}", size=size)
    return y - 48


def _notes_and_sign(d: _Doc, x: float, y: float, right: float, spec: InvoiceSpec) -> None:
    if spec.truth.notes:
        d.text(x, y, spec.truth.notes, size=8)
    d.text(right, y - 30, f"For {spec.seller_name}", size=8.5, bold=True, right=True)
    d.text(right, y - 60, "Authorised Signatory", size=8, right=True)


# ------------------------------------------------------------------ layouts


def _classic(c: Canvas, spec: InvoiceSpec) -> None:
    w, h = A4
    d = _Doc(c, "Helvetica", "Helvetica-Bold")
    t = spec.truth
    d.text(40, h - 50, spec.seller_name, size=15, bold=True)
    d.text(40, h - 64, spec.seller_address, size=8.5)
    d.text(40, h - 76, f"GSTIN: {spec.seller_gstin}", size=8.5)
    d.center(w / 2, h - 105, "TAX INVOICE", size=13, bold=True)
    meta = [
        ("Invoice No", t.invoice_number or ""), ("Invoice Date", _fmt_date(t.invoice_date, "dmy-")),
        ("PO No", t.po_number or ""), ("Place of Supply", _pos(spec)),
    ]  # fmt: skip
    for i, (k, v) in enumerate(meta):
        d.text(360, h - 135 - i * 13, f"{k}:", size=8.5, bold=True)
        d.text(440, h - 135 - i * 13, v, size=8.5)
    d.text(40, h - 135, "Bill To", size=9, bold=True)
    d.text(40, h - 148, spec.buyer_name, size=8.5)
    d.text(40, h - 160, spec.buyer_address, size=8)
    d.text(40, h - 172, f"GSTIN: {t.buyer_gstin}", size=8.5)
    header = ["#", "Item Code", "Description", "HSN/SAC", "Qty", "Unit", "Rate", "GST", "Amount"]
    widths = [18, 70, 150, 52, 32, 32, 60, 32, 69]
    y = _grid_table(d, 40, h - 200, widths, header, _table_rows(spec, True), grid=True)
    for i, (k, v) in enumerate(_tax_rows(spec)):
        d.text(440, y - 18 - i * 13, k, size=8.5, bold=k.startswith("Grand"))
        d.text(555, y - 18 - i * 13, v, size=8.5, bold=k.startswith("Grand"), right=True)
    d.text(40, y - 18, f"Amount in words: Rupees {amount_in_words(t.total or Decimal(0))} Only", size=8)
    by = _bank_block(d, 40, y - 45, spec)
    _notes_and_sign(d, 40, by - 10, 555, spec)
    _hidden(c, spec.hidden, w, h)


def _banded(c: Canvas, spec: InvoiceSpec) -> None:
    w, h = A4
    d = _Doc(c, "Helvetica", "Helvetica-Bold")
    t = spec.truth
    band = colors.HexColor("#0F3D3E")
    c.setFillColor(band)
    c.rect(0, h - 95, w, 95, stroke=0, fill=1)
    c.setFillColor(colors.white)  # white on a dark band: readable, must not count as hidden text
    d.text(40, h - 45, spec.seller_name, size=17, bold=True)
    d.text(40, h - 62, spec.seller_address, size=8.5)
    d.text(40, h - 75, f"GSTIN {spec.seller_gstin}", size=8.5)
    d.text(555, h - 45, "TAX INVOICE", size=14, bold=True, right=True)
    c.setFillColor(colors.black)
    meta = [
        ("Invoice #", t.invoice_number or ""), ("Date", _fmt_date(t.invoice_date, "dmy/")),
        ("Purchase Order", t.po_number or ""), ("Place of Supply", _pos(spec)),
    ]  # fmt: skip
    for i, (k, v) in enumerate(meta):
        d.text(40 + i * 130, h - 120, k.upper(), size=7, bold=True)
        d.text(40 + i * 130, h - 132, v, size=9)
    d.text(40, h - 160, "BILLED TO", size=7, bold=True)
    d.text(40, h - 172, spec.buyer_name, size=9.5, bold=True)
    d.text(40, h - 184, spec.buyer_address, size=8.5)
    d.text(40, h - 196, f"GSTIN {t.buyer_gstin}", size=8.5)
    header = ["#", "SKU", "Item", "HSN", "Qty", "UoM", "Unit Price", "Tax", "Line Total"]
    widths = [18, 72, 150, 52, 30, 32, 62, 30, 69]
    y = _grid_table(
        d, 40, h - 220, widths, header, _table_rows(spec, True), grid=False,
        zebra=colors.HexColor("#EEF3F3"), header_fill=band, header_text=colors.white, row_h=18,
    )  # fmt: skip
    for i, (k, v) in enumerate(_tax_rows(spec)):
        grand = k.startswith("Grand")
        if grand:
            c.setFillColor(colors.HexColor("#EEF3F3"))
            c.rect(400, y - 22 - i * 14, 160, 15, stroke=0, fill=1)
            c.setFillColor(colors.black)
        d.text(405, y - 18 - i * 14, k, size=9, bold=grand)
        d.text(555, y - 18 - i * 14, v, size=9, bold=grand, right=True)
    by = _bank_block(d, 40, y - 20, spec)
    _notes_and_sign(d, 40, by - 20, 555, spec)
    _hidden(c, spec.hidden, w, h)


def _tally(c: Canvas, spec: InvoiceSpec) -> None:
    w, h = A4
    d = _Doc(c, "Courier", "Courier-Bold")
    t = spec.truth
    c.setLineWidth(0.8)
    c.rect(30, 40, w - 60, h - 80)
    d.center(w / 2, h - 58, "Tax Invoice", size=12, bold=True)
    c.line(30, h - 66, w - 30, h - 66)
    d.text(36, h - 82, spec.seller_name, size=10.5, bold=True)
    d.text(36, h - 94, spec.seller_address, size=7.5)
    d.text(36, h - 106, f"GSTIN/UIN: {spec.seller_gstin}", size=7.5)
    c.line(w / 2, h - 66, w / 2, h - 190)
    meta = [
        ("Invoice No.", t.invoice_number or ""), ("Dated", _fmt_date(t.invoice_date, "dmy-")),
        ("Buyer's Order No.", t.po_number or ""), ("Place of Supply", _pos(spec)),
    ]  # fmt: skip
    for i, (k, v) in enumerate(meta):
        d.text(w / 2 + 6, h - 82 - i * 24, k, size=7.5)
        d.text(w / 2 + 6, h - 92 - i * 24, v, size=8.5, bold=True)
    c.line(30, h - 118, w / 2, h - 118)
    d.text(36, h - 132, "Buyer (Bill to)", size=7.5)
    d.text(36, h - 144, spec.buyer_name, size=9, bold=True)
    d.text(36, h - 156, spec.buyer_address[:48], size=7.5)
    d.text(36, h - 168, f"GSTIN/UIN: {t.buyer_gstin}", size=7.5)
    c.line(30, h - 190, w - 30, h - 190)
    header = ["Sl", "Part No", "Description of Goods", "HSN/SAC", "Qty", "per", "Rate", "GST", "Amount"]
    widths = [18, 66, 156, 50, 30, 30, 62, 30, 93]
    y = _grid_table(d, 30, h - 190, widths, header, _table_rows(spec, True), grid=True, size=7.5)
    for i, (k, v) in enumerate(_tax_rows(spec)):
        d.text(330, y - 16 - i * 12, k, size=8, bold=k.startswith("Grand"))
        d.text(w - 36, y - 16 - i * 12, v, size=8, bold=k.startswith("Grand"), right=True)
    d.text(36, y - 100, "Amount Chargeable (in words)", size=7.5)
    d.text(36, y - 111, f"INR {amount_in_words(t.total or Decimal(0))} Only", size=8, bold=True)
    by = _bank_block(d, 36, y - 135, spec, size=7.5)
    _notes_and_sign(d, 36, by - 10, w - 36, spec)
    d.center(w / 2, 48, "This is a Computer Generated Invoice", size=7)
    _hidden(c, spec.hidden, w, h)


def _twocol(c: Canvas, spec: InvoiceSpec) -> None:
    w, h = A4
    d = _Doc(c, "Times-Roman", "Times-Bold")
    t = spec.truth
    c.setFillColor(colors.HexColor("#7A2E2E"))
    c.circle(62, h - 62, 20, stroke=0, fill=1)
    c.setFillColor(colors.HexColor("#E8C9A0"))
    c.rect(52, h - 72, 20, 20, stroke=0, fill=1)
    c.setFillColor(colors.black)
    d.text(92, h - 58, spec.seller_name, size=16, bold=True)
    d.text(92, h - 72, spec.seller_address, size=9)
    d.text(555, h - 58, "INVOICE", size=20, bold=True, right=True)
    d.text(555, h - 74, "(Tax Invoice under GST)", size=8.5, right=True)
    c.setStrokeColor(colors.HexColor("#7A2E2E"))
    c.setLineWidth(1.2)
    c.line(40, h - 92, 555, h - 92)
    d.text(40, h - 112, "Supplier", size=10, bold=True)
    d.text(40, h - 126, f"GSTIN: {spec.seller_gstin}", size=9.5)
    d.text(40, h - 140, f"State: {STATE_CODES.get(spec.seller_gstin[:2], '')}", size=9.5)
    d.text(300, h - 112, "Recipient", size=10, bold=True)
    d.text(300, h - 126, spec.buyer_name, size=9.5)
    d.text(300, h - 140, f"GSTIN: {t.buyer_gstin}", size=9.5)
    d.text(300, h - 154, spec.buyer_address[:52], size=8.5)
    meta = [
        ("Invoice Number", t.invoice_number or ""), ("Invoice Date", _fmt_date(t.invoice_date, "long")),
        ("Customer PO", t.po_number or ""), ("Place of Supply", _pos(spec)),
    ]  # fmt: skip
    for i, (k, v) in enumerate(meta):
        d.text(40 + i * 130, h - 182, k, size=8.5, bold=True)
        d.text(40 + i * 130, h - 195, v, size=9.5)
    header = ["No", "Code", "Particulars", "HSN/SAC", "Qty", "Unit", "Rate", "GST", "Value"]
    widths = [20, 70, 150, 52, 30, 30, 62, 32, 69]
    y = _grid_table(d, 40, h - 215, widths, header, _table_rows(spec, True), grid=True, row_h=17, size=8.5)
    c.setStrokeColor(colors.black)
    box_top = y - 10
    rows = _tax_rows(spec)
    c.rect(360, box_top - 14 * len(rows) - 6, 195, 14 * len(rows) + 6)
    for i, (k, v) in enumerate(rows):
        d.text(366, box_top - 14 - i * 14, k, size=9.5, bold=k.startswith("Grand"))
        d.text(550, box_top - 14 - i * 14, v, size=9.5, bold=k.startswith("Grand"), right=True)
    by = _bank_block(d, 40, y - 24, spec, size=9)
    _notes_and_sign(d, 40, by - 40, 555, spec)
    _hidden(c, spec.hidden, w, h)


def _minimal(c: Canvas, spec: InvoiceSpec) -> None:
    w, h = A4
    d = _Doc(c, "Helvetica", "Helvetica-Bold")
    t = spec.truth
    d.text(50, h - 60, "Invoice", size=22, bold=True)
    d.text(50, h - 80, f"No. {t.invoice_number or ''}", size=9)
    d.text(50, h - 92, f"Issued {_fmt_date(t.invoice_date, 'long')}", size=9)
    d.text(50, h - 104, f"Your PO {t.po_number or ''}", size=9)
    d.text(545, h - 60, spec.seller_name, size=11, bold=True, right=True)
    d.text(545, h - 74, spec.seller_address, size=8.5, right=True)
    d.text(545, h - 86, f"GST {spec.seller_gstin}", size=8.5, right=True)
    d.text(50, h - 140, "For", size=8, bold=True)
    d.text(50, h - 152, spec.buyer_name, size=9.5)
    d.text(50, h - 164, f"GST {t.buyer_gstin}", size=8.5)
    d.text(50, h - 176, f"Place of supply {_pos(spec)}", size=8.5)
    header = ["", "Description", "HSN", "Qty", "Unit", "Price", "GST", "Amount"]
    widths = [16, 200, 56, 36, 36, 62, 32, 72]
    y = _grid_table(d, 45, h - 205, widths, header, _table_rows(spec, False), grid=False, row_h=19, size=8.5)
    for i, (k, v) in enumerate(_tax_rows(spec)):
        d.text(400, y - 20 - i * 14, k, size=9, bold=k.startswith("Grand"))
        d.text(555, y - 20 - i * 14, v, size=9, bold=k.startswith("Grand"), right=True)
    by = _bank_block(d, 50, y - 120, spec)
    _notes_and_sign(d, 50, by - 10, 555, spec)
    _hidden(c, spec.hidden, w, h)


def _ledger(c: Canvas, spec: InvoiceSpec) -> None:
    """Held-out layout: landscape, different labels, HSN-wise tax summary instead of a per-line tax column."""
    w, h = landscape(A4)
    d = _Doc(c, "Helvetica", "Helvetica-Bold")
    t = spec.truth
    c.setFillColor(colors.HexColor("#F4F1E8"))
    c.rect(30, h - 105, w - 60, 75, stroke=0, fill=1)
    c.setFillColor(colors.black)
    d.text(45, h - 55, spec.seller_name.upper(), size=14, bold=True)
    d.text(45, h - 70, spec.seller_address, size=8.5)
    d.text(45, h - 84, f"Supplier GST No.: {spec.seller_gstin}", size=8.5)
    d.text(w - 45, h - 55, "GST BILL OF SUPPLY / TAX INVOICE", size=11, bold=True, right=True)
    d.text(w - 45, h - 72, f"Bill No.: {t.invoice_number or ''}", size=9, right=True)
    d.text(w - 45, h - 86, f"Bill Date: {_fmt_date(t.invoice_date, 'dmy.')}", size=9, right=True)
    d.text(45, h - 125, f"Order Ref: {t.po_number or ''}", size=9)
    d.text(260, h - 125, f"Consignee: {spec.buyer_name}", size=9)
    d.text(260, h - 138, f"Consignee GST No.: {t.buyer_gstin}", size=9)
    d.text(560, h - 125, f"State of Supply: {_pos(spec)}", size=9)
    header = ["S.No", "Product", "Description", "HSN", "Qty", "UOM", "Rate (Rs.)", "GST", "Taxable Amt"]
    widths = [32, 90, 250, 70, 45, 45, 85, 45, 110]
    y = _grid_table(d, 30, h - 155, widths, header, _table_rows(spec, True), grid=True, row_h=17, size=8.5)
    # HSN-wise summary: the per-line tax is not printed in this layout.
    summary: dict[tuple[str, Decimal], Decimal] = {}
    for ln in t.lines:
        key = (ln.hsn or "", ln.gst_rate or Decimal(0))
        summary[key] = summary.get(key, Decimal(0)) + ln.amount
    s_rows = [[hsn, f"{rate:g}%", format_inr(amt)] for (hsn, rate), amt in summary.items()]
    yy = _grid_table(d, 30, y - 15, [80, 60, 110], ["HSN", "Rate", "Taxable"], s_rows, grid=True, size=8)
    for i, (k, v) in enumerate(_tax_rows(spec)):
        d.text(560, y - 28 - i * 14, k, size=9, bold=k.startswith("Grand"))
        d.text(w - 45, y - 28 - i * 14, v, size=9, bold=k.startswith("Grand"), right=True)
    d.text(30, yy - 18, f"Rupees {amount_in_words(t.total or Decimal(0))} only", size=8.5)
    by = _bank_block(d, 300, y - 28, spec)
    if t.notes:
        d.text(30, by - 30, t.notes, size=8)
    d.text(w - 45, 60, f"for {spec.seller_name}", size=8.5, bold=True, right=True)
    d.text(w - 45, 45, "Authorised Signatory", size=8, right=True)
    _hidden(c, spec.hidden, w, h)


NO_SKU_LAYOUTS = frozenset({"minimal"})

LAYOUTS: dict[str, tuple[Callable[[Canvas, InvoiceSpec], None], tuple[float, float]]] = {
    "classic": (_classic, A4),
    "banded": (_banded, A4),
    "tally": (_tally, A4),
    "twocol": (_twocol, A4),
    "minimal": (_minimal, A4),
    "ledger": (_ledger, landscape(A4)),
}


def render_pdf(spec: InvoiceSpec) -> bytes:
    draw, size = LAYOUTS[spec.layout]
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=size, invariant=1)
    c.setTitle(f"Invoice {spec.truth.invoice_number or ''}")
    c.setAuthor(spec.seller_name)
    draw(c, spec)
    c.showPage()
    c.save()
    return buf.getvalue()


def _scanned(pdf: bytes, seed: str, heavy: bool) -> object:
    """Rasterise and degrade: slight rotation, blur, noise and a paper tint (heavy: unreadable)."""
    import numpy as np
    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter

    rng = random.Random(seed)
    page = pdfium.PdfDocument(pdf)[0]
    img = page.render(scale=150 / 72).to_pil().convert("L")
    img = img.rotate(rng.uniform(-1.6, 1.6), expand=False, fillcolor=255, resample=Image.Resampling.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(radius=3.2 if heavy else rng.uniform(0.4, 0.9)))
    if heavy:
        small = img.resize((img.width // 4, img.height // 4))
        img = small.resize(img.size)
    arr = np.asarray(img, dtype=np.float32)
    noise = np.random.default_rng(rng.randint(0, 2**31)).normal(0, 9 if heavy else 5, arr.shape)
    arr = np.clip(arr * 0.96 + noise + 6, 0, 255).astype(np.uint8)
    rgb = Image.fromarray(arr).convert("RGB")
    tint = Image.new("RGB", rgb.size, (250, 246, 232))
    return Image.blend(rgb, tint, 0.12)


def render(spec: InvoiceSpec) -> bytes:
    """The file as it would arrive: a text PDF, an image-only PDF, or a PNG photo/scan."""
    pdf = render_pdf(spec)
    if spec.scan == "none":
        return pdf
    img = _scanned(pdf, spec.invoice_id, heavy=spec.scan == "heavy")
    buf = io.BytesIO()
    if spec.scan == "png":
        img.save(buf, format="PNG", optimize=True)  # type: ignore[attr-defined]
    else:
        # Fixed dates: Pillow otherwise stamps the current time and the file hash changes on every run.
        fixed = time.gmtime(1767225600)  # 2026-01-01T00:00:00Z
        img.save(buf, format="PDF", resolution=150, creationDate=fixed, modDate=fixed)  # type: ignore[attr-defined]
    return buf.getvalue()
