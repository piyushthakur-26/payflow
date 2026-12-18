"""3-way match: invoice lines against purchase order lines and goods receipts. Pure code."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field

from backend.rules.config import PolicyConfig
from backend.rules.models import ExtractedInvoice, Finding, GoodsReceipt, PurchaseOrder, ReasonCode

R = ReasonCode


class LineMatch(BaseModel):
    """One invoice line next to its PO line and receipts: the row a reviewer sees in the match table."""

    invoice_line: int
    description: str
    sku: str | None
    po_line_no: int | None = None
    billed_qty: Decimal
    ordered_qty: Decimal | None = None
    received_qty: Decimal | None = None
    invoice_price: Decimal
    po_price: Decimal | None = None
    problems: list[ReasonCode] = Field(default_factory=list)


class MatchResult(BaseModel):
    lines: list[LineMatch] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


def price_tolerance(po_price: Decimal, policy: PolicyConfig) -> Decimal:
    """Allowed excess per unit: the larger of the percentage and the absolute tolerance."""
    return max(po_price * policy.match.price_tolerance_pct / 100, policy.match.price_tolerance_abs_inr)


def received_by_line(grns: list[GoodsReceipt]) -> dict[int, Decimal]:
    out: dict[int, Decimal] = {}
    for grn in grns:
        for ln in grn.lines:
            out[ln.po_line_no] = out.get(ln.po_line_no, Decimal(0)) + ln.qty_received
    return out


def three_way_match(
    invoice: ExtractedInvoice, po: PurchaseOrder, grns: list[GoodsReceipt], policy: PolicyConfig
) -> MatchResult:
    result = MatchResult()
    po_by_sku = {ln.sku: ln for ln in po.lines}
    received = received_by_line(grns)
    for i, inv_line in enumerate(invoice.lines, start=1):
        row = LineMatch(
            invoice_line=i,
            description=inv_line.description,
            sku=inv_line.sku,
            billed_qty=inv_line.qty,
            invoice_price=inv_line.unit_price,
        )
        po_line = po_by_sku.get(inv_line.sku or "")
        if po_line is None:
            row.problems.append(R.ITEM_NOT_ORDERED)
            result.findings.append(
                Finding.of(
                    R.ITEM_NOT_ORDERED, f"'{inv_line.description}' is not on {po.po_number}.", "match", line=i
                )
            )
            result.lines.append(row)
            continue
        row.po_line_no, row.ordered_qty, row.po_price = po_line.line_no, po_line.qty, po_line.unit_price
        row.received_qty = received.get(po_line.line_no, Decimal(0))
        excess = inv_line.unit_price - po_line.unit_price
        if excess > price_tolerance(po_line.unit_price, policy):
            row.problems.append(R.PRICE_OVER_TOLERANCE)
            result.findings.append(
                Finding.of(
                    R.PRICE_OVER_TOLERANCE,
                    f"Line {i}: billed ₹{inv_line.unit_price} per unit against ₹{po_line.unit_price} on the PO.",
                    "match",
                    line=i,
                    invoice_price=str(inv_line.unit_price),
                    po_price=str(po_line.unit_price),
                )
            )
        if inv_line.qty > row.received_qty:
            row.problems.append(R.QTY_EXCEEDS_RECEIVED)
            result.findings.append(
                Finding.of(
                    R.QTY_EXCEEDS_RECEIVED,
                    f"Line {i}: billed {inv_line.qty} but {row.received_qty} received.",
                    "match",
                    line=i,
                    billed=str(inv_line.qty),
                    received=str(row.received_qty),
                )
            )
        result.lines.append(row)
    return result
