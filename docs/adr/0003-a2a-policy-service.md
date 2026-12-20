# 3. Policy and fraud checks run in a separate A2A service

Status: accepted

## Context
Fraud and policy rules (duplicates, bank-detail changes, outliers, split invoices, injection) change on a different
schedule from the matching pipeline, and in a real AP team they belong to a different owner (internal control).
They should be deployable, auditable and testable on their own, and the pipeline must not be able to skip them.

## Decision
The checks live in `policy_agent/` and run as their own service speaking A2A (protocol 1.0, a2a-sdk 1.4,
JSON-RPC binding). The Agent Card at `/.well-known/agent-card.json` is public and describes one skill,
`check_invoice_policy`, and a bearer-token security scheme; the JSON-RPC endpoint needs `A2A_SHARED_TOKEN`.
The coordinator discovers the agent from its card, checks the card offers the skill, and sends one data part holding
a `PolicyRequest`; the answer is one data part holding a `PolicyResponse` (`policy_agent/contract.py`, versioned).
The service is stateless and has no model and no database: the coordinator sends everything it needs.

The coordinator does not trust the answer blindly. It must match the contract version and the request id, and every
finding must carry a policy reason code and the policy source. Anything else (unreachable service, timeout, 401,
malformed or off-contract answer) becomes `POLICY_SERVICE_UNAVAILABLE`, a hold. The agent can only add findings;
it has no way to remove a finding from another agent or to approve.

## Consequences
- "Service down → HOLD" is tested with an unreachable port, a slow agent, a wrong token, an answer for another
  request, an old contract version and an agent that returns a foreign reason code.
- Evals and component tests run the real A2A server in-process (ASGI transport), so the protocol path is the one
  production uses; unit tests call the same checks without the hop.
- Money crosses the wire as strings: A2A data parts are protobuf Values, which would turn numbers into doubles.
- One extra network call per invoice (a few ms; on loopback in the free-hosting demo, one network hop when deployed separately).
