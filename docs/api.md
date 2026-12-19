# API

`make api` (or `python -m backend.app`, which reads `PORT`). Interactive docs at `/docs`, schema at `/openapi.json`.

| Method | Path | What it does |
|---|---|---|
| POST | `/invoices` | Process an upload (`file`, multipart) or a demo sample (`sample_id`). Streams server-sent events: `started`, one `step` per agent step (running, then done with timing, tokens and cost), then `result`. `?stream=false` returns only the result. Rate-limited; uploads stop when the daily model budget is spent (samples keep working). |
| GET | `/invoices` | List with filters: `status`, `decision`, `vendor`, `reason`, `q`, `since`, `until`, `limit`, `offset`. |
| GET | `/invoices/{run_id}` | Everything about one invoice: extracted fields, match table, GST and policy results, findings, explanation, step timeline, approvals, audit log. |
| GET | `/invoices/{run_id}/file` | The original document (served sandboxed). |
| GET | `/samples` | The six demo scenarios. |
| GET | `/approvals` | Invoices waiting for a person, with who has approved in the current round. |
| POST | `/approvals/{run_id}` | `{"action": "approve" \| "reject" \| "request_info", "comment": "..."}` with `Authorization: Bearer <token>`. The approver is taken from the token. |
| POST | `/auth/login` | Demo approver sign-in → token. `GET /auth/demo` lists the demo approvers and the shared demo password; `GET /auth/me`. |
| GET | `/vendors` | Vendor master with invoice counts. |
| GET | `/dashboard/metrics` | KPIs, daily trend, top reasons, vendors with issues (`?days=30`). |
| GET | `/evals/latest` | Latest eval runs, for the Evals page. |
| POST | `/ask` | `{"question": "Why was GFM/26-27/0086 held?"}` → answer, the query used, rows and invoice links. |
| GET | `/health` | Liveness, database, model provider. |
| POST | `/mcp` | The ERP's read-only MCP tools (streamable HTTP, `Authorization: Bearer $MCP_AUTH_TOKEN`). See `docs/mcp.md`. |

Errors are JSON: `{"error": "<code>", "message": "<readable>"}` with 400 (bad upload or action), 401 (not signed in),
404, 409 (not waiting, same approver twice), 422 (invalid request), 429 (rate limit, with `Retry-After`) or 503
(daily budget reached). Every response carries `X-Request-ID`, which also appears in the logs.

**Runs outlive requests.** The graph runs in its own task: if a client disconnects mid-stream the invoice is still
processed and recorded. On startup the API finishes runs a restart cut off (from their last checkpoint) and logs
how many invoices wait for approval.
