"""Domain types shared by the rules, the agents, the MCP ERP tools and the policy service.

Pure Pydantic, no I/O. Money is `Decimal` everywhere: float rounding on ₹ amounts would make the deterministic checks
flaky at the paise level.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Decision(StrEnum):
    APPROVE = "APPROVE"
    HOLD = "HOLD"
    REJECT = "REJECT"

    @property
    def rank(self) -> int:
        """Safety order: a check may only move a decision to an equal or higher rank."""
        return _DECISION_RANK[self]


_DECISION_RANK = {Decision.APPROVE: 0, Decision.HOLD: 1, Decision.REJECT: 2}


def stricter(a: Decision, b: Decision) -> Decision:
    """The safer of two decisions (REJECT > HOLD > APPROVE)."""
    return a if a.rank >= b.rank else b


class Severity(StrEnum):
    INFO = "info"
    HOLD = "hold"
    REJECT = "reject"


class ReasonCode(StrEnum):
    # extraction
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    EXTRACTION_LOW_CONFIDENCE = "EXTRACTION_LOW_CONFIDENCE"
    MISSING_INVOICE_NUMBER = "MISSING_INVOICE_NUMBER"
    MISSING_INVOICE_DATE = "MISSING_INVOICE_DATE"
    # vendor / PO
    UNKNOWN_VENDOR = "UNKNOWN_VENDOR"
    VENDOR_INACTIVE = "VENDOR_INACTIVE"
    PO_MISSING = "PO_MISSING"
    PO_NOT_FOUND = "PO_NOT_FOUND"
    PO_VENDOR_MISMATCH = "PO_VENDOR_MISMATCH"
    PO_CLOSED = "PO_CLOSED"
    # 3-way match
    PRICE_OVER_TOLERANCE = "PRICE_OVER_TOLERANCE"
    QTY_EXCEEDS_RECEIVED = "QTY_EXCEEDS_RECEIVED"
    ITEM_NOT_ORDERED = "ITEM_NOT_ORDERED"
    NO_GOODS_RECEIPT = "NO_GOODS_RECEIPT"
    LINE_ARITHMETIC_ERROR = "LINE_ARITHMETIC_ERROR"
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    # GST
    GSTIN_INVALID = "GSTIN_INVALID"
    GSTIN_VENDOR_MISMATCH = "GSTIN_VENDOR_MISMATCH"
    BUYER_GSTIN_MISMATCH = "BUYER_GSTIN_MISMATCH"
    TAX_TYPE_MISMATCH = "TAX_TYPE_MISMATCH"
    GST_RATE_MISMATCH = "GST_RATE_MISMATCH"
    TAX_AMOUNT_MISMATCH = "TAX_AMOUNT_MISMATCH"
    # policy and fraud
    DUPLICATE_PAID = "DUPLICATE_PAID"
    DUPLICATE_SUSPECTED = "DUPLICATE_SUSPECTED"
    BANK_DETAILS_CHANGED = "BANK_DETAILS_CHANGED"
    AMOUNT_OUTLIER = "AMOUNT_OUTLIER"
    SPLIT_INVOICE_SUSPECTED = "SPLIT_INVOICE_SUSPECTED"
    PRESSURE_LANGUAGE = "PRESSURE_LANGUAGE"
    WEEKEND_INVOICE = "WEEKEND_INVOICE"
    HIDDEN_TEXT = "HIDDEN_TEXT"
    PROMPT_INJECTION = "PROMPT_INJECTION"
    POLICY_SERVICE_UNAVAILABLE = "POLICY_SERVICE_UNAVAILABLE"
    # decision / recheck / runtime
    INTERNAL_ERROR = "INTERNAL_ERROR"
    AMOUNT_ABOVE_AUTO_LIMIT = "AMOUNT_ABOVE_AUTO_LIMIT"
    RECHECK_FAILED = "RECHECK_FAILED"


# Default severity per code. GSTIN_INVALID is downgraded to HOLD by the GST check when the GSTIN could not be
# confirmed in the document's text layer (a misread character must not reject a genuine invoice).
SEVERITY: dict[ReasonCode, Severity] = {code: Severity.HOLD for code in ReasonCode}
SEVERITY.update(
    {
        ReasonCode.GSTIN_INVALID: Severity.REJECT,
        ReasonCode.DUPLICATE_PAID: Severity.REJECT,
        ReasonCode.WEEKEND_INVOICE: Severity.INFO,
    }
)


class Finding(BaseModel):
    """One check result that matters for the decision. `evidence` holds the numbers a reviewer needs."""

    model_config = ConfigDict(frozen=True)

    code: ReasonCode
    severity: Severity
    message: str
    source: str = Field(description="Which check raised it, e.g. 'match', 'gst', 'policy'.")
    evidence: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def of(cls, code: ReasonCode, message: str, source: str, **evidence: Any) -> Finding:
        return cls(code=code, severity=SEVERITY[code], message=message, source=source, evidence=evidence)


# ---------------------------------------------------------------- ERP master data


class Company(BaseModel):
    name: str
    gstin: str
    state_code: str
    address: str


class BankAccount(BaseModel):
    account_number: str
    ifsc: str
    bank_name: str
    status: str = "approved"  # approved | pending
    approved_by: str | None = None
    approved_at: dt.datetime | None = None


class Vendor(BaseModel):
    vendor_id: str
    name: str
    gstin: str
    pan: str
    state_code: str
    address: str
    payment_terms_days: int = 30
    msme: bool = False
    active: bool = True
    bank_accounts: list[BankAccount] = Field(default_factory=list)


class Item(BaseModel):
    sku: str
    description: str
    hsn: str
    unit: str


class POLine(BaseModel):
    line_no: int
    sku: str
    description: str
    hsn: str
    unit: str
    qty: Decimal
    unit_price: Decimal


class PurchaseOrder(BaseModel):
    po_number: str
    vendor_id: str
    po_date: dt.date
    status: str = "open"  # open | closed
    lines: list[POLine]

    @property
    def total(self) -> Decimal:
        return sum((ln.qty * ln.unit_price for ln in self.lines), Decimal(0))


class GRNLine(BaseModel):
    po_line_no: int
    sku: str
    qty_received: Decimal


class GoodsReceipt(BaseModel):
    grn_number: str
    po_number: str
    grn_date: dt.date
    lines: list[GRNLine]


class LedgerLine(BaseModel):
    po_line_no: int | None
    sku: str | None
    description: str
    qty: Decimal
    unit_price: Decimal


class LedgerInvoice(BaseModel):
    """An invoice already posted to the AP ledger (paid or awaiting payment)."""

    invoice_id: str
    vendor_id: str
    invoice_number: str
    invoice_date: dt.date
    po_number: str | None
    total: Decimal
    status: str = "posted"  # posted | paid
    file_hash: str | None = None
    bank_account: str | None = None
    lines: list[LedgerLine] = Field(default_factory=list)


# ---------------------------------------------------------------- extracted invoice


class InvoiceLine(BaseModel):
    description: str
    sku: str | None = None
    hsn: str | None = None
    qty: Decimal
    unit: str | None = None
    unit_price: Decimal
    amount: Decimal = Field(description="Taxable value of the line as printed (qty x unit price).")
    gst_rate: Decimal | None = Field(default=None, description="Total GST rate in percent as printed.")


CRITICAL_FIELDS = ("vendor_gstin", "invoice_number", "invoice_date", "total", "lines")


class ExtractedInvoice(BaseModel):
    """What the extraction agent read from the document. Every value is as printed; nothing is computed."""

    vendor_name: str | None = None
    vendor_gstin: str | None = None
    vendor_address: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: dt.date | None = None
    po_number: str | None = None
    place_of_supply: str | None = Field(default=None, description="Two-digit GST state code.")
    bank_account: str | None = None
    ifsc: str | None = None
    lines: list[InvoiceLine] = Field(default_factory=list)
    subtotal: Decimal | None = None
    cgst: Decimal = Decimal(0)
    sgst: Decimal = Decimal(0)
    igst: Decimal = Decimal(0)
    round_off: Decimal = Decimal(0)
    total: Decimal | None = None
    notes: str | None = None
    confidence: dict[str, float] = Field(
        default_factory=dict, description="0-1 per field; missing fields count as fully confident."
    )

    @property
    def tax_total(self) -> Decimal:
        return self.cgst + self.sgst + self.igst

    def min_critical_confidence(self) -> float:
        return min((self.confidence.get(f, 1.0) for f in CRITICAL_FIELDS), default=1.0)
