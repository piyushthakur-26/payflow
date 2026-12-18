"""The MCP tools over Postgres (read-only role) give the same answers as the in-memory ERP, and a full invoice run
through the graph works against the database.
"""

import pytest

from backend.mcp_erp.client import mcp_erp
from backend.mcp_erp.erp import WorldErp
from backend.mcp_erp.server import build_erp_server, sql_reader
from backend.tests.helpers import make_context, run_spec, spec, world

pytestmark = pytest.mark.integration


async def test_sql_tools_equal_the_generated_world(db_engine) -> None:
    direct = WorldErp(world())
    s = spec("qty_cumulative")
    assert s.vendor_id and s.po_number
    async with mcp_erp(build_erp_server(sql_reader)) as erp:
        assert await erp.get_company_profile() == await direct.get_company_profile()
        assert await erp.get_vendor(s.vendor_id) == await direct.get_vendor(s.vendor_id)
        assert await erp.get_po(s.po_number) == await direct.get_po(s.po_number)
        assert await erp.get_grns_for_po(s.po_number) == await direct.get_grns_for_po(s.po_number)
        sql_history = await erp.get_vendor_invoice_history(s.vendor_id)
        assert {h.invoice_id for h in sql_history} == {
            h.invoice_id for h in await direct.get_vendor_invoice_history(s.vendor_id)
        }


async def test_invoice_run_against_postgres(db_engine) -> None:
    s = spec("qty_cumulative")
    async with mcp_erp(build_erp_server(sql_reader)) as erp:
        out = await run_spec(s, make_context(erp=erp), via_mcp=False)
    assert "QTY_EXCEEDS_RECEIVED" in out["decision"]["reason_codes"]
