# 2. Agents read the ERP through a read-only MCP server

Status: accepted

## Context
The reconciliation agent needs vendor master data, POs, goods receipts and billing history. The same data is useful
to other tools (an MCP client on a reviewer's machine, the natural-language "ask" page). Giving agents a database
session would let any code path an agent controls issue writes, and a document can try to steer an agent.

## Decision
The ERP is an MCP server (`backend/mcp_erp/`) with eight read tools, each annotated `readOnlyHint`. It has no write
tools. Posting an invoice and scheduling a payment are plain functions called by the coordinator after a decision or
an approval. The agents reach the ERP only through an MCP client (`McpErp`), in-process in tests and evals and
the same server object in the API. In the service the tools run on the `payflow_reader` Postgres role: SELECT only,
`default_transaction_read_only`, a 3 s statement timeout. Over HTTP the server sits at `/mcp` behind a bearer token;
an empty token refuses every request.

## Consequences
- Three independent layers stop a write: no write tool exists, the role cannot write, and a test fails if an agent
  module imports the database layer.
- Tool inputs are validated by schema (string lengths, a history limit of at most 200 rows).
- Going through MCP in-process barely changed eval latency (p50 316 ms to 322 ms on the dev split with the oracle
  extractor).
- Tests that compare MCP answers with the in-memory ERP and with Postgres keep the three readers in step.
