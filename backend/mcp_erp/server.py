"""The ERP as an MCP server: the only way agents read master data, POs, receipts and billing history.

Every tool is a read. Posting an invoice or scheduling a payment are plain functions in the coordinator's code path,
run after a decision or an approval; no tool exposes them, so no prompt and no model output can reach them.
Tools return the same Pydantic models the rules use, as structured output (MCP wraps each in {"result": ...}).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from backend.datagen.world import World
from backend.mcp_erp.erp import ErpReader, SqlErp, WorldErp
from backend.rules.models import BankAccount, Company, GoodsReceipt, LedgerInvoice, PurchaseOrder, Vendor

ReaderFactory = Callable[[], AbstractAsyncContextManager[ErpReader]]

READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
READ_TOOLS = (
    "get_company_profile", "search_vendors", "get_vendor", "get_vendor_bank_master", "list_open_pos", "get_po",
    "get_grns_for_po", "get_vendor_invoice_history",
)  # fmt: skip

VendorId = Annotated[str, Field(min_length=1, max_length=20, description="Vendor id, e.g. V007")]
PoNumber = Annotated[
    str, Field(min_length=1, max_length=40, description="Purchase order number, e.g. PO-26-0123")
]

INSTRUCTIONS = (
    "Read-only access to Acme Manufacturing's ERP: vendor master with approved bank accounts, purchase orders, "
    "goods receipts (GRNs) and the accounts-payable ledger. Look a vendor up by GSTIN first, by name second. "
    "Nothing here can change data."
)


def fixed_reader(erp: ErpReader) -> ReaderFactory:
    """Every tool call uses the same reader (an in-memory ERP needs no per-call session)."""

    @asynccontextmanager
    async def open_reader() -> AsyncIterator[ErpReader]:
        yield erp

    return open_reader


def world_reader(world: World) -> ReaderFactory:
    return fixed_reader(WorldErp(world))


@asynccontextmanager
async def sql_reader() -> AsyncIterator[ErpReader]:
    """One read-only session per tool call: the role cannot write, and a statement timeout caps slow queries."""
    from backend.db.engine import readonly_session

    async with readonly_session() as s:
        yield SqlErp(s)


def build_erp_server(open_reader: ReaderFactory) -> MCPServer:
    server: MCPServer = MCPServer("payflow-erp", instructions=INSTRUCTIONS, version="1")

    @server.tool(annotations=READ_ONLY)
    async def get_company_profile() -> Company:
        """Our own company: name, GSTIN, state code. Invoices must be billed to this GSTIN."""
        async with open_reader() as erp:
            return await erp.get_company_profile()

    @server.tool(annotations=READ_ONLY)
    async def search_vendors(
        name: Annotated[str | None, Field(max_length=200)] = None,
        gstin: Annotated[str | None, Field(max_length=20)] = None,
    ) -> list[Vendor]:
        """Vendors by exact GSTIN, or failing that by similar name (best first). Empty if nothing is close."""
        async with open_reader() as erp:
            return await erp.search_vendors(name=name, gstin=gstin)

    @server.tool(annotations=READ_ONLY)
    async def get_vendor(vendor_id: VendorId) -> Vendor | None:
        """One vendor's master record, including approved bank accounts and payment terms."""
        async with open_reader() as erp:
            return await erp.get_vendor(vendor_id)

    @server.tool(annotations=READ_ONLY)
    async def get_vendor_bank_master(vendor_id: VendorId) -> list[BankAccount]:
        """Bank accounts on file for a vendor, with approval status. Payment goes only to an approved one."""
        async with open_reader() as erp:
            return await erp.get_vendor_bank_master(vendor_id)

    @server.tool(annotations=READ_ONLY)
    async def list_open_pos(vendor_id: VendorId) -> list[PurchaseOrder]:
        """A vendor's open purchase orders with their lines."""
        async with open_reader() as erp:
            return await erp.list_open_pos(vendor_id)

    @server.tool(annotations=READ_ONLY)
    async def get_po(po_number: PoNumber) -> PurchaseOrder | None:
        """A purchase order with its lines (item code, description, HSN, quantity, agreed unit price)."""
        async with open_reader() as erp:
            return await erp.get_po(po_number)

    @server.tool(annotations=READ_ONLY)
    async def get_grns_for_po(po_number: PoNumber) -> list[GoodsReceipt]:
        """Goods receipts recorded against a PO: what actually arrived, per PO line."""
        async with open_reader() as erp:
            return await erp.get_grns_for_po(po_number)

    @server.tool(annotations=READ_ONLY)
    async def get_vendor_invoice_history(
        vendor_id: VendorId, limit: Annotated[int, Field(ge=1, le=200)] = 100
    ) -> list[LedgerInvoice]:
        """Invoices from this vendor already in the AP ledger (posted or paid), newest first."""
        async with open_reader() as erp:
            return await erp.get_vendor_invoice_history(vendor_id, limit=limit)

    return server
