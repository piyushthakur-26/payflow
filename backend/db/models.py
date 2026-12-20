"""Database schema (SQLAlchemy 2.0). Migrations in `backend/db/migrations` are the source of truth for the live DB;
these models mirror them for queries and are checked against them by a test.

Two groups of tables:
- the mock ERP: company, vendors, bank accounts, items, purchase orders, goods receipts, the AP ledger, payments;
- PayFlow's own records: runs, run steps, approvals, the append-only audit log and LLM usage for the daily budget.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import BYTEA, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Money = Numeric(14, 2)
Qty = Numeric(12, 3)
Json = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def _now() -> Mapped[dt.datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# ---------------------------------------------------------------- mock ERP


class CompanyRow(Base):
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    gstin: Mapped[str] = mapped_column(String(15))
    state_code: Mapped[str] = mapped_column(String(2))
    address: Mapped[str] = mapped_column(Text)


class VendorRow(Base):
    __tablename__ = "vendors"
    vendor_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    gstin: Mapped[str] = mapped_column(String(15), unique=True)
    pan: Mapped[str] = mapped_column(String(10))
    state_code: Mapped[str] = mapped_column(String(2))
    address: Mapped[str] = mapped_column(Text)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    msme: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class VendorBankAccountRow(Base):
    __tablename__ = "vendor_bank_accounts"
    __table_args__ = (UniqueConstraint("vendor_id", "account_number"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.vendor_id"), index=True)
    account_number: Mapped[str] = mapped_column(String(34))
    ifsc: Mapped[str] = mapped_column(String(11))
    bank_name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="approved")
    approved_by: Mapped[str | None] = mapped_column(String(120))
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _now()


class ItemRow(Base):
    __tablename__ = "items"
    sku: Mapped[str] = mapped_column(String(32), primary_key=True)
    description: Mapped[str] = mapped_column(String(200))
    hsn: Mapped[str] = mapped_column(String(8))
    unit: Mapped[str] = mapped_column(String(12))


class PurchaseOrderRow(Base):
    __tablename__ = "purchase_orders"
    po_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.vendor_id"), index=True)
    po_date: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="open")


class POLineRow(Base):
    __tablename__ = "po_lines"
    po_number: Mapped[str] = mapped_column(ForeignKey("purchase_orders.po_number"), primary_key=True)
    line_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(200))
    hsn: Mapped[str] = mapped_column(String(8))
    unit: Mapped[str] = mapped_column(String(12))
    qty: Mapped[Decimal] = mapped_column(Qty)
    unit_price: Mapped[Decimal] = mapped_column(Money)


class GRNRow(Base):
    __tablename__ = "grns"
    grn_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    po_number: Mapped[str] = mapped_column(ForeignKey("purchase_orders.po_number"), index=True)
    grn_date: Mapped[dt.date] = mapped_column(Date)


class GRNLineRow(Base):
    __tablename__ = "grn_lines"
    grn_number: Mapped[str] = mapped_column(ForeignKey("grns.grn_number"), primary_key=True)
    po_line_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(String(32))
    qty_received: Mapped[Decimal] = mapped_column(Qty)


class APInvoiceRow(Base):
    """The AP ledger: invoices that were posted (approved), paid or not yet."""

    __tablename__ = "ap_invoices"
    # One posting per run: a retried final step finds the posting instead of making a second one.
    __table_args__ = (
        Index("uq_ap_invoices_run_id", "run_id", unique=True, postgresql_where=text("run_id IS NOT NULL")),
    )
    invoice_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.vendor_id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(64))
    invoice_number_norm: Mapped[str] = mapped_column(String(64), index=True)
    invoice_date: Mapped[dt.date] = mapped_column(Date)
    po_number: Mapped[str | None] = mapped_column(String(32), index=True)
    total: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(16), default="posted")
    file_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    bank_account: Mapped[str | None] = mapped_column(String(34))
    run_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[dt.datetime] = _now()


class APInvoiceLineRow(Base):
    __tablename__ = "ap_invoice_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("ap_invoices.invoice_id"), index=True)
    po_line_no: Mapped[int | None] = mapped_column(Integer)
    sku: Mapped[str | None] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(200))
    qty: Mapped[Decimal] = mapped_column(Qty)
    unit_price: Mapped[Decimal] = mapped_column(Money)


class PaymentRow(Base):
    """Simulated payments: PayFlow schedules them by due date; no money moves."""

    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("invoice_id", name="uq_payments_invoice_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("ap_invoices.invoice_id"), index=True)
    vendor_id: Mapped[str] = mapped_column(String(16))
    amount: Mapped[Decimal] = mapped_column(Money)
    due_date: Mapped[dt.date] = mapped_column(Date)
    bank_account: Mapped[str | None] = mapped_column(String(34))
    status: Mapped[str] = mapped_column(String(16), default="scheduled")
    created_at: Mapped[dt.datetime] = _now()


# ---------------------------------------------------------------- PayFlow records


class RunRow(Base):
    """One processed document. `run_id` is also the LangGraph thread id."""

    __tablename__ = "runs"
    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source: Mapped[str] = mapped_column(String(16))  # upload | sample | eval
    sample_id: Mapped[str | None] = mapped_column(String(40))
    file_name: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(String(64), index=True)
    file_uri: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), index=True)
    decision: Mapped[str | None] = mapped_column(String(8), index=True)
    reasons: Mapped[list[str]] = mapped_column(Json, default=list)
    required_approvers: Mapped[int] = mapped_column(Integer, default=1)
    vendor_id: Mapped[str | None] = mapped_column(String(16), index=True)
    vendor_name: Mapped[str | None] = mapped_column(String(200))
    invoice_number: Mapped[str | None] = mapped_column(String(64))
    invoice_number_norm: Mapped[str | None] = mapped_column(String(64), index=True)
    invoice_date: Mapped[dt.date | None] = mapped_column(Date)
    invoice_total: Mapped[Decimal | None] = mapped_column(Money)
    result: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    explanation: Mapped[str | None] = mapped_column(Text)
    cost_inr: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal(0))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[dt.datetime] = _now()
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RunStepRow(Base):
    __tablename__ = "run_steps"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id"), index=True)
    node: Mapped[str] = mapped_column(String(40))
    agent: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int] = mapped_column(Integer)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_inr: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal(0))
    detail: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)


class ApprovalRow(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id"), index=True)
    approver: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(16))  # approve | reject | request_info
    comment: Mapped[str | None] = mapped_column(Text)
    round: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[dt.datetime] = _now()


class AuditLogRow(Base):
    """Append-only: a trigger in the migration rejects UPDATE and DELETE."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    actor: Mapped[str] = mapped_column(String(120))
    event: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    created_at: Mapped[dt.datetime] = _now()


class LLMUsageRow(Base):
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    day: Mapped[dt.date] = mapped_column(Date, index=True)
    run_id: Mapped[str | None] = mapped_column(String(36))
    provider: Mapped[str] = mapped_column(String(24))
    model: Mapped[str] = mapped_column(String(80))
    prompt_id: Mapped[str] = mapped_column(String(60))
    tokens_in: Mapped[int] = mapped_column(Integer)
    tokens_out: Mapped[int] = mapped_column(Integer)
    cost_inr: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    created_at: Mapped[dt.datetime] = _now()


class StoredFileRow(Base):
    """Uploaded documents, for hosts whose disk does not survive a restart. Keyed like the other storages
    (`<sha256>.<ext>`), so an identical upload is stored once."""

    __tablename__ = "stored_files"
    key: Mapped[str] = mapped_column(String(70), primary_key=True)
    mime_type: Mapped[str] = mapped_column(String(40))
    data: Mapped[bytes] = mapped_column(BYTEA)
    created_at: Mapped[dt.datetime] = _now()


ERP_TABLES = (
    "company", "vendors", "vendor_bank_accounts", "items", "purchase_orders", "po_lines", "grns", "grn_lines",
    "ap_invoices", "ap_invoice_lines", "payments",
)  # fmt: skip
READABLE_TABLES = (*ERP_TABLES, "runs", "run_steps", "approvals", "audit_log")


def is_ours(name: str | None, type_: str, *_: object) -> bool:
    """Alembic filter: LangGraph creates and migrates its own `checkpoint*` tables; autogenerate must leave them."""
    return not (type_ == "table" and (name or "").startswith("checkpoint"))
