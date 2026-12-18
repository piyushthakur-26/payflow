"""Reconciliation agent: finds the vendor, PO, receipts and billing history through the ERP read tools, then runs
the 3-way match and GST rules. The model is not involved: every lookup and comparison is code.
"""

from __future__ import annotations

from typing import Any

from backend.agents.common import agent_step, findings_json
from backend.agents.context import RunContext
from backend.agents.state import InvoiceState
from backend.rules.gst import gst_checks
from backend.rules.models import Company, ExtractedInvoice, Finding, PurchaseOrder, ReasonCode, Vendor
from backend.rules.three_way_match import rank_candidate_pos, three_way_match

R = ReasonCode

# What the thin-slice match reported; the ablation keeps it to show what the full match adds.
THIN_MATCH_CODES = {R.PRICE_OVER_TOLERANCE, R.QTY_EXCEEDS_RECEIVED, R.ITEM_NOT_ORDERED}


async def resolve_vendor(invoice: ExtractedInvoice, ctx: RunContext) -> Vendor | None:
    """By GSTIN first (exact), then by name (fuzzy)."""
    found = await ctx.erp.search_vendors(name=invoice.vendor_name, gstin=invoice.vendor_gstin)
    return found[0] if found else None


async def resolve_po(
    invoice: ExtractedInvoice, vendor: Vendor | None, ctx: RunContext
) -> tuple[PurchaseOrder | None, list[Finding], list[dict[str, Any]]]:
    """The PO the invoice quotes. With none quoted, the vendor's open POs are ranked for the reviewer, but none is
    picked: matching against a guessed PO could make a wrong invoice look clean.
    """
    if not invoice.po_number:
        candidates: list[dict[str, Any]] = []
        if vendor is not None:
            ranked = rank_candidate_pos(invoice, await ctx.erp.list_open_pos(vendor.vendor_id), ctx.policy)
            candidates = [{"po_number": po.po_number, "score": score} for score, po in ranked[:3]]
        return None, [
            Finding.of(R.PO_MISSING, "The invoice does not quote a purchase order number.", "reconciliation",
                       candidates=candidates)
        ], candidates  # fmt: skip
    po = await ctx.erp.get_po(invoice.po_number)
    if po is None:
        return None, [
            Finding.of(R.PO_NOT_FOUND, f"PO {invoice.po_number} does not exist in the ERP.", "reconciliation",
                       po_number=invoice.po_number)
        ], []  # fmt: skip
    findings = []
    if vendor is not None and po.vendor_id != vendor.vendor_id:
        findings.append(
            Finding.of(R.PO_VENDOR_MISMATCH, f"{po.po_number} was raised on vendor {po.vendor_id}, not on "
                       f"{vendor.name}.", "reconciliation", po_vendor=po.vendor_id, invoice_vendor=vendor.vendor_id)
        )  # fmt: skip
    if po.status != "open":
        findings.append(
            Finding.of(R.PO_CLOSED, f"{po.po_number} is {po.status}; nothing more should be billed on it.",
                       "reconciliation", status=po.status)
        )  # fmt: skip
    return po, findings, []


@agent_step("reconcile", "reconciliation")
async def reconcile_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    if not state.get("extracted"):
        return {"_detail": {"skipped": "nothing extracted"}}
    invoice = ExtractedInvoice.model_validate(state["extracted"])
    company = (
        Company.model_validate(state["company"])
        if state.get("company")
        else await ctx.erp.get_company_profile()
    )
    findings: list[Finding] = []
    vendor = await resolve_vendor(invoice, ctx)
    if vendor is None:
        findings.append(
            Finding.of(R.UNKNOWN_VENDOR, f"'{invoice.vendor_name}' is not in the vendor master.", "reconciliation",
                       gstin=invoice.vendor_gstin)
        )  # fmt: skip
    elif not vendor.active:
        findings.append(
            Finding.of(R.VENDOR_INACTIVE, f"{vendor.name} is marked inactive in the vendor master.",
                       "reconciliation", vendor_id=vendor.vendor_id)
        )  # fmt: skip
    po, po_findings, candidates = await resolve_po(invoice, vendor, ctx)
    findings += po_findings
    grns = await ctx.erp.get_grns_for_po(po.po_number) if po else []
    history_vendor = vendor.vendor_id if vendor else po.vendor_id if po else None
    history = await ctx.erp.get_vendor_invoice_history(history_vendor) if history_vendor else []

    # Numbers read from a bad scan would only produce noise; the low-confidence hold already says "re-key it".
    trusted = invoice.min_critical_confidence() >= ctx.policy.approval.min_extraction_confidence
    match: dict[str, Any] = {"candidates": candidates} if candidates else {}
    hsn_hint: dict[int, str] = {}
    if po is not None and ctx.checks.match and trusted:
        result = three_way_match(invoice, po, grns, history if ctx.checks.full_match else [], ctx.policy)
        match_findings = result.findings
        if not ctx.checks.full_match:
            match_findings = [f for f in match_findings if f.code in THIN_MATCH_CODES]
        findings += match_findings
        match = result.model_dump(mode="json")
        hsn_hint = {
            ln.invoice_line: pl.hsn for ln in result.lines for pl in po.lines if ln.po_line_no == pl.line_no
        }
    gst: dict[str, Any] = {}
    if ctx.checks.gst and trusted:
        gst_result = gst_checks(
            invoice, vendor, company, ctx.rates, ctx.policy, state.get("text_layer", ""), hsn_hint
        )
        findings += gst_result.findings
        gst = gst_result.model_dump(mode="json")
    return {
        "vendor": vendor.model_dump(mode="json") if vendor else None,
        "po": po.model_dump(mode="json") if po else None,
        "grns": [g.model_dump(mode="json") for g in grns],
        "history": [h.model_dump(mode="json") for h in history],
        "match": match,
        "gst": gst,
        "findings": findings_json(findings),
        "_detail": {
            "vendor": vendor.vendor_id if vendor else None,
            "po": po.po_number if po else None,
            "grns": len(grns),
            "history": len(history),
            "checks_skipped": None if trusted else "low extraction confidence",
            "findings": [f.code.value for f in findings],
        },
    }
