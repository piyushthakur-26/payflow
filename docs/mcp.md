# Connecting to the ERP MCP server

The ERP server exposes eight read-only tools over MCP streamable HTTP: `get_company_profile`, `search_vendors`,
`get_vendor`, `get_vendor_bank_master`, `list_open_pos`, `get_po`, `get_grns_for_po`, `get_vendor_invoice_history`.
There are no write tools.

## Run it

```bash
make db migrate seed                     # Postgres with the mock ERP
MCP_AUTH_TOKEN=$(openssl rand -hex 32) uv run python -m backend.mcp_erp --port 8002
```

The API also serves it at `/mcp` (same token).

## Connect a client

Endpoint `http://127.0.0.1:8002/mcp`, header `Authorization: Bearer <MCP_AUTH_TOKEN>`. Any MCP client that supports
streamable HTTP and custom headers works. A typical client config:

```json
{
  "mcpServers": {
    "payflow-erp": {
      "type": "http",
      "url": "http://127.0.0.1:8002/mcp",
      "headers": { "Authorization": "Bearer <MCP_AUTH_TOKEN>" }
    }
  }
}
```

To browse the tools by hand, run the MCP Inspector (`npx @modelcontextprotocol/inspector`), choose "Streamable
HTTP", and add the header.

From Python:

```python
from backend.mcp_erp.client import mcp_erp

async with mcp_erp("http://127.0.0.1:8002/mcp", headers={"Authorization": f"Bearer {token}"}) as erp:
    po = await erp.get_po("PO-26-0123")
```
