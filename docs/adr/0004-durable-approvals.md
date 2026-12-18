# 4. Human approval pauses the graph; the state lives in the Postgres checkpointer

Status: accepted

## Context
A held invoice can wait days for a person. The process that started the run will be redeployed, scaled to zero or
killed long before then. The approval must continue the same run (same findings, same decision, same timeline),
two approvers must be enforced above the dual-control limit, and nothing may be posted or paid on stale data.

## Decision
- The approval step calls LangGraph's `interrupt()`. The graph is compiled with `AsyncPostgresSaver`, so the run's
  state is in Postgres after every step and no process holds it. The approval API resumes the run by its id
  (`Command(resume=action)`) from whichever process receives the request.
- Dependencies (ERP session, A2A client, model, ledger) are passed as LangGraph runtime context, never stored in the
  state, so a resumed run gets fresh connections.
- An approval names the approver, role, action (approve, reject, request information) and comment. Each one is
  stored in `approvals` and in the append-only `audit_log`. Above `dual_approval_limit_inr` two different people
  must approve. The API refuses a second approval from the same person, and the graph refuses it again on its own.
- Before anything is posted, a re-check runs again on fresh ERP data: vendor still active, PO still open, 3-way
  match with the latest ledger, and the policy agent (duplicates may have been paid meanwhile). Anything new reopens
  the invoice: the decision is recomputed, the approval round goes up, and earlier approvals stop counting. A
  re-check that fails to run counts as failed. Auto-approved invoices go through the same re-check.
- Posting and payment scheduling are done by the coordinator, not by an agent or a tool, and are idempotent by run
  (migration 0002), so retrying the last step cannot post twice. Approving a bank-detail change records the account
  as approved in the vendor master.

## Consequences
- `tests/integration/test_durable_hitl.py` starts a run in one process, kills it with SIGKILL while it waits, and
  approves it from a new process; the invoice is posted and the payment scheduled.
- Every run needs a checkpointer, including evals and tests (in-memory there).
- LangGraph runs the interrupted node again from its start on resume, so the approval node does nothing with side
  effects before `interrupt()`.
- The checkpoint tables are LangGraph's own (`saver.setup()`); Alembic ignores them.
