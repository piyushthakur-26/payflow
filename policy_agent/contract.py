"""The wire contract between the coordinator and the Policy & Fraud agent.

Both sides import these models; the coordinator validates every response against them and treats anything else
(wrong version, unknown reason code, a finding from another source) as "service unavailable", which holds.
Money travels as strings: A2A data parts are protobuf Values, which would turn numbers into doubles.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.rules.models import BankAccount, ExtractedInvoice, Finding, LedgerInvoice, ReasonCode, Vendor

CONTRACT_VERSION = "1"
SKILL_ID = "check_invoice_policy"

R = ReasonCode
POLICY_CODES = frozenset({
    R.DUPLICATE_PAID, R.DUPLICATE_SUSPECTED, R.BANK_DETAILS_CHANGED, R.AMOUNT_OUTLIER, R.SPLIT_INVOICE_SUSPECTED,
    R.PRESSURE_LANGUAGE, R.WEEKEND_INVOICE, R.HIDDEN_TEXT, R.PROMPT_INJECTION,
})  # fmt: skip
INJECTION_CODES = frozenset({R.HIDDEN_TEXT, R.PROMPT_INJECTION})


class InFlightInvoice(BaseModel):
    """An invoice already being processed (not yet in the ledger): a duplicate or a split can hide among these."""

    run_id: str
    vendor_id: str | None = None
    invoice_number: str | None = None
    invoice_date: dt.date | None = None
    total: Decimal | None = None
    file_hash: str | None = None


class DocumentScanIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    hidden: list[dict[str, Any]] = Field(default_factory=list)
    injection_hits: list[str] = Field(default_factory=list)
    pressure_hits: list[str] = Field(default_factory=list)


class PolicyRequest(BaseModel):
    contract_version: str = CONTRACT_VERSION
    request_id: str
    invoice: ExtractedInvoice
    file_hash: str | None = None
    vendor: Vendor | None = None
    bank_accounts: list[BankAccount] = Field(default_factory=list)
    history: list[LedgerInvoice] = Field(default_factory=list)
    in_flight: list[InFlightInvoice] = Field(default_factory=list)
    scan: DocumentScanIn = Field(default_factory=DocumentScanIn)
    include_injection_checks: bool = True


class PolicyResponse(BaseModel):
    contract_version: str = CONTRACT_VERSION
    request_id: str
    policy_version: int
    checks_run: list[str]
    findings: list[Finding] = Field(default_factory=list)
