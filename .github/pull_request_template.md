## Why

## What changed

## How it was checked
- [ ] `make lint` and `make test`
- [ ] `make eval-smoke` (if prompts, model schemas or decision rules changed)
- [ ] `make e2e` (if a web flow changed)

## Safety
- [ ] No check can now relax a decision, and errors still end in a hold
- [ ] No new business numbers in code (they belong in `backend/config`)
