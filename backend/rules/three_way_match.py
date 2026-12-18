"""3-way match: invoice lines against purchase order lines, goods receipts and earlier billing. Pure code.

Per invoice line:
- align it to a PO line: by item code, otherwise by description similarity (plus HSN), each PO line used once;
- price: excess over the PO price beyond max(pct, ₹ per unit) -> PRICE_OVER_TOLERANCE (under-billing is fine);
- quantity: billed <= received - already billed on earlier invoices for that PO line -> else QTY_EXCEEDS_RECEIVED
  (cumulative, so partial deliveries cannot be billed twice); nothing received at all -> NO_GOODS_RECEIPT;
- arithmetic: amount = qty x price -> else LINE_ARITHMETIC_ERROR.
Per invoice: subtotal = sum of lines and total = subtotal + tax + round-off -> else TOTAL_MISMATCH.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from backend.rules.config import PolicyConfig
from backend.rules.models import (
    ExtractedInvoice,
    Finding,
    GoodsReceipt,
    InvoiceLine,
    LedgerInvoice,
    POLine,
    PurchaseOrder,
    ReasonCode,
)
from backend.rules.money import round2

R = ReasonCode


class LineMatch(BaseModel):
    """One invoice line next to its PO line and receipts: a row of the match table a reviewer sees."""

    invoice_line: int
    description: str
    sku: str | None
    po_line_no: int | None = None
    matched_by: str | None = None  # sku | description
    billed_qty: Decimal
    ordered_qty: Decimal | None = None
    received_qty: Decimal | None = None
    previously_billed_qty: Decimal | None = None
    available_qty: Decimal | None = None
    invoice_price: Decimal
    po_price: Decimal | None = None
    amount: Decimal
    problems: list[ReasonCode] = Field(default_factory=list)


class MatchResult(BaseModel):
    po_number: str | None = None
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


def billed_by_line(
    po_number: str, history: list[LedgerInvoice], exclude_ids: set[str] | None = None
) -> dict[int, Decimal]:
    """Quantity already billed per PO line on invoices in the AP ledger."""
    out: dict[int, Decimal] = {}
    for inv in history:
        if inv.po_number != po_number or inv.invoice_id in (exclude_ids or set()):
            continue
        for ln in inv.lines:
            if ln.po_line_no is not None:
                out[ln.po_line_no] = out.get(ln.po_line_no, Decimal(0)) + ln.qty
    return out


def _similarity(inv_line: InvoiceLine, po_line: POLine) -> float:
    score = fuzz.token_set_ratio(inv_line.description.lower(), po_line.description.lower())
    if inv_line.hsn and po_line.hsn and inv_line.hsn[:4] == po_line.hsn[:4]:
        score += 5
    return float(score)


def align_lines(
    invoice: ExtractedInvoice, po: PurchaseOrder, policy: PolicyConfig
) -> dict[int, tuple[POLine, str]]:
    """Invoice line index (1-based) -> (PO line, how it was matched). Item codes first, then descriptions."""
    by_sku = {ln.sku.upper(): ln for ln in po.lines}
    used: set[int] = set()
    aligned: dict[int, tuple[POLine, str]] = {}
    for i, ln in enumerate(invoice.lines, start=1):
        po_line = by_sku.get((ln.sku or "").upper())
        if po_line is not None and po_line.line_no not in used:
            aligned[i] = (po_line, "sku")
            used.add(po_line.line_no)
    # Description matching: best pairs first, so one good match is not stolen by a weaker one.
    candidates = sorted(
        (
            (_similarity(ln, pl), i, pl)
            for i, ln in enumerate(invoice.lines, start=1)
            if i not in aligned and not ln.sku
            for pl in po.lines
        ),
        key=lambda t: (-t[0], t[1], t[2].line_no),
    )
    for score, i, pl in candidates:
        if i in aligned or pl.line_no in used or score < policy.match.description_match_threshold:
            continue
        aligned[i] = (pl, "description")
        used.add(pl.line_no)
    return aligned


def three_way_match(
    invoice: ExtractedInvoice,
    po: PurchaseOrder,
    grns: list[GoodsReceipt],
    history: list[LedgerInvoice],
    policy: PolicyConfig,
) -> MatchResult:
    tol = policy.match.amount_tolerance_inr
    result = MatchResult(po_number=po.po_number)
    received = received_by_line(grns)
    billed_before = billed_by_line(po.po_number, history)
    aligned = align_lines(invoice, po, policy)
    billed_now: dict[int, Decimal] = {}

    for i, ln in enumerate(invoice.lines, start=1):
        row = LineMatch(
            invoice_line=i, description=ln.description, sku=ln.sku, billed_qty=ln.qty,
            invoice_price=ln.unit_price, amount=ln.amount,
        )  # fmt: skip
        result.lines.append(row)
        if abs(round2(ln.qty * ln.unit_price) - ln.amount) > tol:
            row.problems.append(R.LINE_ARITHMETIC_ERROR)
            result.findings.append(
                Finding.of(
                    R.LINE_ARITHMETIC_ERROR,
                    f"Line {i}: {ln.qty} x ₹{ln.unit_price} = ₹{round2(ln.qty * ln.unit_price)}, "
                    f"but the invoice says ₹{ln.amount}.",
                    "match", line=i, expected=str(round2(ln.qty * ln.unit_price)), printed=str(ln.amount),
                )
            )  # fmt: skip
        match = aligned.get(i)
        if match is None:
            row.problems.append(R.ITEM_NOT_ORDERED)
            result.findings.append(
                Finding.of(R.ITEM_NOT_ORDERED, f"Line {i} '{ln.description}' is not on {po.po_number}.", "match",
                           line=i)
            )  # fmt: skip
            continue
        po_line, how = match
        row.po_line_no, row.matched_by = po_line.line_no, how
        row.ordered_qty, row.po_price = po_line.qty, po_line.unit_price
        row.received_qty = received.get(po_line.line_no, Decimal(0))
        row.previously_billed_qty = billed_before.get(po_line.line_no, Decimal(0))
        row.available_qty = (
            row.received_qty - row.previously_billed_qty - billed_now.get(po_line.line_no, Decimal(0))
        )
        billed_now[po_line.line_no] = billed_now.get(po_line.line_no, Decimal(0)) + ln.qty

        if ln.unit_price - po_line.unit_price > price_tolerance(po_line.unit_price, policy):
            row.problems.append(R.PRICE_OVER_TOLERANCE)
            pct = (ln.unit_price - po_line.unit_price) / po_line.unit_price * 100
            result.findings.append(
                Finding.of(
                    R.PRICE_OVER_TOLERANCE,
                    f"Line {i}: billed ₹{ln.unit_price} per unit against ₹{po_line.unit_price} on the PO "
                    f"(+{pct:.1f}%, tolerance {policy.match.price_tolerance_pct}%).",
                    "match", line=i, invoice_price=str(ln.unit_price), po_price=str(po_line.unit_price),
                    overbilled_inr=str(round2((ln.unit_price - po_line.unit_price) * ln.qty)),
                )
            )  # fmt: skip
        if row.received_qty == 0:
            row.problems.append(R.NO_GOODS_RECEIPT)
            result.findings.append(
                Finding.of(R.NO_GOODS_RECEIPT, f"Line {i}: nothing has been received against PO line "
                           f"{po_line.line_no}.", "match", line=i)
            )  # fmt: skip
        elif ln.qty > row.available_qty:
            row.problems.append(R.QTY_EXCEEDS_RECEIVED)
            result.findings.append(
                Finding.of(
                    R.QTY_EXCEEDS_RECEIVED,
                    f"Line {i}: billed {ln.qty} but only {max(row.available_qty, Decimal(0))} can be billed "
                    f"({row.received_qty} received, {row.previously_billed_qty} already billed).",
                    "match", line=i, billed=str(ln.qty), received=str(row.received_qty),
                    previously_billed=str(row.previously_billed_qty),
                    overbilled_inr=str(round2((ln.qty - max(row.available_qty, Decimal(0))) * ln.unit_price)),
                )
            )  # fmt: skip
    result.findings += totals_findings(invoice, policy)
    return result


def totals_findings(invoice: ExtractedInvoice, policy: PolicyConfig) -> list[Finding]:
    tol = policy.match.amount_tolerance_inr
    out: list[Finding] = []
    lines_sum = sum((ln.amount for ln in invoice.lines), Decimal(0))
    if invoice.subtotal is not None and abs(lines_sum - invoice.subtotal) > tol:
        out.append(
            Finding.of(R.TOTAL_MISMATCH, f"Line amounts add up to ₹{lines_sum}, but the taxable value says "
                       f"₹{invoice.subtotal}.", "match", expected=str(lines_sum), printed=str(invoice.subtotal))
        )  # fmt: skip
    if invoice.total is not None:
        base = invoice.subtotal if invoice.subtotal is not None else lines_sum
        expected = base + invoice.tax_total + invoice.round_off
        if abs(expected - invoice.total) > tol:
            out.append(
                Finding.of(R.TOTAL_MISMATCH, f"Taxable value + tax + round-off = ₹{expected}, but the total says "
                           f"₹{invoice.total}.", "match", expected=str(expected), printed=str(invoice.total))
            )  # fmt: skip
        if abs(invoice.round_off) > policy.match.max_round_off_inr:
            out.append(
                Finding.of(R.TOTAL_MISMATCH, f"Round-off of ₹{invoice.round_off} is more than "
                           f"₹{policy.match.max_round_off_inr}.", "match", round_off=str(invoice.round_off))
            )  # fmt: skip
    return out


def rank_candidate_pos(
    invoice: ExtractedInvoice, pos: list[PurchaseOrder], policy: PolicyConfig
) -> list[tuple[float, PurchaseOrder]]:
    """Open POs of the vendor ranked for an invoice that quotes none: item overlap first, then amount closeness."""
    ranked = []
    inv_total = invoice.subtotal or sum((ln.amount for ln in invoice.lines), Decimal(0))
    for po in pos:
        aligned = align_lines(invoice, po, policy)
        overlap = len(aligned) / max(len(invoice.lines), 1)
        po_total = po.total
        closeness = 1 - min(abs(po_total - inv_total) / max(po_total, Decimal(1)), Decimal(1))
        ranked.append((round(overlap * 0.7 + float(closeness) * 0.3, 4), po))
    ranked.sort(key=lambda t: (-t[0], t[1].po_number))
    return ranked
