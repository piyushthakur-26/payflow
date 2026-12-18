"""Reconciliation agent: finds the vendor, PO and receipts through the ERP read tools, then runs the 3-way match
and GST rules. The model is not involved: every lookup and comparison is code.
"""

from __future__ import annotations

from typing import Any

from backend.agents.common import agent_step, findings_json
from backend.agents.context import RunContext
from backend.agents.state import InvoiceState
from backend.rules.models import ExtractedInvoice, Finding, PurchaseOrder, ReasonCode, Vendor
from backend.rules.three_way_match import three_way_match

R = ReasonCode


async def resolve_vendor(invoice: ExtractedInvoice, ctx: RunContext) -> Vendor | None:
    """By GSTIN first (exact), then by name (fuzzy)."""
    found = await ctx.erp.search_vendors(name=invoice.vendor_name, gstin=invoice.vendor_gstin)
    return found[0] if found else None


async def resolve_po(
    invoice: ExtractedInvoice, vendor: Vendor | None, ctx: RunContext
) -> tuple[PurchaseOrder | None, list[Finding]]:
    if not invoice.po_number:
        return None, [
            Finding.of(R.PO_MISSING, "The invoice does not quote a purchase order number.", "reconciliation")
        ]
    po = await ctx.erp.get_po(invoice.po_number)
    if po is None:
        return None, [
            Finding.of(R.PO_NOT_FOUND, f"PO {invoice.po_number} does not exist in the ERP.", "reconciliation",
                       po_number=invoice.po_number)
        ]  # fmt: skip
    return po, []


@agent_step("reconcile", "reconciliation")
async def reconcile_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    if not state.get("extracted"):
        return {"_detail": {"skipped": "nothing extracted"}}
    invoice = ExtractedInvoice.model_validate(state["extracted"])
    findings: list[Finding] = []
    vendor = await resolve_vendor(invoice, ctx)
    if vendor is None:
        findings.append(
            Finding.of(R.UNKNOWN_VENDOR, f"'{invoice.vendor_name}' is not in the vendor master.", "reconciliation",
                       gstin=invoice.vendor_gstin)
        )  # fmt: skip
    po, po_findings = await resolve_po(invoice, vendor, ctx)
    findings += po_findings
    grns = await ctx.erp.get_grns_for_po(po.po_number) if po else []
    match: dict[str, Any] = {}
    if po is not None and ctx.checks.match:
        result = three_way_match(invoice, po, grns, ctx.policy)
        findings += result.findings
        match = result.model_dump(mode="json")
    return {
        "vendor": vendor.model_dump(mode="json") if vendor else None,
        "po": po.model_dump(mode="json") if po else None,
        "grns": [g.model_dump(mode="json") for g in grns],
        "match": match,
        "findings": findings_json(findings),
        "_detail": {
            "vendor": vendor.vendor_id if vendor else None,
            "po": po.po_number if po else None,
            "grns": len(grns),
            "findings": [f.code.value for f in findings],
        },
    }
