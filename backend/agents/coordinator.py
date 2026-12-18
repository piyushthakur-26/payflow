"""The coordinator graph: routes one invoice through the agents and decides where it ends."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer

from backend.agents.common import agent_step
from backend.agents.context import RunContext
from backend.agents.decision import decide_node, explain_node
from backend.agents.extraction import extract_node
from backend.agents.ingest import ingest_node
from backend.agents.reconciliation import reconcile_node
from backend.agents.state import InvoiceState

STATUS_BY_DECISION = {"APPROVE": "approved", "HOLD": "awaiting_approval", "REJECT": "rejected"}


@agent_step("finalize", "coordinator")
async def finalize_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    status = STATUS_BY_DECISION[state["decision"]["decision"]]
    await ctx.sink.audit(state["run_id"], ctx.actor, "decision", {"decision": state["decision"]["decision"],
                                                                 "reasons": state["decision"]["reason_codes"]})  # fmt: skip
    await ctx.sink.save_result(state["run_id"], {**state, "status": status})
    return {"status": status}


def build_graph(checkpointer: Checkpointer = None) -> CompiledStateGraph[InvoiceState, RunContext, Any, Any]:
    g = StateGraph(InvoiceState, context_schema=RunContext)
    g.add_node("ingest", ingest_node)
    g.add_node("extract", extract_node)
    g.add_node("reconcile", reconcile_node)
    g.add_node("decide", decide_node)
    g.add_node("explain", explain_node)
    g.add_node("finalize", finalize_node)
    g.add_edge(START, "ingest")
    g.add_edge("ingest", "extract")
    g.add_edge("extract", "reconcile")
    g.add_edge("reconcile", "decide")
    g.add_edge("decide", "explain")
    g.add_edge("explain", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)
