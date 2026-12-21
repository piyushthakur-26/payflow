# PayFlow

**Accounts-payable agents for Indian companies that approve only what is provably correct and hold the rest, with
a reason.**

[![CI](https://github.com/piyushthakur-26/payflow/actions/workflows/ci.yml/badge.svg)](https://github.com/piyushthakur-26/payflow/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab)
![Next.js 16](https://img.shields.io/badge/Next.js-16-black)
![Unsafe approvals: 0](https://img.shields.io/badge/unsafe%20approvals-0-2ea043)

**Live demo:** [payflow-ap.vercel.app](https://payflow-ap.vercel.app) · [How it works](#architecture) · [Evaluation](#evaluation)

![The live processing view: each agent's step appears as it finishes, then the decision and the reason](docs/screenshots/process.png)

PayFlow reads a vendor invoice, matches it against the purchase order and the goods receipts, checks GST and fraud
signals, and decides: **approve**, **hold** for a person, or **reject**. A model reads the document and writes the
explanation. Rules in code make every decision, and every check can only make that decision stricter.

## The problem

A mid-size Indian manufacturer gets a few hundred vendor invoices a week. Before paying one, the accounts team
has to check three documents against each other:

- the **purchase order**: what the company ordered, and at what price;
- the **goods receipt**: what actually arrived;
- the **invoice**: what the vendor is asking to be paid for.

This is called the 3-way match. Doing it by hand is slow, and a missed mistake costs real money:

- **Overbilling.** The vendor bills 36 units when only 27 arrived, or bills twice for the same delivery.
- **Duplicate payments.** The same invoice comes back with a new number or a new layout and gets paid again.
- **Bank-change fraud.** A normal-looking invoice quietly asks for payment to a new bank account. This is a common
  payment fraud.
- **GST errors.** The wrong type of tax (IGST instead of CGST + SGST), the wrong rate for the item, or a GST number
  that is not the vendor's. The company then cannot claim the tax back.

Asking one model to check an invoice is not safe enough. On our test set, a single-prompt approach approved 24
invoices that should have been stopped. PayFlow handles the routine invoices on its own and sends the rest to a
person, with the evidence ready to read.

## Features

- **Reads any layout.** PDFs and scans become typed fields through a schema; unclear fields are re-read, not guessed.
- **Full 3-way match.** Each line against the PO and every goods receipt, including earlier partial bills on the
  same PO, with price tolerances from config.
- **GST rules.** CGST + SGST or IGST by place of supply, rates by HSN code from a dated rate table, GSTIN format and
  check digit, buyer and vendor GSTIN ownership.
- **Policy and fraud checks as a separate A2A service.** Duplicates (by number, file and amount), bank-account
  changes, inactive vendors, closed POs, outliers, split invoices, approval limits.
- **Hidden-instruction guard.** White or tiny text and instructions aimed at the software are found and reported;
  they never change a decision.
- **People where it matters.** Holds go to an approval inbox. Amounts above ₹10 lakh need two different approvers.
  A paused invoice survives a crash or a redeploy, and nothing is paid without a fresh re-check against the ERP.
- **Read-only ERP over MCP.** Agents can only read vendors, POs and receipts; the ERP has no write tools.
- **Measured.** 280 labelled invoices, a single-prompt baseline, an ablation of every layer, and a CI gate that
  fails on a single unsafe approval.
- **A web app** for watching agents work, reviewing the evidence next to the original document, approving, and
  asking questions about past invoices.

| | |
|---|---|
| ![Invoice detail with the original document and the 3-way match table](docs/screenshots/three-way-match.png) | ![Approval inbox](docs/screenshots/approvals.png) |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Evaluation results](docs/screenshots/evals.png) |

## Architecture

```mermaid
flowchart LR
    web["Next.js web app"] -- "REST + server-sent events" --> api["FastAPI"]
    api --> coord["Coordinator<br/>(LangGraph)"]
    coord <-- "checkpoints" --> pg[("Postgres<br/>checkpointer + app data")]
    coord --> ext["Extraction agent<br/>Gemini, Groq fallback"]
    coord --> rec["Reconciliation agent<br/>3-way match + GST rules"]
    rec -- "MCP, read-only" --> erp[("Mock ERP<br/>vendors, POs, GRNs, ledger")]
    coord -- "A2A" --> pol["Policy & fraud service<br/>(separate deploy)"]
    coord --> dec["Decision rules<br/>+ explanation"]
    dec -- "hold" --> inbox["Approval inbox<br/>(durable interrupt)"]
    inbox -- "approve" --> recheck["Re-check, then post<br/>and schedule payment"]
    coord -. "traces" .-> lf["Langfuse"]
```

**How one invoice flows**

1. **Ingest.** The upload is checked (type, size, pages, content matches extension) and scanned for hidden text and
   embedded instructions.
2. **Extract.** The extraction agent reads the printed fields into a strict schema. Identifiers are snapped to the
   exact strings in the document's text layer. Fields that are missing, low-confidence, not found in the text, or
   whose amounts do not add up are re-read on their own, at most twice.
3. **Reconcile.** The vendor, PO, goods receipts and invoice history are fetched over MCP. The 3-way match and the GST
   rules run as plain Python.
4. **Policy.** The policy service checks duplicates, bank details, vendor status, outliers and limits, over A2A.
   If it cannot answer, the invoice is held.
5. **Decide.** Rules combine every finding into approve, hold or reject. The model then words the explanation from
   the reason codes; it cannot change them.
6. **Approve.** A hold pauses the graph (a LangGraph interrupt saved in Postgres) until a person acts in the inbox.
7. **Pay.** Before anything is posted, the invoice is checked again against current ERP data. Only then is it posted
   and a payment scheduled on the vendor's terms.

## Design decisions

- **The model reads; code decides** ([ADR 1](docs/adr/0001-llm-reads-code-decides.md)). Models are good at reading
  messy documents and writing explanations. They are bad at adding up many lines and checking exact limits, and
  text hidden in a document can trick them. So the model only reads the invoice and writes the explanation. Every
  decision is made by plain code that can be read and tested.
- **Checks can only make a decision stricter** ([ADR 5](docs/adr/0005-downgrade-only-safety.md)). The decisions go
  approve, then hold, then reject. A check can move an invoice towards reject but never back towards approve. If
  anything fails (a timeout, a service that is down, a crash), the invoice is held. An outage slows the team down;
  it never pays a wrong bill.
- **Fraud and policy checks run as their own service** ([ADR 3](docs/adr/0003-a2a-policy-service.md)). In a real
  company these rules belong to a different team and change at a different pace. Keeping them in a separate service
  (called over A2A, an agent-to-agent protocol) means the main pipeline cannot skip them, and they can be updated
  and reviewed on their own. If the service gives an answer in the wrong shape, the invoice is held.
- **The ERP can only be read** ([ADR 2](docs/adr/0002-mcp-read-only-erp.md)). The agents reach the company's ERP
  through eight read-only tools (over MCP), using a database login that cannot write. There is no tool that
  changes data, so no prompt can make the agents change it.
- **Approvals survive restarts** ([ADR 4](docs/adr/0004-durable-approvals.md)). An invoice may wait days for a
  second approver. The pipeline saves its progress to Postgres after every step, so after a crash or a redeploy it
  carries on from where it stopped. A test kills the process in the middle of an approval and checks that it
  resumes.
- **Synthetic data** ([ADR 6](docs/adr/0006-synthetic-data.md)) and **an evaluation that blocks bad changes in CI**
  ([ADR 7](docs/adr/0007-eval-gate-in-ci.md)).

## Evaluation

**Data.** 280 invoices generated from a mock Pune manufacturer's ERP (seed 7): 6 layouts, 32 scenarios, each with a
label giving the expected decision, the reason codes and the true printed fields. Splits: `dev` (60, the 20-invoice
`smoke` subset is the CI gate), `test` (150, held out), `unseen_layout` (40, layouts never used in tuning) and
`adversarial` (30: hidden instructions, look-alike vendors, re-numbered duplicates, split invoices, new bank
accounts, blurred scans). Details in [docs/evals](docs/evals/README.md).

**Baseline.** One model call given the invoice, its PO and its goods receipts, asked for a decision and reasons.
Same model (Gemini 3.5 Flash), same invoices, same ERP context: only the architecture differs.

**Agents vs baseline** (baseline → PayFlow)

| Split | n | Accuracy | Unsafe approvals | Exception recall |
|---|---|---|---|---|
| test | 150 | 67.3% → **98.0%** | 24 → **0** | 71.4% → **100%** |
| unseen layouts | 40 | 65.0% → **97.5%** | 5 → **0** | 78.3% → **100%** |
| adversarial | 30 | 83.3% → **100%** | 3 → **0** | 90.0% → **100%** |
| dev | 60 | 66.7% → **100%** | 7 → **0** | 77.4% → **100%** |

**Zero unsafe approvals on every split.** An unsafe approval is an invoice that should have been held or rejected
but was approved. The baseline made 39 across the four splits.

**What each layer adds** (test split, n = 150)

| Configuration | Accuracy | Unsafe approvals |
|---|---|---|
| Baseline: one model call decides | 67.3% | 24 |
| Agents, simple PO match | 72.7% | 34 |
| + full 3-way match | 80.7% | 21 |
| + GST rules | 86.0% | 12 |
| + policy and fraud service (A2A) | 96.0% | 3 |
| + hidden-instruction guard | 98.0% | **0** |
| + re-check before payment | 98.0% | **0** |

Good extraction alone is not enough: the agents with only a simple PO match read the invoices well (field F1 0.98)
and still approved 34 that should have been stopped, more than the baseline. The unsafe approvals fall only as the
checks are added. The re-check before payment changes nothing on this split; it is there for data that changes
while an invoice waits for approval, such as a PO closed in the meantime. The 3 invoices PayFlow still gets wrong
are held when they could have been approved: a cost in reviewer time, not money.

**Explanations** are graded separately by a model judge, calibrated against human grades
([judge calibration](docs/evals/judge-calibration.md)). They cannot change a decision.

**In CI.** Every push replays the smoke split on recorded model answers and fails on any unsafe approval or an
accuracy drop of more than 3 points.

**Tests.** 295 Python tests (rules, agents, the A2A and MCP services, the API, and integration tests on Postgres,
including one that kills the process with SIGKILL while an invoice waits for approval and resumes it), with 91% line
coverage of `backend/` and `policy_agent/`. Hypothesis properties pin the safety rules. 8 Playwright tests cover the
web flows against a real API, policy service and database. None of them need an API key.

## What broke and how it was fixed

Some of the real bugs from [docs/lessons.md](docs/lessons.md):

- **A crashed check looked like a passed one.** Before paying, PayFlow checks the invoice again. The first version
  paid unless that check said "failed". When the check crashed, it said nothing at all, and the code treated
  silence as a pass. Now payment needs a clear "passed" for the current approval. A test crashes the check and
  confirms nothing gets paid.
- **20 of 60 invoices failed to read on the first live run.** Gemini was overloaded or over its rate limit, and the
  backup model (Groq) then hit its own limit because retries waited only 1–2 seconds. Waiting longer between
  retries and sending fewer calls at once fixed it: 60 of 60 read, and field accuracy went from 0.80 to 0.98.
- **White heading text was flagged as hidden text.** One invoice layout prints the vendor name in white on a dark
  band. A simple "white text is hidden" rule flagged every invoice in that layout. Now white text counts as hidden
  only when it is not sitting on a dark background: no false alarms across 232 invoices.
- **Every finding showed up twice.** The coordinator passed its whole state into each sub-step, and each sub-step
  handed back the coordinator's findings along with its own, so the list grew double. Each sub-step now receives
  only what it needs, and a test counts the findings.
- **The same file could be approved twice.** The duplicate check looked at paid invoices and at invoices waiting
  for approval, but the running app never gave it the waiting ones. Two uploads of one file could both wait and both
  be approved. The check now reads the waiting invoices from the database every time.
- **Every invoice was held because of a wrong address.** In the end-to-end tests the policy service ran on a
  different port but still published its default address, and the main app used that published address. Every
  call failed and every invoice was held. That was safe but wrong. Both sides now use the same address.

## Quickstart

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 and Postgres 17 (or Docker).

```bash
git clone <this repository> payflow && cd payflow
make setup        # Python and web dependencies, .env from .env.example, git hooks
make db seed      # Postgres (Docker, or a local server), migrations, the mock ERP
make dev          # policy service :8001, API :8000, web http://localhost:3000
```

Or with Docker only: `docker compose up --build`, then open http://localhost:3000.

Both run with **no API keys**: `LLM_PROVIDER=fake` answers from the dataset labels, so every sample works offline.
To use real models, put `GEMINI_API_KEY` and/or `GROQ_API_KEY` in `.env` and set `LLM_PROVIDER=auto`.

| Command | What it does |
|---|---|
| `make test` | All Python tests (integration tests use the local Postgres) |
| `make lint` | ruff, formatting, mypy (strict) |
| `make eval-smoke` | The CI gate: 20 invoices on recorded model answers |
| `make e2e` | Playwright against a real API, policy service and web app |
| `make datagen` | Regenerate the 280 invoices and labels (text PDFs are byte-identical on any machine) |

**Configuration.** Everything is read from the environment; [.env.example](.env.example) lists every variable.
Business numbers (tolerances, approval limits, GST rates) live in
[backend/config/policy.yaml](backend/config/policy.yaml) and [backend/config/gst_rates.yaml](backend/config/gst_rates.yaml),
not in code.

**MCP.** The read-only ERP is also an MCP server any client can use: run `make mcp` (or use `/mcp` on the API) and
connect with a bearer token. Setup and a client config are in [docs/mcp.md](docs/mcp.md).

**Deploying.** The live demo runs on free plans with no payment card: Render for the API and the policy service
(one container, two processes, kept awake by an uptime monitor), Neon for Postgres, Vercel for the web app, and a
scheduled GitHub workflow for the nightly reset. Render deploys a commit only after CI passes on it. Steps in
[docs/deployment.md](docs/deployment.md), the reasoning in [ADR 8](docs/adr/0008-free-hosting.md), and a Cloud Run
setup with the services deployed separately in [docs/deployment-cloud-run.md](docs/deployment-cloud-run.md).

## Tech stack

| Layer | Choice |
|---|---|
| Agents | LangGraph 1.x, AsyncPostgresSaver, durable interrupts |
| Models | Gemini 3.5 Flash with Groq as fallback; structured output; offline fake for tests |
| Agent protocols | A2A (a2a-sdk, JSON-RPC) for the policy service; MCP (streamable HTTP) for the ERP |
| API | FastAPI, server-sent events, slowapi rate limits, HMAC approver tokens |
| Data | Postgres 17, SQLAlchemy 2, Alembic; Decimal for every amount |
| Documents | pdfplumber, pypdfium2, Pillow; reportlab for the generator |
| Web | Next.js 16, React 19, Tailwind 4, Radix, Recharts, react-pdf |
| Observability | Langfuse traces across the API and the policy service; structured JSON logs |
| Quality | pytest, Hypothesis, Playwright, ruff, mypy strict, gitleaks |
| Deploy | Render (API and policy), Neon Postgres, Vercel; Cloud Run scripts as an alternative |

## Project structure

```
backend/
  agents/       coordinator graph and the agents (extraction, reconciliation, policy client, decision, approval)
  rules/        3-way match, GST, GSTIN and decision rules: pure functions, no I/O
  config/       policy.yaml and gst_rates.yaml
  mcp_erp/      the read-only ERP MCP server and client
  llm/          Gemini / Groq providers, fallback chain, cache, record/replay, the offline fake
  guardrails/   upload validation, hidden-text scan, payment safety checks
  app/          FastAPI app, run service, auth, limits, budget, Ask
  db/           models, migrations, seed
  datagen/      the synthetic company and invoice generator
policy_agent/   the A2A policy and fraud service
evals/          dataset labels, metrics, runner, judge, recorded responses, results
frontend/       Next.js app and Playwright tests
infra/          Dockerfiles, smoke test, deployment scripts
docs/           ADRs, API, deployment, evals, guardrails, observability, lessons
```

## Limitations

- **Synthetic data.** All companies, vendors, invoices and bank accounts are generated. The rules and the generator
  were written by the same person; the unseen-layout and adversarial splits are only a partial answer to that.
- **Mock ERP.** A small Postgres schema standing in for Tally, SAP or Zoho Books, not an integration with any of them.
- **Simulated payments.** "Scheduled" means a row in a payments table. Nothing talks to a bank.
- **Advisory GST checks.** The rate table covers the HSN codes in the mock item master and is dated; it is not a
  complete or authoritative GST reference, and nothing here is tax advice.
- **Demo sign-in.** Approvers are two shared demo accounts so the two-person rule can be tried.

This is a portfolio project, not a product. Do not upload real or confidential invoices to the demo.

## Roadmap

- Hand-made invoices from real-world layouts as a fourth evaluation set.
- Vendor master changes (new bank accounts, GSTIN updates) as their own approval flow.
- TDS deduction checks and e-invoice IRN / QR verification.
- A connector for one real ERP (Tally or Zoho Books) behind the same MCP tools.

## License

[MIT](LICENSE)
