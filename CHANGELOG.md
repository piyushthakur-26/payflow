# Changelog

All notable changes. Dates are IST.

## [Unreleased]

### Changed
- Test-split results rerun with fewer parallel model calls. The earlier run lost 52 of 150 invoices to free-tier rate
  limits; this one had none. PayFlow: 98.0% accuracy, 0 unsafe approvals. Baseline: 67.3%, 24 unsafe approvals.
  The README, the evals page and its screenshot carry the new numbers.
- README: shortened to the project's own design, results and lessons.

## [1.0.1] - 2026-12-21

### Fixed
- The API reported version 0.2.0 and the Python and web packages carried two other numbers. All three are now the
  release version, and a test keeps them equal.

## [1.0.0] - 2026-12-21

The full system, deployed: web app, API, evaluation in CI, and a live demo on free hosting at
https://payflow-ap.vercel.app.

### Added
- Recorded model answers for the six demo samples, so a sample replays in a fraction of a second without a model
  call and keeps working after the daily model budget is spent.
- Web app (Next.js 16): live processing view with each agent's step as it finishes, invoice detail with the original
  document and the 3-way match, GST, policy, timeline and audit tabs, approval inbox with demo sign-in, dashboard,
  invoice list, Ask, eval results and a how-it-works page. Dark and light themes; Indian number formatting.
- Playwright end-to-end tests against a real API, policy service and Postgres, run in CI.
- Docker images for the API, policy service and web app (multi-stage, non-root, healthchecks) and a
  `docker compose` stack that runs without API keys.
- `infra/smoke.sh`, an end-to-end smoke test for a running stack.
- Free hosting for the live demo: the API and the policy service in one Render container, kept awake by a
  database-free `/ping`, uploads stored in Postgres, migrations at start, deploys only after CI passes, and a
  nightly reset as a scheduled GitHub workflow.
- Deployment scripts for Cloud Run as an alternative (needs billing): idempotent setup, a tag-triggered deploy
  workflow with keyless GCP access, migrations and the daily reset as Cloud Run jobs.
- FastAPI service: processing with server-sent events, invoice list and detail, approvals with signed approver
  tokens, dashboard metrics, Ask, eval results, and the ERP MCP server at `/mcp`.
- Evals: smoke gate in CI on recorded model responses, ablation table, model-judged explanations with a
  calibration procedure.
- Langfuse tracing across agent steps, model calls, MCP tools and the A2A hop.
- Guardrails: upload validation, payment safety checks, redacted structured logs, rate limits and a daily model
  budget.

### Fixed
- Recorded sample answers made from the in-memory ERP did not match the live service, which reads quantities from
  Postgres with their column's scale; samples are now recorded through the service's own ERP path.
- Scanned invoices rasterise differently on Linux and macOS, so tests and the CI eval gate no longer depend on
  their bytes (the gate's three scans are pinned), and CI now generates the invoices it evaluates.
- The single-container image's start script was outside the Docker build context.
- The checkpointer held one Postgres connection for the life of the process, which breaks when a serverless
  database suspends while the API stays up; it now uses a small pool that tests connections before use.
- Demo samples skipped the daily model budget even when no recorded answers existed for them.
- The policy service's dependency group lacked FastAPI, so its slim image would not have started.
- A token test failed about once in 64 runs because its tampered signature was sometimes the original.

## [0.1.0] - 2026-12-19

The pipeline end to end, with durable human approval.

### Added
- Mock ERP and a deterministic generator for 280 labelled invoices in six layouts and 32 scenarios.
- Extraction agent (Gemini, Groq fallback) with targeted re-reads of suspect fields.
- Full 3-way match and GST rules as pure functions, with Hypothesis properties.
- Read-only ERP over MCP.
- Coordinator graph with extraction and reconciliation sub-graphs, run limits and fail-closed steps.
- Policy and fraud checks as a separate A2A service with a versioned contract.
- Durable approvals: LangGraph interrupts in Postgres, two distinct approvers above the limit, a re-check against
  current ERP data before any payment, and a kill-and-resume test.
- Single-prompt baseline and the first evaluation runs.

[Unreleased]: https://github.com/piyushthakur-26/payflow/compare/v1.0.1...HEAD
[1.0.1]: https://github.com/piyushthakur-26/payflow/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/piyushthakur-26/payflow/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/piyushthakur-26/payflow/releases/tag/v0.1.0
