# 5. Checks can only make a decision stricter

Status: accepted

## Context
Several independent checks look at each invoice: extraction completeness, the 3-way match, GST, the policy and
fraud service, the document scan, and later a re-check before payment. If any of them could relax another's
verdict, one buggy or manipulated check could approve an invoice that another check had stopped. And every check
can fail: a model times out, the policy service is down, a node raises.

## Decision
Decisions are ordered APPROVE < HOLD < REJECT. The decision starts at APPROVE and every finding can only move it
towards REJECT (`backend/rules/decision.py`). A check adds findings; nothing removes one. When an invoice is decided
again (after a person asks for information, or after a failed re-check), the new decision is merged with the old
one and the stricter wins (`merge_decisions` in `backend/guardrails/safety.py`).

Failure closes towards a person, never towards payment:
- any exception in a node becomes a hold-severity finding (`INTERNAL_ERROR` or the node's own code);
- an unreachable, slow or off-contract policy service becomes `POLICY_SERVICE_UNAVAILABLE`;
- a document the model could not read becomes `EXTRACTION_FAILED`;
- payment is scheduled only on an explicit, passing re-check for the current approval round, with enough distinct
  approvers (`payment_blockers`). A missing result is treated as a failure, not a pass.

## Consequences
- Hypothesis properties pin the rule: adding findings never makes a decision less strict; any blocking finding
  prevents approval; amounts above the limits always need people; a run is payable only with enough distinct
  approvals and a passing current re-check (`backend/tests/unit/test_safety.py`).
- Outages cost throughput, not money. In the ablation, 52 of 150 test invoices hit free-tier rate limits; every one
  was held, so accuracy dropped while unsafe approvals stayed at 0.
- A false hold is the accepted price of a missed problem. The report tracks false holds separately so the cost is
  visible.
