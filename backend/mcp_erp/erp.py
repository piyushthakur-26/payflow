"""Read access to the mock ERP.

`ErpReader` is what the MCP tools expose. Two implementations: `SqlErp` (Postgres, read-only role) for the running
service, and `WorldErp` (the generated world in memory) for tests and evals, which need no database.
Write operations are deliberately not part of this interface; see `backend/db/ledger.py`.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Protocol

from rapidfuzz import fuzz, process
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.datagen.world import World
from backend.db import models as m
from backend.rules import gstin as gstin_rules
from backend.rules.models import (
    BankAccount,
    Company,
    GoodsReceipt,
    GRNLine,
    LedgerInvoice,
    LedgerLine,
    POLine,
    PurchaseOrder,
    Vendor,
)

NAME_MATCH_MIN = 80


class ErpReader(Protocol):
    async def get_company_profile(self) -> Company: ...
    async def search_vendors(self, name: str | None = None, gstin: str | None = None) -> list[Vendor]: ...
    async def get_vendor(self, vendor_id: str) -> Vendor | None: ...
    async def get_vendor_bank_master(self, vendor_id: str) -> list[BankAccount]: ...
    async def list_open_pos(self, vendor_id: str) -> list[PurchaseOrder]: ...
    async def get_po(self, po_number: str) -> PurchaseOrder | None: ...
    async def get_grns_for_po(self, po_number: str) -> list[GoodsReceipt]: ...
    async def get_vendor_invoice_history(self, vendor_id: str, limit: int = 100) -> list[LedgerInvoice]: ...


def _rank_by_name(vendors: list[Vendor], name: str) -> list[Vendor]:
    """Vendors whose name is similar enough, best first (token-set ratio handles 'Pvt Ltd' noise)."""
    names = {v.vendor_id: v.name for v in vendors}
    hits = process.extract(name, names, scorer=fuzz.token_set_ratio, limit=5)
    by_id = {v.vendor_id: v for v in vendors}
    return [by_id[key] for _, score, key in hits if score >= NAME_MATCH_MIN]


class WorldErp:
    """The generated world as an ERP. The ledger is copied so callers cannot change the world."""

    def __init__(self, world: World) -> None:
        self.world = world
        self._pos = {po.po_number: po for po in world.purchase_orders}
        self._grns: dict[str, list[GoodsReceipt]] = defaultdict(list)
        for grn in world.grns:
            self._grns[grn.po_number].append(grn)
        self._ledger: dict[str, list[LedgerInvoice]] = defaultdict(list)
        for inv in world.ledger:
            self._ledger[inv.vendor_id].append(inv)

    async def get_company_profile(self) -> Company:
        return self.world.company

    async def search_vendors(self, name: str | None = None, gstin: str | None = None) -> list[Vendor]:
        if gstin:
            value = gstin_rules.normalise(gstin)
            exact = [v for v in self.world.vendors if v.gstin == value]
            if exact:
                return exact
        return _rank_by_name(self.world.vendors, name) if name else []

    async def get_vendor(self, vendor_id: str) -> Vendor | None:
        return next((v for v in self.world.vendors if v.vendor_id == vendor_id), None)

    async def get_vendor_bank_master(self, vendor_id: str) -> list[BankAccount]:
        vendor = await self.get_vendor(vendor_id)
        return list(vendor.bank_accounts) if vendor else []

    async def list_open_pos(self, vendor_id: str) -> list[PurchaseOrder]:
        return [po for po in self.world.purchase_orders if po.vendor_id == vendor_id and po.status == "open"]

    async def get_po(self, po_number: str) -> PurchaseOrder | None:
        return self._pos.get(po_number.strip().upper())

    async def get_grns_for_po(self, po_number: str) -> list[GoodsReceipt]:
        return list(self._grns.get(po_number.strip().upper(), []))

    async def get_vendor_invoice_history(self, vendor_id: str, limit: int = 100) -> list[LedgerInvoice]:
        history = sorted(self._ledger.get(vendor_id, []), key=lambda i: i.invoice_date, reverse=True)
        return [inv.model_copy(deep=True) for inv in history[:limit]]


class SqlErp:
    """The ERP in Postgres, read through a session on the read-only role."""

    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get_company_profile(self) -> Company:
        row = (await self.s.execute(select(m.CompanyRow).limit(1))).scalar_one()
        return Company(name=row.name, gstin=row.gstin, state_code=row.state_code, address=row.address)

    async def _vendor(self, row: m.VendorRow) -> Vendor:
        return Vendor(
            vendor_id=row.vendor_id, name=row.name, gstin=row.gstin, pan=row.pan, state_code=row.state_code,
            address=row.address, payment_terms_days=row.payment_terms_days, msme=row.msme, active=row.active,
            bank_accounts=await self.get_vendor_bank_master(row.vendor_id),
        )  # fmt: skip

    async def search_vendors(self, name: str | None = None, gstin: str | None = None) -> list[Vendor]:
        if gstin:
            q = select(m.VendorRow).where(m.VendorRow.gstin == gstin_rules.normalise(gstin))
            row = (await self.s.execute(q)).scalar_one_or_none()
            if row is not None:
                return [await self._vendor(row)]
        if not name:
            return []
        rows = (await self.s.execute(select(m.VendorRow))).scalars().all()
        return _rank_by_name([await self._vendor(r) for r in rows], name)

    async def get_vendor(self, vendor_id: str) -> Vendor | None:
        row = await self.s.get(m.VendorRow, vendor_id)
        return await self._vendor(row) if row else None

    async def get_vendor_bank_master(self, vendor_id: str) -> list[BankAccount]:
        q = select(m.VendorBankAccountRow).where(m.VendorBankAccountRow.vendor_id == vendor_id)
        return [
            BankAccount(
                account_number=r.account_number, ifsc=r.ifsc, bank_name=r.bank_name, status=r.status,
                approved_by=r.approved_by, approved_at=r.approved_at,
            )
            for r in (await self.s.execute(q.order_by(m.VendorBankAccountRow.id))).scalars()
        ]  # fmt: skip

    async def _po(self, row: m.PurchaseOrderRow) -> PurchaseOrder:
        q = select(m.POLineRow).where(m.POLineRow.po_number == row.po_number).order_by(m.POLineRow.line_no)
        lines = [
            POLine(line_no=r.line_no, sku=r.sku, description=r.description, hsn=r.hsn, unit=r.unit, qty=r.qty,
                   unit_price=r.unit_price)
            for r in (await self.s.execute(q)).scalars()
        ]  # fmt: skip
        return PurchaseOrder(
            po_number=row.po_number,
            vendor_id=row.vendor_id,
            po_date=row.po_date,
            status=row.status,
            lines=lines,
        )

    async def list_open_pos(self, vendor_id: str) -> list[PurchaseOrder]:
        q = select(m.PurchaseOrderRow).where(
            m.PurchaseOrderRow.vendor_id == vendor_id, m.PurchaseOrderRow.status == "open"
        )
        return [await self._po(r) for r in (await self.s.execute(q)).scalars()]

    async def get_po(self, po_number: str) -> PurchaseOrder | None:
        row = await self.s.get(m.PurchaseOrderRow, po_number.strip().upper())
        return await self._po(row) if row else None

    async def get_grns_for_po(self, po_number: str) -> list[GoodsReceipt]:
        q = (
            select(m.GRNRow)
            .where(m.GRNRow.po_number == po_number.strip().upper())
            .order_by(m.GRNRow.grn_date)
        )
        out = []
        for g in (await self.s.execute(q)).scalars():
            lq = select(m.GRNLineRow).where(m.GRNLineRow.grn_number == g.grn_number)
            lines = [
                GRNLine(po_line_no=r.po_line_no, sku=r.sku, qty_received=r.qty_received)
                for r in (await self.s.execute(lq)).scalars()
            ]
            out.append(
                GoodsReceipt(grn_number=g.grn_number, po_number=g.po_number, grn_date=g.grn_date, lines=lines)
            )
        return out

    async def get_vendor_invoice_history(self, vendor_id: str, limit: int = 100) -> list[LedgerInvoice]:
        q = (
            select(m.APInvoiceRow)
            .where(m.APInvoiceRow.vendor_id == vendor_id)
            .order_by(m.APInvoiceRow.invoice_date.desc())
            .limit(limit)
        )
        out = []
        for inv in (await self.s.execute(q)).scalars():
            lq = select(m.APInvoiceLineRow).where(m.APInvoiceLineRow.invoice_id == inv.invoice_id)
            lines = [
                LedgerLine(po_line_no=r.po_line_no, sku=r.sku, description=r.description, qty=r.qty,
                           unit_price=r.unit_price)
                for r in (await self.s.execute(lq)).scalars()
            ]  # fmt: skip
            out.append(
                LedgerInvoice(
                    invoice_id=inv.invoice_id, vendor_id=inv.vendor_id, invoice_number=inv.invoice_number,
                    invoice_date=inv.invoice_date, po_number=inv.po_number, total=inv.total, status=inv.status,
                    file_hash=inv.file_hash, bank_account=inv.bank_account, lines=lines,
                )
            )  # fmt: skip
        return out
