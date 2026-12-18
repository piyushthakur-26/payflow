# Guardrails

What stands between an uploaded file and a payment, in the order a document meets it.

| Layer | Where | What it does |
|---|---|---|
| Upload validation | `backend/guardrails/document.py` | Type from magic bytes (PDF, PNG, JPG), and it must agree with the extension. ≤ 5 MB, ≤ 5 pages, ≤ 40 MP images; images are decoded fully, encrypted PDFs refused. File names are display-only: stored objects are named by SHA-256. |
| Document scan | same | Hidden text (white, tiny, off-page), instruction-like phrases and pressure language, found in code before any model reads the file. A hit is a HOLD reason. |
| Model output | `backend/agents/extraction*.py` | Strict schema, identifiers checked against the text layer, low-confidence fields re-read, then HOLD. The model never sees decision rules or makes the decision. |
| Decision | `backend/rules/decision.py` | Pure code, monotonic: more findings never make it less strict (Hypothesis tests in `tests/unit/test_safety.py`). |
| Policy agent | `policy_agent/` | Duplicates (ledger and in-flight runs), bank changes, outliers, splits, injection. Unreachable or off-contract → HOLD. |
| Approval | `backend/agents/approval.py` | Identity from the signed demo login, never from the request body. Two different people above ₹10 lakh, enforced by the API and again by the graph. |
| Re-check | same | Fresh ERP data right before posting; anything new reopens the invoice, a crashed re-check counts as failed. |
| Payment guard | `backend/guardrails/safety.py` | `assert_payable` before every ledger write: REJECT never pays, HOLD needs its approvals in the current round, and there must be a passing re-check for that round. |
| Cost | `backend/app/budget.py`, `backend/agents/common.py` | Per-run token budget, per-node timeouts, loop guard; daily spend cap (India time) with a message saying when uploads reopen. |
| Abuse | `backend/app/limits.py` | Per-IP rate limits (uploads, questions, login); 429 with a readable message and `Retry-After`. |
| Logs | `backend/app/logs.py` | JSON lines with request and run ids. GSTINs, PANs, account and phone numbers and e-mail addresses are masked. Code logs codes and ids, not document contents. |
| Deployment | `backend/app/settings.py` | In `ENV=prod` the services refuse to start with development secrets, the fake model or a plain-http public origin. |

## Known limits
- Rate-limit counters are per instance (in memory). The daily spend cap is the hard limit on cost.
- The demo login is a shared password for two fictional approvers. It shows the approval flow; it is not an
  identity system.
- `TRUSTED_PROXY_HOPS` must match the proxies in front of the API, or rate limits key on the proxy's address.
