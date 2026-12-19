"""The coordinator graph: routes one invoice through the agents and decides where it ends.

    ingest -> extraction (sub-graph) -> reconciliation (sub-graph) -> policy (A2A) -> decide -> explain
        \\________________\\______________________________________/^
    explain -> APPROVE: recheck -> schedule
            -> HOLD:    request_approval -> approval (waits for people) -> recheck -> schedule
            -> REJECT:  finalize
    recheck finds something new -> reopen -> request_approval (or finalize if it is now a REJECT)

When there is nothing for the next agent to work on (an unreadable file, no extraction) the coordinator routes
straight to the decision, which holds with the reason already recorded. Agents share typed state only.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer, Command

from backend.agents.approval import (
    approval_node,
    recheck_node,
    reopen_node,
    request_approval_node,
    route_after_approval,
    route_after_recheck,
    route_after_reopen,
    route_after_schedule,
    schedule_node,
)
from backend.agents.common import agent_step
from backend.agents.context import RunContext
from backend.agents.decision import decide_node, explain_node
from backend.agents.extraction import build_extraction_graph
from backend.agents.ingest import ingest_node
from backend.agents.policy import policy_node
from backend.agents.reconciliation import build_reconciliation_graph
from backend.agents.state import InvoiceState
from backend.rules.models import Finding, ReasonCode

log = logging.getLogger(__name__)

# Statuses a run moves through. Only "scheduled" and "rejected" are final; "approved" is final when there is no
# ledger to post to (evals) or the vendor still has to be onboarded.
ACTIVE_STATUSES = ("processing", "awaiting_approval", "info_requested")
FINAL_STATUSES = ("approved", "scheduled", "rejected")


@agent_step("finalize", "coordinator")
async def finalize_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    """The rejected end: the decision was REJECT, or a person rejected a held invoice."""
    by_person = state.get("last_action") == "reject"
    await ctx.sink.audit(state["run_id"], ctx.actor, "rejected",
                         {"by": "approver" if by_person else "rules", "reasons": state["decision"]["reason_codes"]})  # fmt: skip
    await ctx.sink.save_result(state["run_id"], {**state, "status": "rejected"})
    return {"status": "rejected"}


def route_after_ingest(state: InvoiceState) -> str:
    return "extraction" if state.get("sha256") else "decide"


def route_after_extraction(state: InvoiceState) -> str:
    return "reconciliation" if state.get("extracted") else "decide"


def route_after_decision(state: InvoiceState) -> str:
    return {"APPROVE": "recheck", "HOLD": "request_approval"}.get(state["decision"]["decision"], "finalize")


def build_graph(checkpointer: Checkpointer = None) -> CompiledStateGraph[InvoiceState, RunContext, Any, Any]:
    g = StateGraph(InvoiceState, context_schema=RunContext)
    g.add_node("ingest", ingest_node)
    g.add_node("extraction", build_extraction_graph())
    g.add_node("reconciliation", build_reconciliation_graph())
    g.add_node("policy", policy_node)
    g.add_node("decide", decide_node)
    g.add_node("explain", explain_node)
    g.add_node("request_approval", request_approval_node)
    g.add_node("approval", approval_node)
    g.add_node("recheck", recheck_node)
    g.add_node("reopen", reopen_node)
    g.add_node("schedule", schedule_node)
    g.add_node("finalize", finalize_node)
    g.add_edge(START, "ingest")
    g.add_conditional_edges("ingest", route_after_ingest, ["extraction", "decide"])
    g.add_conditional_edges("extraction", route_after_extraction, ["reconciliation", "decide"])
    g.add_edge("reconciliation", "policy")
    g.add_edge("policy", "decide")
    g.add_edge("decide", "explain")
    g.add_conditional_edges("explain", route_after_decision, ["recheck", "request_approval", "finalize"])
    g.add_edge("request_approval", "approval")
    g.add_conditional_edges("approval", route_after_approval, ["approval", "recheck", "finalize"])
    g.add_conditional_edges("recheck", route_after_recheck, ["schedule", "reopen"])
    g.add_conditional_edges("reopen", route_after_reopen, ["request_approval", "finalize"])
    g.add_conditional_edges("schedule", route_after_schedule, {"end": END, "reopen": "reopen"})
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


def run_config(run_id: str, ctx: RunContext) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": ctx.policy.runtime.recursion_limit}


async def stream_invoice(
    graph: Any, state: dict[str, Any], ctx: RunContext, *, resume: Command[Any] | None = None
) -> AsyncIterator[dict[str, Any]]:
    """Run (or resume) one invoice, yielding the timeline as it happens: `{"type": "step", ...}` events from the
    agents, then one `{"type": "result", "state": ...}`.

    Anything that escapes the nodes (the step limit, a checkpointer failure) still ends in a recorded HOLD, never in
    an exception that leaves the invoice without a decision.
    """
    run_id = state["run_id"]
    final: dict[str, Any] = dict(state)
    try:
        payload: Any = resume if resume is not None else state
        # subgraphs=True: the extraction and reconciliation agents' steps are part of the timeline too.
        async for namespace, mode, chunk in graph.astream(
            payload, run_config(run_id, ctx), context=ctx, stream_mode=["custom", "values"], subgraphs=True
        ):
            if mode == "custom":
                yield chunk
            elif not namespace:  # the coordinator's own state, not a sub-graph's
                final = chunk
        snapshot = await graph.aget_state(run_config(run_id, ctx))
        if any(task.interrupts for task in snapshot.tasks):
            final = {**final, "__interrupt__": [i.value for t in snapshot.tasks for i in t.interrupts]}
    except Exception as err:
        if resume is not None:
            raise
        log.exception("run failed", extra={"run_id": run_id})
        finding = Finding.of(
            ReasonCode.INTERNAL_ERROR, f"The run stopped: {type(err).__name__}.", "coordinator"
        )
        final = {
            **state,
            "decision": {"decision": "HOLD", "reason_codes": [ReasonCode.INTERNAL_ERROR.value],
                         "required_approvers": 1, "findings": [finding.model_dump(mode="json")]},
            "status": "awaiting_approval",
        }  # fmt: skip
        await ctx.sink.audit(
            run_id, ctx.actor, "decision", {"decision": "HOLD", "reasons": ["INTERNAL_ERROR"]}
        )
        await ctx.sink.save_result(run_id, final)
    yield {"type": "result", "state": final}


async def run_invoice(graph: Any, state: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    """`stream_invoice` without the timeline: the final state."""
    final: dict[str, Any] = {}
    async for event in stream_invoice(graph, state, ctx):
        if event["type"] == "result":
            final = event["state"]
    return final


class ResumeFailed(RuntimeError):
    """Resuming a run failed outside the nodes. The checkpoint is unchanged: the run still waits for approval."""


async def resume_invoice(graph: Any, run_id: str, action: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    """Continue a run paused at the approval step with a person's action (see `ApprovalAction`).

    Works in any process: the state comes from the checkpointer, the dependencies from `ctx`. A failure here leaves
    the last checkpoint in place, so nothing is posted or paid and the action can be sent again.
    """
    try:
        out: dict[str, Any] = await graph.ainvoke(
            Command(resume=action), run_config(run_id, ctx), context=ctx
        )
        return out
    except Exception as err:
        log.exception("resume failed", extra={"run_id": run_id})
        await ctx.sink.audit(run_id, action.get("approver", ctx.actor), "resume_failed",
                             {"error": type(err).__name__, "action": action.get("action")})  # fmt: skip
        raise ResumeFailed(f"could not resume {run_id}: {type(err).__name__}") from err


async def pending_approval(graph: Any, run_id: str, ctx: RunContext) -> dict[str, Any] | None:
    """The interrupt payload a paused run is waiting on, or None if it is not waiting."""
    snapshot = await graph.aget_state(run_config(run_id, ctx))
    for task in snapshot.tasks:
        for intr in task.interrupts:
            value: dict[str, Any] = intr.value
            return value
    return None
