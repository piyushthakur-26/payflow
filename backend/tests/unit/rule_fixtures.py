"""Small hand-built ERP records and invoices for the rule tests: one intra-state vendor, one PO, one receipt."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from backend.rules.gstin import make_gstin
from backend.rules.models import (
    Company,
    ExtractedInvoice,
    GoodsReceipt,
    GRNLine,
    InvoiceLine,
    LedgerInvoice,
    LedgerLine,
    POLine,
    PurchaseOrder,
    Vendor,
)
from backend.rules.money import round2, round_rupee

D = Decimal
DAY = dt.date(2026, 10, 14)
COMPANY = Company(name="Acme Manufacturing Pvt Ltd", gstin=make_gstin("27", "AAECA4821K"), state_code="27",
                  address="Pune")  # fmt: skip
VENDOR = Vendor(vendor_id="V001", name="Godavari Fasteners Pvt Ltd", gstin=make_gstin("27", "AABCG1234F"),
                pan="AABCG1234F", state_code="27", address="Nashik")  # fmt: skip
VENDOR_KA = Vendor(vendor_id="V002", name="Kaveri Bearings LLP", gstin=make_gstin("29", "AAKFK5678B"),
                   pan="AAKFK5678B", state_code="29", address="Bengaluru")  # fmt: skip


def po(vendor: Vendor = VENDOR, status: str = "open") -> PurchaseOrder:
    return PurchaseOrder(
        po_number="PO-26-0001", vendor_id=vendor.vendor_id, po_date=dt.date(2026, 9, 20), status=status,
        lines=[
            POLine(line_no=1, sku="FST-M10", description="Hex bolt M10 x 50 zinc plated", hsn="7318", unit="pcs",
                   qty=D(500), unit_price=D("12.50")),
            POLine(line_no=2, sku="BRG-6204", description="Deep groove ball bearing 6204 ZZ", hsn="8482",
                   unit="pcs", qty=D(40), unit_price=D(180)),
        ],
    )  # fmt: skip


def grn(qty1: str = "500", qty2: str = "40") -> GoodsReceipt:
    lines = [GRNLine(po_line_no=1, sku="FST-M10", qty_received=D(qty1)),
             GRNLine(po_line_no=2, sku="BRG-6204", qty_received=D(qty2))]  # fmt: skip
    return GoodsReceipt(grn_number="GRN-26-0001", po_number="PO-26-0001", grn_date=dt.date(2026, 9, 28),
                        lines=[ln for ln in lines if ln.qty_received > 0])  # fmt: skip


def prior_bill(qty1: str) -> LedgerInvoice:
    return LedgerInvoice(
        invoice_id="AP-000001", vendor_id="V001", invoice_number="GF-101", invoice_date=dt.date(2026, 10, 1),
        po_number="PO-26-0001", total=D(0), status="paid",
        lines=[LedgerLine(po_line_no=1, sku="FST-M10", description="Hex bolt", qty=D(qty1), unit_price=D("12.50"))],
    )  # fmt: skip


def line(
    sku: str | None, desc: str, hsn: str | None, qty: str, price: str, rate: str | None = "18"
) -> InvoiceLine:
    return InvoiceLine(description=desc, sku=sku, hsn=hsn, qty=D(qty), unit_price=D(price),
                       amount=round2(D(qty) * D(price)), gst_rate=D(rate) if rate is not None else None)  # fmt: skip


def standard_lines(qty1: str = "500", qty2: str = "40") -> list[InvoiceLine]:
    return [line("FST-M10", "Hex bolt M10 x 50 zinc plated", "7318", qty1, "12.50"),
            line("BRG-6204", "Deep groove ball bearing 6204 ZZ", "8482", qty2, "180")]  # fmt: skip


def invoice(
    lines: list[InvoiceLine] | None = None,
    *,
    vendor: Vendor = VENDOR,
    intra: bool | None = None,
    **over: object,
) -> ExtractedInvoice:
    """An internally consistent invoice: subtotal, tax (per line, CGST/SGST or IGST) and total all add up."""
    lines = standard_lines() if lines is None else lines
    intra = vendor.state_code == COMPANY.state_code if intra is None else intra
    subtotal = sum((ln.amount for ln in lines), D(0))
    cgst = sgst = igst = D(0)
    for ln in lines:
        rate = ln.gst_rate or D(0)
        if intra:
            cgst += round2(ln.amount * rate / 200)
            sgst += round2(ln.amount * rate / 200)
        else:
            igst += round2(ln.amount * rate / 100)
    before = subtotal + cgst + sgst + igst
    fields: dict[str, object] = dict(
        vendor_name=vendor.name, vendor_gstin=vendor.gstin, buyer_name=COMPANY.name, buyer_gstin=COMPANY.gstin,
        invoice_number="GF-140", invoice_date=DAY, po_number="PO-26-0001", place_of_supply="27", lines=lines,
        subtotal=subtotal, cgst=cgst, sgst=sgst, igst=igst, round_off=round_rupee(before) - before,
        total=round_rupee(before),
    )  # fmt: skip
    fields.update(over)
    return ExtractedInvoice.model_validate(fields)
