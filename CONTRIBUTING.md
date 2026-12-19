# Contributing

Thanks for taking a look. Issues and pull requests are welcome.

## Set up

```bash
make setup     # Python (uv) and web (npm) dependencies, .env, git hooks
make db seed   # Postgres, migrations, the mock ERP
make test      # everything runs offline with the fake model; no API keys needed
```

## Before opening a pull request

- `make lint` (ruff, formatting, mypy strict) and `make test` pass.
- For web changes: `cd frontend && npm run lint && npm run typecheck`, and `make e2e` if you touched a flow.
- If you changed a prompt, a schema sent to the model or the decision rules, run `make eval-smoke`. A prompt change
  makes the recorded responses miss; re-record with `python -m evals.run --split smoke --llm record` (needs a key)
  and include the new recordings, so the change is visible in review.
- One concern per pull request, with a commit message that says why.

## Rules the code keeps

These are design decisions, not style preferences; a change that breaks one will be asked to change.

- **The model reads and explains; code decides.** No decision, threshold or arithmetic in a prompt.
- **Checks only make a decision stricter.** A check adds findings; nothing removes one. Errors become holds.
- **No business numbers in code.** Tolerances, limits and rates go in `backend/config/*.yaml`.
- **Money is `Decimal`.** Never `float`, including in JSON (amounts travel as strings).
- **The ERP is read-only to agents.** New ERP access is a new read tool in `backend/mcp_erp`.

## Layout

See [README.md](README.md#project-structure). Rules are in `backend/rules` (pure functions, unit-tested), agents in
`backend/agents`, the A2A service in `policy_agent`, evaluation in `evals`.
