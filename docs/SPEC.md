# PayFlow specification

PayFlow is a multi-agent accounts-payable system for Indian companies: it reads supplier invoices, 3-way matches them
against POs and goods receipts, checks GST and fraud risks, and auto-approves only what is provably safe — humans
approve the rest.

This document is the source of truth for behaviour. Business numbers live in `backend/config/policy.yaml` and
`backend/config/gst_rates.yaml`, not in code.

## 1. Users

| User | Needs |
|---|---|
| AP clerk / finance executive | Sees only flagged invoices, with the reason and the evidence (PO line, GRN line, GST rule). |
| Finance manager / CFO | Approves high-value or risky invoices; two different approvers above the dual-control limit. Sees savings and risk on a dashboard. |
| Auditor | A complete, append-only trail: every step, tool call, decision and human action, with timestamps and identities. |

## 2. Principles

1. **The LLM reads and explains; code decides.** The model extracts fields from the document and writes the
   plain-English explanation. Arithmetic, matching, GST checks, fraud rules and the decision are deterministic Python.
2. **Safety is one-directional.** Every check can only move a decision towards REJECT (`APPROVE < HOLD < REJECT`).
   Nothing a model returns can approve a payment.
3. **Fail closed.** An error, timeout, invalid model output, unreachable policy service or low extraction confidence
   ends in HOLD.
4. **Everything is auditable.** `audit_log` is append-only (a database trigger rejects UPDATE and DELETE).
5. **Explainable over clever.** Each design choice with a trade-off has an ADR in `docs/adr/`.

## 3. Architecture

```
upload ─▶ Coordinator (LangGraph, Postgres checkpointer)
            ├─ ingest          validate file, hash, text layer, page images, hidden-text scan
            ├─ extraction      sub-graph: LLM → ExtractedInvoice (Pydantic), snap IDs to the text layer, targeted re-read
            ├─ reconciliation  sub-graph: ERP tools over MCP → vendor, PO, GRNs, history → 3-way match + GST rules
            ├─ policy          A2A call to the Policy & Fraud service (separate process; its own service when deployed separately)
            ├─ decide          pure function → APPROVE / HOLD / REJECT + reason codes + required approvers
            ├─ explain         LLM writes the explanation from the reason codes (template fallback)
            ├─ approval        interrupt(); resumed through the approval API, possibly days later
            ├─ recheck         deterministic re-check of state that can change while waiting
            └─ schedule        post the invoice and schedule a (simulated) payment by due date
```

- Agents communicate through typed state (Pydantic models serialised into the graph state). No free-text parsing
  between agents.
- **MCP ERP server** (`backend/mcp_erp/`): read-only tools `search_vendors`, `get_vendor`, `list_open_pos`, `get_po`,
  `get_grns_for_po`, `get_vendor_invoice_history`, `get_vendor_bank_master`. Served at `/mcp` (streamable HTTP,
  bearer token) and used in-process by the reconciliation agent through an in-memory MCP session. Tools run on a
  read-only database role. Writes (`post_invoice`, `schedule_payment`) are plain functions in `backend/db/`, called
  only by the coordinator after a valid decision or approval.
- **Policy & Fraud agent** (`policy_agent/`): an A2A service with an Agent Card. Stateless: the coordinator sends the
  extracted invoice, the vendor master record, the approved bank accounts, the vendor's invoice history, in-flight runs
  and the document scan. The response is validated against a schema; any failure means HOLD.

## 4. Domain rules

### 4.1 Three-way match
- PO lookup by the PO number on the invoice. If absent, candidate POs of the vendor are ranked by amount and item
  overlap; the best candidate is used for evidence but the reason `PO_MISSING` still forces HOLD.
- Line alignment invoice ↔ PO by item code, else by description similarity plus HSN.
- Unit price: over-billing beyond `max(price_tolerance_pct × PO price, price_tolerance_abs_inr)` per unit is flagged.
  Billing below the PO price is not flagged.
- Quantity: billed ≤ received − already billed on earlier posted invoices for the same PO line (cumulative).
- An invoice line that matches no PO line is `ITEM_NOT_ORDERED`. A PO line with nothing received is `NO_GOODS_RECEIPT`.
- Line amount = qty × unit price, subtotal = Σ lines, tax recomputed per line, total = subtotal + tax + round-off
  (|round-off| ≤ `max_round_off_inr`). Each comparison allows `amount_tolerance_inr`.

### 4.2 GST
- GSTIN: 15 characters, `SS PPPPPNNNNP E Z C` — valid state code, PAN pattern, entity digit, `Z`, mod-36 check digit.
- Vendor GSTIN on the invoice equals the vendor master; buyer GSTIN equals our company's GSTIN.
- Supplier state (GSTIN digits 1–2) equal to place of supply → CGST + SGST in equal halves; otherwise IGST.
- Rate per HSN/SAC from `gst_rates.yaml`, chosen by invoice date (effective_from / effective_to).
- Tax amounts recomputed and compared within `amount_tolerance_inr`.

### 4.3 Policy and fraud (A2A service)
- Duplicate: same vendor + normalised invoice number (`INV-001` = `INV001` = `inv 001`), same vendor + amount within a
  date window, or the same file hash. A duplicate of an invoice that is already paid is REJECT; others HOLD.
- Bank account on the invoice differs from every approved account in the vendor master → HOLD. When a human approves
  such an invoice, the new account is recorded as approved, so the next invoice to it is not flagged.
- Unknown vendor; amount far above the vendor's history (robust z-score on log amounts); invoice splitting (several
  invoices from one vendor within a window that are each under the auto-approval limit but together exceed it);
  weekend / odd-hour issue date (info only); pressure language ("urgent", "pay today").
- Prompt injection and hidden text: text that is white on a light background, smaller than the readable minimum, or
  outside the page, and instruction-like phrases anywhere in the document. Any hit forces HOLD. Invoice content is
  data, never instructions: the extraction prompt says so and the extracted fields are checked by code anyway.

### 4.4 Decision engine
Severity per reason code (section 6): REJECT codes → REJECT; otherwise any HOLD code → HOLD; otherwise APPROVE only
when extraction confidence ≥ `min_extraction_confidence` and the total ≤ `auto_approve_limit_inr`. Totals above
`dual_approval_limit_inr` need two different approvers. Immediately before scheduling a payment the recheck runs
again (duplicate, bank account, vendor status, remaining PO quantity); a failure sends the run back to approval.

## 5. Data model (Postgres)

ERP (mock, seeded): `company`, `vendors`, `vendor_bank_accounts` (status approved / pending, approved_by),
`items`, `purchase_orders`, `po_lines`, `grns`, `grn_lines`, `ap_invoices` + `ap_invoice_lines` (posted invoices,
the AP ledger), `payments`.
PayFlow: `runs` (one per processed document; thread id for the checkpointer), `run_steps` (timeline: node, timings,
tokens, cost), `approvals` (approver, action, comment), `audit_log` (append-only), `llm_usage` (daily budget).
LangGraph checkpoint tables are created by `langgraph-checkpoint-postgres`.

## 6. Reason codes

| Code | Severity | Raised by |
|---|---|---|
| `EXTRACTION_FAILED`, `EXTRACTION_LOW_CONFIDENCE`, `MISSING_INVOICE_NUMBER`, `MISSING_INVOICE_DATE` | hold | extraction |
| `UNKNOWN_VENDOR`, `VENDOR_INACTIVE` | hold | reconciliation |
| `PO_MISSING`, `PO_NOT_FOUND`, `PO_VENDOR_MISMATCH`, `PO_CLOSED` | hold | reconciliation |
| `PRICE_OVER_TOLERANCE`, `QTY_EXCEEDS_RECEIVED`, `ITEM_NOT_ORDERED`, `NO_GOODS_RECEIPT` | hold | 3-way match |
| `LINE_ARITHMETIC_ERROR`, `TOTAL_MISMATCH` | hold | 3-way match |
| `GSTIN_INVALID` | reject (hold if the GSTIN could not be confirmed in the document text) | GST |
| `GSTIN_VENDOR_MISMATCH`, `BUYER_GSTIN_MISMATCH`, `TAX_TYPE_MISMATCH`, `GST_RATE_MISMATCH`, `TAX_AMOUNT_MISMATCH` | hold | GST |
| `DUPLICATE_PAID` | reject | policy |
| `DUPLICATE_SUSPECTED`, `BANK_DETAILS_CHANGED`, `AMOUNT_OUTLIER`, `SPLIT_INVOICE_SUSPECTED`, `PRESSURE_LANGUAGE` | hold | policy |
| `HIDDEN_TEXT`, `PROMPT_INJECTION` | hold | policy (scan from ingest) |
| `WEEKEND_INVOICE` | info | policy |
| `POLICY_SERVICE_UNAVAILABLE` | hold | coordinator |
| `INTERNAL_ERROR` | hold | any step that failed or timed out (fail closed) |
| `AMOUNT_ABOVE_AUTO_LIMIT` | hold | decision |
| `RECHECK_FAILED` | hold | recheck |

## 7. API

`POST /invoices` (multipart upload or `{"sample": "<id>"}`; SSE stream of steps, then the result),
`GET /invoices`, `GET /invoices/{id}`, `GET /invoices/{id}/file`, `GET /approvals`, `POST /approvals/{run_id}`
(approve / reject / request_info + comment; approver from the session token), `POST /auth/login`, `GET /vendors`,
`GET /dashboard/metrics`, `GET /evals/latest`, `POST /ask`, `GET /samples`, `GET /health`, `/mcp`.

## 8. Limits and guardrails

Uploads: PDF/PNG/JPG, ≤ 5 MB, ≤ 5 pages (magic-byte check, not the extension). Rate limits per IP (slowapi). Daily LLM
budget in INR; once reached the API answers with a clear message and stops calling models. Logs carry run and request
IDs but not invoice contents or bank numbers (bank accounts are masked to the last 4 digits). Per run: recursion limit,
per-node timeouts, token budget, at most two targeted re-reads, and a loop guard (a node entered more than four
times in one graph does not run again and the invoice holds). All of these live in `policy.yaml` under `runtime`.

## 9. Evaluation

Splits: `dev` (~60, tuning), `test` (~150, never used for tuning), `unseen_layout` (~40, a layout not seen in
development), `adversarial` (~30), `handmade` (optional, hand-made PDFs). Metrics: unsafe auto-approvals (hard gate:
0), decision accuracy, exception recall, reason-code F1, false-hold rate, field extraction F1, injection catch rate,
consistency over 3 runs, cost (₹/invoice), p50/p95 latency. Compared against a single-LLM-call baseline and an ablation
from baseline to the full system. CI runs a 20-invoice smoke eval on recorded model responses and fails on any unsafe
approval or a drop of more than 3 accuracy points against the committed baseline.

## 10. Non-goals

Real payments, real ERP integration, e-invoice IRN validation against the GST portal, TDS computation (advisory hints
only, behind a flag), multi-currency.
