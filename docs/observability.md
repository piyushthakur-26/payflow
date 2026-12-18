# Observability

## Traces (Langfuse, optional)
Set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` (in both services) to send traces; without them
tracing is a no-op and nothing else changes.

One invoice is one trace, named `invoice-run`, with the run id as its session:

```
invoice-run (trace id = sha256(run_id)[:16])
├── ingest                         agent step
│   └── erp.get_company_profile    MCP tool call
├── extract
│   └── extract_invoice            generation: model, tokens, cost
├── check_extraction
├── resolve
│   ├── erp.search_vendors
│   └── erp.get_po ...
├── match, gst
├── policy
│   └── a2a.check_invoice_policy   A2A call (traceparent sent in the message metadata)
│       └── policy_agent.check_invoice_policy   (the policy service, continuing the same trace)
├── decide, explain, request_approval
└── approval → recheck → schedule  (added when a person approves, possibly days later, from another process)
```

The trace id is derived from the run id, not stored, so a resumed run continues its trace with no lookup. Each step
records its output detail (codes, counts, ids), the findings it added, and errors; generations record model,
token usage and cost (Langfuse shows USD; the INR figure is in metadata).

**What is not sent:** prompts, model responses and the document's text. Tool inputs and step details go through
the same redaction as the logs (GSTIN, PAN, account numbers, e-mails masked). Uploads to the public demo may be
real invoices; the traces are for timing, cost and routing, and the run record in Postgres has the content for
people allowed to see it.

A tracing failure never fails a run: the observation is skipped and a warning logged.

## Logs
JSON lines on stdout (`LOG_JSON=true`), with `severity` for Cloud Logging and the `request_id` / `run_id` of the
work in progress, so the API's and the policy agent's lines for one invoice can be filtered together. See
`docs/guardrails.md` for redaction.

## Run records
Each step's timing, tokens and cost are also stored in `run_steps`, which the UI's agent timeline and the dashboard
read; Langfuse is for digging into a run, not a dependency of the product.
