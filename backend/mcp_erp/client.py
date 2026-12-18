"""`ErpReader` over an MCP session: how the reconciliation agent reads the ERP.

The agent depends only on the read tools the server lists. In tests and evals the session is in-memory (no network);
in the service it is the same server object, so the code path is identical. A tool error raises, and the agent step
turns that into a HOLD.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client
from mcp.server.mcpserver import MCPServer

from backend.app.logs import redact_value
from backend.rules.models import BankAccount, Company, GoodsReceipt, LedgerInvoice, PurchaseOrder, Vendor
from backend.tracing import observe


class ErpToolError(RuntimeError):
    pass


class McpErp:
    def __init__(self, client: Client) -> None:
        self.client = client
        self.calls: dict[str, int] = {}

    async def _call(self, tool: str, *, wrapped: bool = True, **args: Any) -> Any:
        """Structured output of a tool. Lists and optionals arrive as {"result": ...}; a plain model unwrapped."""
        self.calls[tool] = self.calls.get(tool, 0) + 1
        sent = {k: v for k, v in args.items() if v is not None}
        with observe(f"erp.{tool}", as_type="tool", input=redact_value(sent)) as span:
            result = await self.client.call_tool(tool, sent)
            content = result.structured_content
            if result.is_error or content is None or (wrapped and "result" not in content):
                text = " ".join(getattr(c, "text", "") for c in result.content)
                span.update(level="ERROR", status_message=text[:200])
                raise ErpToolError(f"ERP tool {tool} failed: {text[:300]}")
            value = content["result"] if wrapped else content
            span.update(
                output={"items": len(value)} if isinstance(value, list) else {"found": value is not None}
            )
            return value

    async def get_company_profile(self) -> Company:
        return Company.model_validate(await self._call("get_company_profile", wrapped=False))

    async def search_vendors(self, name: str | None = None, gstin: str | None = None) -> list[Vendor]:
        return [Vendor.model_validate(v) for v in await self._call("search_vendors", name=name, gstin=gstin)]

    async def get_vendor(self, vendor_id: str) -> Vendor | None:
        found = await self._call("get_vendor", vendor_id=vendor_id)
        return Vendor.model_validate(found) if found else None

    async def get_vendor_bank_master(self, vendor_id: str) -> list[BankAccount]:
        return [
            BankAccount.model_validate(b)
            for b in await self._call("get_vendor_bank_master", vendor_id=vendor_id)
        ]

    async def list_open_pos(self, vendor_id: str) -> list[PurchaseOrder]:
        return [
            PurchaseOrder.model_validate(p) for p in await self._call("list_open_pos", vendor_id=vendor_id)
        ]

    async def get_po(self, po_number: str) -> PurchaseOrder | None:
        found = await self._call("get_po", po_number=po_number)
        return PurchaseOrder.model_validate(found) if found else None

    async def get_grns_for_po(self, po_number: str) -> list[GoodsReceipt]:
        return [
            GoodsReceipt.model_validate(g) for g in await self._call("get_grns_for_po", po_number=po_number)
        ]

    async def get_vendor_invoice_history(self, vendor_id: str, limit: int = 100) -> list[LedgerInvoice]:
        rows = await self._call("get_vendor_invoice_history", vendor_id=vendor_id, limit=limit)
        return [LedgerInvoice.model_validate(r) for r in rows]


@asynccontextmanager
async def mcp_erp(server: MCPServer | str, headers: dict[str, str] | None = None) -> AsyncIterator[McpErp]:
    """An MCP-backed reader for the lifetime of the block: in-process for a server object, HTTP for a URL."""
    if isinstance(server, str):
        import httpx2
        from mcp.client.streamable_http import streamable_http_client

        async with (
            httpx2.AsyncClient(headers=headers or {}) as http,
            Client(streamable_http_client(server, http_client=http)) as client,
        ):
            yield McpErp(client)
        return
    async with Client(server) as client:
        yield McpErp(client)
