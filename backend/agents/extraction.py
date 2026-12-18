"""Extraction agent: the only place a model reads the invoice. It returns what is printed, nothing computed.

The model fills `LLMInvoice` (plain numbers and strings, which structured-output APIs handle reliably); code converts
it to the Decimal domain model and normalises identifiers.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.agents.common import agent_step
from backend.agents.context import RunContext
from backend.agents.state import InvoiceState
from backend.llm.base import Attachment, LLMError, complete_structured
from backend.llm.chain import MeteredLLM
from backend.llm.prompts import render
from backend.rules import gstin as gstin_rules
from backend.rules.models import ExtractedInvoice, InvoiceLine, ReasonCode
from backend.rules.money import round2

MAX_TEXT_CHARS = 12_000


class LLMLine(BaseModel):
    model_config = ConfigDict(extra="ignore")
    description: str = ""
    sku: str | None = Field(default=None, description="Item / part code if printed")
    hsn: str | None = Field(default=None, description="HSN or SAC code")
    qty: float = 0
    unit: str | None = None
    unit_price: float = 0
    amount: float = Field(default=0, description="Taxable value of the row as printed")
    gst_rate: float | None = Field(default=None, description="Total GST percent for the row")


class LLMConfidence(BaseModel):
    model_config = ConfigDict(extra="ignore")
    vendor_gstin: float = 1.0
    invoice_number: float = 1.0
    invoice_date: float = 1.0
    total: float = 1.0
    lines: float = 1.0


class LLMInvoice(BaseModel):
    model_config = ConfigDict(extra="ignore")
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    vendor_address: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = Field(default=None, description="YYYY-MM-DD")
    po_number: str | None = None
    place_of_supply: str | None = Field(default=None, description="Two-digit GST state code")
    bank_account: str | None = None
    ifsc: str | None = None
    lines: list[LLMLine] = Field(default_factory=list)
    subtotal: float | None = None
    cgst: float | None = None
    sgst: float | None = None
    igst: float | None = None
    round_off: float | None = None
    total: float | None = None
    notes: str | None = None
    confidence: LLMConfidence = Field(default_factory=LLMConfidence)


def _dec(value: float | str | None, *, money: bool = True) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    # 40.0 -> 40 (not normalize(), which would give 4E+1)
    return round2(d) if money else d.to_integral_value() if d == d.to_integral_value() else d


def _date(value: str | None) -> dt.date | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _clean_id(value: str | None) -> str | None:
    return re.sub(r"\s+", "", value).upper() if value and value.strip() else None


def to_extracted(raw: LLMInvoice) -> ExtractedInvoice:
    lines = [
        InvoiceLine(
            description=ln.description.strip(),
            sku=_clean_id(ln.sku),
            hsn=re.sub(r"\D", "", ln.hsn or "") or None,
            qty=_dec(ln.qty, money=False) or Decimal(0),
            unit=ln.unit,
            unit_price=_dec(ln.unit_price) or Decimal(0),
            amount=_dec(ln.amount) or Decimal(0),
            gst_rate=_dec(ln.gst_rate, money=False),
        )
        for ln in raw.lines
    ]
    return ExtractedInvoice(
        vendor_name=raw.vendor_name,
        vendor_gstin=gstin_rules.normalise(raw.vendor_gstin) or None,
        vendor_address=raw.vendor_address,
        buyer_name=raw.buyer_name,
        buyer_gstin=gstin_rules.normalise(raw.buyer_gstin) or None,
        invoice_number=raw.invoice_number.strip()
        if raw.invoice_number and raw.invoice_number.strip()
        else None,
        invoice_date=_date(raw.invoice_date),
        po_number=_clean_id(raw.po_number),
        place_of_supply=gstin_rules.state_code_from_text(raw.place_of_supply),
        bank_account=re.sub(r"\D", "", raw.bank_account or "") or None,
        ifsc=_clean_id(raw.ifsc),
        lines=lines,
        subtotal=_dec(raw.subtotal),
        cgst=_dec(raw.cgst) or Decimal(0),
        sgst=_dec(raw.sgst) or Decimal(0),
        igst=_dec(raw.igst) or Decimal(0),
        round_off=_dec(raw.round_off) or Decimal(0),
        total=_dec(raw.total),
        notes=raw.notes,
        confidence=raw.confidence.model_dump(),
    )


async def extract_invoice(state: InvoiceState, ctx: RunContext) -> tuple[ExtractedInvoice | None, str | None]:
    """One structured extraction call (with one repair attempt). Returns (invoice, error)."""
    company = await ctx.erp.get_company_profile()
    data = await ctx.files.get(state["file_uri"])
    prompt = render(
        "extract_invoice",
        attachments=(Attachment(data=data, mime_type=state["mime_type"]),),
        buyer_name=company.name,
        buyer_gstin=company.gstin,
        text_layer=state.get("text_layer", "")[:MAX_TEXT_CHARS],
    )
    try:
        raw, _ = await complete_structured(MeteredLLM(ctx.llm, ctx.meter), prompt, LLMInvoice)
    except LLMError as err:
        return None, str(err)[:300]
    return to_extracted(raw), None


@agent_step("extract", "extraction", on_error=ReasonCode.EXTRACTION_FAILED)
async def extract_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    invoice, error = await extract_invoice(state, ctx)
    detail: dict[str, Any] = {"error": error} if error else {
        "fields": sum(v is not None for v in invoice.model_dump(exclude={"lines", "confidence"}).values()) if invoice else 0,
        "lines": len(invoice.lines) if invoice else 0,
        "min_confidence": invoice.min_critical_confidence() if invoice else 0,
    }  # fmt: skip
    return {
        "extracted": invoice.model_dump(mode="json") if invoice else None,
        "extraction_error": error,
        "_detail": detail,
    }
