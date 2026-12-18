"""The MCP ERP server: read tools only, same answers as the ERP itself, validated input, and a locked HTTP door."""

import ast
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from backend.mcp_erp.client import ErpToolError, mcp_erp
from backend.mcp_erp.erp import WorldErp
from backend.mcp_erp.http import build_http_app
from backend.mcp_erp.server import READ_TOOLS, build_erp_server, fixed_reader
from backend.tests.helpers import world

ROOT = Path(__file__).resolve().parents[3]
WRITE_WORDS = ("post", "pay", "schedule", "update", "delete", "insert", "create", "approve", "set", "write")


def server():
    return build_erp_server(fixed_reader(WorldErp(world())))


async def test_only_read_tools_are_listed() -> None:
    async with mcp_erp(server()) as erp:
        tools = (await erp.client.list_tools()).tools
    assert sorted(t.name for t in tools) == sorted(READ_TOOLS)
    for t in tools:
        assert t.annotations is not None
        assert t.annotations.read_only_hint is True
        assert t.annotations.destructive_hint is False
        assert not any(t.name.startswith(w) for w in WRITE_WORDS), t.name


@pytest.mark.parametrize("tool", ["post_invoice", "schedule_payment", "update_vendor_bank"])
async def test_write_operations_are_not_reachable(tool: str) -> None:
    async with mcp_erp(server()) as erp:
        result = await erp.client.call_tool(tool, {"invoice_id": "AP-000001"})
    assert result.is_error


def test_agents_never_import_database_writes() -> None:
    """Agents get the ERP only through the reader they are handed. Only the coordinator, which runs after a
    decision or approval, may import the database layer (to post invoices and schedule payments).
    """
    offenders = []
    for path in (ROOT / "backend" / "agents").glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else (
                [a.name for a in node.names] if isinstance(node, ast.Import) else [])  # fmt: skip
            if any(n.startswith("backend.db") for n in names) and path.stem != "coordinator":
                offenders.append(path.name)
    assert offenders == []


async def test_tool_answers_equal_the_erp() -> None:
    direct = WorldErp(world())
    spec = next(s for s in world().invoices if s.scenario == "clean_partial_billing")
    assert spec.vendor_id and spec.po_number
    async with mcp_erp(server()) as erp:
        assert await erp.get_company_profile() == await direct.get_company_profile()
        assert await erp.get_vendor(spec.vendor_id) == await direct.get_vendor(spec.vendor_id)
        assert await erp.get_po(spec.po_number) == await direct.get_po(spec.po_number)
        assert await erp.get_grns_for_po(spec.po_number) == await direct.get_grns_for_po(spec.po_number)
        assert await erp.get_vendor_invoice_history(
            spec.vendor_id
        ) == await direct.get_vendor_invoice_history(spec.vendor_id)
        assert await erp.list_open_pos(spec.vendor_id) == await direct.list_open_pos(spec.vendor_id)
        assert await erp.get_vendor_bank_master(spec.vendor_id) == await direct.get_vendor_bank_master(
            spec.vendor_id
        )
        vendor = await direct.get_vendor(spec.vendor_id)
        assert vendor is not None
        assert [v.vendor_id for v in await erp.search_vendors(gstin=vendor.gstin)] == [vendor.vendor_id]
        assert await erp.get_po("PO-00-9999") is None
        assert await erp.search_vendors(name="Completely Unrelated Traders") == []


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_vendor_invoice_history", {"vendor_id": "V001", "limit": 5000}),
        ("get_vendor", {"vendor_id": "V" * 500}),
        ("get_po", {}),
    ],
)
async def test_bad_input_is_rejected(tool: str, args: dict) -> None:
    async with mcp_erp(server()) as erp:
        with pytest.raises(ErpToolError):
            await erp._call(tool, **args)


# ---------------------------------------------------------------------------------------------- HTTP


@contextmanager
def serve(token: str) -> Iterator[str]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    srv = uvicorn.Server(uvicorn.Config(build_http_app(token, server()), port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if srv.started:
                break
            threading.Event().wait(0.05)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        srv.should_exit = True
        thread.join(5)


async def test_http_with_the_token_works() -> None:
    with serve("s3cret") as url:
        async with mcp_erp(url, headers={"Authorization": "Bearer s3cret"}) as erp:
            company = await erp.get_company_profile()
    assert company.gstin == world().company.gstin


@pytest.mark.parametrize(
    ("configured", "sent"), [("s3cret", None), ("s3cret", "Bearer wrong"), ("", "Bearer anything")]
)
async def test_http_without_a_valid_token_is_refused(configured: str, sent: str | None) -> None:
    import httpx2

    with serve(configured) as url:
        headers = {"Authorization": sent} if sent else {}
        async with httpx2.AsyncClient() as http:
            resp = await http.post(
                url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers
            )
    assert resp.status_code == 401
