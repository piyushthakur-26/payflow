"""Baseline: one LLM call that reads the invoice and decides, with the ERP records in its prompt.

The baseline gets the same model, the same rules (as prose) and the *right* ERP records: the true vendor's master
data, the PO, its receipts and the vendor's invoice history are looked up for it. That is generous (PayFlow has to
find them itself), so the comparison measures the architecture, not retrieval.
"""

from __future__ import annotations

import json
import time
from typing import Any

from pydantic import BaseModel, Field

from backend.llm.base import Attachment, LLMError, LLMProvider, complete_structured
from backend.llm.chain import MeteredLLM, UsageMeter
from backend.llm.prompts import render
from backend.mcp_erp.erp import ErpReader
from backend.rules.config import PolicyConfig
from backend.rules.models import Decision, ReasonCode


class BaselineDecision(BaseModel):
    decision: Decision
    reason_codes: list[str] = Field(default_factory=list)
    explanation: str = ""


async def erp_context(erp: ErpReader, vendor_id: str | None, po_number: str | None) -> dict[str, Any]:
    company = await erp.get_company_profile()
    ctx: dict[str, Any] = {"company": company.model_dump(mode="json")}
    if vendor_id:
        vendor = await erp.get_vendor(vendor_id)
        ctx["vendor_master"] = vendor.model_dump(mode="json") if vendor else None
        history = await erp.get_vendor_invoice_history(vendor_id, limit=20)
        ctx["vendor_invoice_history"] = [h.model_dump(mode="json") for h in history]
    else:
        ctx["vendor_master"] = None
        ctx["note"] = "No vendor in the vendor master matches this invoice."
    if po_number:
        po = await erp.get_po(po_number)
        ctx["purchase_order"] = po.model_dump(mode="json") if po else None
        ctx["goods_receipts"] = [g.model_dump(mode="json") for g in await erp.get_grns_for_po(po_number)]
    return ctx


async def run_baseline(
    *,
    llm: LLMProvider,
    erp: ErpReader,
    policy: PolicyConfig,
    data: bytes,
    mime_type: str,
    text_layer: str,
    vendor_id: str | None,
    po_number: str | None,
) -> dict[str, Any]:
    company = await erp.get_company_profile()
    meter = UsageMeter(token_budget=200_000)
    prompt = render(
        "baseline_decide",
        attachments=(Attachment(data=data, mime_type=mime_type),),
        buyer_name=company.name,
        buyer_gstin=company.gstin,
        buyer_state=company.state_code,
        price_tol_pct=policy.match.price_tolerance_pct,
        price_tol_abs=policy.match.price_tolerance_abs_inr,
        auto_limit=policy.approval.auto_approve_limit_inr,
        reason_codes=", ".join(c.value for c in ReasonCode),
        erp_context=json.dumps(await erp_context(erp, vendor_id, po_number), default=str),
        text_layer=text_layer[:12_000],
    )
    t0 = time.perf_counter()
    try:
        result, _ = await complete_structured(MeteredLLM(llm, meter), prompt, BaselineDecision)
        decision, reasons, error = result.decision, result.reason_codes, None
    except LLMError as err:
        # Fail closed, like PayFlow: an unusable answer is a HOLD.
        decision, reasons, error = Decision.HOLD, [ReasonCode.INTERNAL_ERROR.value], str(err)[:200]
    return {
        "decision": decision.value,
        "reason_codes": reasons,
        "error": error,
        "latency_ms": round(
            (time.perf_counter() - t0) * 1000 + sum(u.latency_ms for u in meter.calls if u.cached)
        ),
        "cost_inr": meter.cost_inr,
        "tokens": meter.total_tokens,
    }
