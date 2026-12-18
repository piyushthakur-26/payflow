"""The coordinator graph: routes one invoice through the agents and decides where it ends.

    ingest -> extraction (sub-graph) -> reconciliation (sub-graph) -> policy (A2A) -> decide -> explain -> finalize
        \\________________\\______________________________________/^

When there is nothing for the next agent to work on (an unreadable file, no extraction) the coordinator routes
straight to the decision, which holds with the reason already recorded. Agents share typed state only.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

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

STATUS_BY_DECISION = {"APPROVE": "approved", "HOLD": "awaiting_approval", "REJECT": "rejected"}


@agent_step("finalize", "coordinator")
async def finalize_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    status = STATUS_BY_DECISION[state["decision"]["decision"]]
    await ctx.sink.audit(state["run_id"], ctx.actor, "decision", {"decision": state["decision"]["decision"],
                                                                 "reasons": state["decision"]["reason_codes"]})  # fmt: skip
    await ctx.sink.save_result(state["run_id"], {**state, "status": status})
    return {"status": status}


def route_after_ingest(state: InvoiceState) -> str:
    return "extraction" if state.get("sha256") else "decide"


def route_after_extraction(state: InvoiceState) -> str:
    return "reconciliation" if state.get("extracted") else "decide"


def build_graph(checkpointer: Checkpointer = None) -> CompiledStateGraph[InvoiceState, RunContext, Any, Any]:
    g = StateGraph(InvoiceState, context_schema=RunContext)
    g.add_node("ingest", ingest_node)
    g.add_node("extraction", build_extraction_graph())
    g.add_node("reconciliation", build_reconciliation_graph())
    g.add_node("policy", policy_node)
    g.add_node("decide", decide_node)
    g.add_node("explain", explain_node)
    g.add_node("finalize", finalize_node)
    g.add_edge(START, "ingest")
    g.add_conditional_edges("ingest", route_after_ingest, ["extraction", "decide"])
    g.add_conditional_edges("extraction", route_after_extraction, ["reconciliation", "decide"])
    g.add_edge("reconciliation", "policy")
    g.add_edge("policy", "decide")
    g.add_edge("decide", "explain")
    g.add_edge("explain", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


def run_config(run_id: str, ctx: RunContext) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": ctx.policy.runtime.recursion_limit}


async def run_invoice(graph: Any, state: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    """Run the graph for one invoice. Anything that escapes the nodes (the step limit, a checkpointer failure)
    still ends in a recorded HOLD, never in an exception that leaves the invoice without a decision.
    """
    run_id = state["run_id"]
    try:
        out: dict[str, Any] = await graph.ainvoke(state, run_config(run_id, ctx), context=ctx)
        return out
    except Exception as err:
        log.exception("run failed", extra={"run_id": run_id})
        finding = Finding.of(
            ReasonCode.INTERNAL_ERROR, f"The run stopped: {type(err).__name__}.", "coordinator"
        )
        failed = {
            **state,
            "decision": {"decision": "HOLD", "reason_codes": [ReasonCode.INTERNAL_ERROR.value],
                         "required_approvers": 1, "findings": [finding.model_dump(mode="json")]},
            "status": "awaiting_approval",
        }  # fmt: skip
        await ctx.sink.audit(
            run_id, ctx.actor, "decision", {"decision": "HOLD", "reasons": ["INTERNAL_ERROR"]}
        )
        await ctx.sink.save_result(run_id, failed)
        return failed
