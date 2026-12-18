"""The ERP writes PayFlow makes after approval: post the invoice, schedule the (simulated) payment, record a bank
account a person approved. Runs on the main role from the coordinator; the agents' MCP tools cannot reach it.

Both posting and scheduling are idempotent (unique keys in migration 0002): if the process dies between the two, the
resumed run finds the posting and only adds the payment.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from backend.db import models as m
from backend.db.engine import session
from backend.rules.text import normalise_invoice_number


class SqlLedger:
    async def post_invoice(
        self, run_id: str, invoice: dict[str, Any], vendor_id: str, po_number: str | None,
        lines: list[dict[str, Any]], file_hash: str | None,
    ) -> str:  # fmt: skip
        async with session() as s:
            existing = (await s.execute(
                select(m.APInvoiceRow.invoice_id).where(m.APInvoiceRow.run_id == run_id)
            )).scalar_one_or_none()  # fmt: skip
            if existing:
                return existing
            invoice_id = f"AP-R{run_id.replace('-', '')[:12].upper()}"
            s.add(m.APInvoiceRow(
                invoice_id=invoice_id, vendor_id=vendor_id, invoice_number=invoice["invoice_number"],
                invoice_number_norm=normalise_invoice_number(invoice["invoice_number"]),
                invoice_date=dt.date.fromisoformat(invoice["invoice_date"]), po_number=po_number,
                total=Decimal(str(invoice["total"])), status="posted", file_hash=file_hash,
                bank_account=invoice.get("bank_account"), run_id=run_id,
            ))  # fmt: skip
            await s.flush()
            for ln in lines:
                s.add(m.APInvoiceLineRow(
                    invoice_id=invoice_id, po_line_no=ln.get("po_line_no"), sku=ln.get("sku"),
                    description=ln["description"][:200], qty=Decimal(ln["qty"]), unit_price=Decimal(ln["unit_price"]),
                ))  # fmt: skip
            await s.commit()
            return invoice_id

    async def schedule_payment(
        self, invoice_id: str, vendor_id: str, amount: str, due_date: str, bank_account: str | None
    ) -> int:
        async with session() as s:
            existing = (await s.execute(
                select(m.PaymentRow.id).where(m.PaymentRow.invoice_id == invoice_id)
            )).scalar_one_or_none()  # fmt: skip
            if existing is not None:
                return existing
            row = m.PaymentRow(
                invoice_id=invoice_id, vendor_id=vendor_id, amount=Decimal(amount),
                due_date=dt.date.fromisoformat(due_date), bank_account=bank_account, status="scheduled",
            )  # fmt: skip
            s.add(row)
            await s.commit()
            return row.id

    async def approve_bank_account(
        self, vendor_id: str, account_number: str, ifsc: str, approver: str
    ) -> None:
        now = dt.datetime.now(dt.UTC)
        async with session() as s:
            row = (await s.execute(select(m.VendorBankAccountRow).where(
                m.VendorBankAccountRow.vendor_id == vendor_id,
                m.VendorBankAccountRow.account_number == account_number,
            ))).scalar_one_or_none()  # fmt: skip
            if row is None:
                # The bank name is not on most invoices; the IFSC's first four letters identify the bank.
                row = m.VendorBankAccountRow(vendor_id=vendor_id, account_number=account_number, ifsc=ifsc,
                                             bank_name=ifsc[:4] or "unknown")  # fmt: skip
                s.add(row)
            row.status, row.approved_by, row.approved_at = "approved", approver, now
            await s.commit()
