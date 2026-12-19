# 7. An eval gate in CI: zero unsafe approvals

Status: accepted

## Context
Unit tests check each rule; they do not show that a prompt change, a model upgrade or a refactor of the graph still
produces the right decisions on whole invoices. Running real models in CI would need keys, cost money and give
results that vary from run to run.

## Decision
Every push and pull request replays a 20-invoice smoke split against recorded model responses
(`evals/recordings/`, `--llm replay`). The build fails if any invoice that should be held or rejected is approved,
or if decision accuracy falls more than 3 points below `evals/results/gate_reference.json`. Replay needs no keys and
gives the same answer every time; a prompt or schema change that alters what is sent to the model makes the
recording miss, which fails loudly instead of silently calling a model.

The full splits (dev, test, unseen layouts, adversarial), the baseline and the ablation run on demand with real
keys (`.github/workflows/evals.yml`) and are uploaded as an artifact, not committed by the workflow.

## Consequences
- "Zero unsafe approvals" is a build requirement, not a claim in the README.
- Changing a prompt means re-recording the smoke responses (`python -m evals.run --split smoke --llm record`) and
  reviewing the diff, which makes model-facing changes visible in review.
- The gate covers 20 invoices; the headline numbers come from the 150-invoice test split, run outside CI.
