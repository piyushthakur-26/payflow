# Changelog

All notable changes. Dates are IST.

## [Unreleased]

### Added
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

[Unreleased]: https://github.com/piyushthakur-26/payflow/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/piyushthakur-26/payflow/releases/tag/v0.1.0
