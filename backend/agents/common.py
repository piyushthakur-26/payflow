"""Node plumbing shared by all agents: timing, the step timeline, streaming events and fail-closed errors."""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.errors import GraphBubbleUp
from langgraph.runtime import Runtime

from backend.agents.context import RunContext
from backend.app import logs
from backend.llm.chain import estimate_cost_inr
from backend.rules.models import Finding, ReasonCode
from backend.tracing import observe

log = logging.getLogger(__name__)

# Nodes take the state of whichever graph they belong to (coordinator or a sub-graph).
NodeFn = Callable[[Any, RunContext], Awaitable[dict[str, Any]]]
# LangGraph passes the runtime as a keyword-only argument named `runtime`.
GraphNode = Callable[..., Awaitable[dict[str, Any]]]


def emit(runtime: Runtime[RunContext], event: dict[str, Any]) -> None:
    """Send a custom stream event (the UI's live timeline); a no-op when nobody is streaming."""
    writer = runtime.stream_writer
    if writer is not None:
        with contextlib.suppress(RuntimeError):
            writer(event)


def agent_step(
    name: str, agent: str, *, on_error: ReasonCode = ReasonCode.INTERNAL_ERROR, loop_guard: bool = True
) -> Callable[[NodeFn], GraphNode]:
    """Wrap a node: loop guard, per-node timeout, timeline entry, usage accounting and fail-closed errors.

    An unexpected error becomes a hold-severity finding (`on_error`) instead of crashing the run: the invoice ends in
    HOLD with a reason, never in APPROVE. LangGraph's own control-flow exceptions (interrupts) pass through.
    A node entered more than `max_node_visits` times in one (sub-)graph does not run again: routing bugs and
    model-driven retry loops end in a hold instead of spending the token budget. Human-driven steps (approval)
    opt out: a reviewer may ask for information any number of times.
    """

    def wrap(fn: NodeFn) -> GraphNode:
        # `state` is typed as a plain dict on purpose: LangGraph filters a node's input to the keys of its first
        # parameter's TypedDict, which would hide a sub-graph's own keys (e.g. extraction's `suspects`).
        async def node(state: dict[str, Any], *, runtime: Runtime[RunContext]) -> dict[str, Any]:
            ctx = runtime.context
            run_id = state.get("run_id", "")
            started = dt.datetime.now(dt.UTC)
            t0 = time.perf_counter()
            calls_before = len(ctx.meter.calls)
            emit(runtime, {"type": "step", "node": name, "agent": agent, "status": "running"})
            status, error = "ok", None
            visits = state.get("node_visits", []).count(name)
            logs.run_id.set(run_id or None)
            with observe(name, as_type="agent", run_id=run_id or None, metadata={"agent": agent}) as span:
                try:
                    if loop_guard and visits >= ctx.policy.runtime.max_node_visits:
                        status, error = "error", f"{name} entered {visits + 1} times: loop stopped"
                        update = {"findings": [_error_finding(ReasonCode.INTERNAL_ERROR, error, name)]}
                    else:
                        update = await asyncio.wait_for(fn(state, ctx), timeout=ctx.timeout_s)
                except GraphBubbleUp:
                    span.update(output={"paused": "waiting for a person"})
                    raise
                except TimeoutError:
                    status, error = "error", f"{name} timed out after {ctx.timeout_s:.0f}s"
                    update = {"findings": [_error_finding(on_error, error, name)]}
                except Exception as err:
                    log.exception("node failed", extra={"node": name, "run_id": run_id})
                    status, error = "error", f"{name} failed: {type(err).__name__}"
                    update = {"findings": [_error_finding(on_error, error, name)]}
                span.update(
                    output=logs.redact_value(update.get("_detail", {})),
                    metadata={"agent": agent, "findings": [f["code"] for f in update.get("findings", [])]},
                    **({"level": "ERROR", "status_message": error} if error else {}),
                )
            calls = ctx.meter.calls[calls_before:]
            step: dict[str, Any] = {
                "node": name,
                "agent": agent,
                "status": status,
                "started_at": started.isoformat(),
                "duration_ms": round((time.perf_counter() - t0) * 1000),
                "tokens_in": sum(c.input_tokens for c in calls),
                "tokens_out": sum(c.output_tokens for c in calls),
                "cost_inr": round(sum(estimate_cost_inr(c) for c in calls), 4),
                "llm_calls": [f"{c.provider}:{c.model}" for c in calls],
                "detail": update.pop("_detail", {}),
            }
            if error:
                step["detail"]["error"] = error
            await ctx.sink.step(run_id, step)
            emit(runtime, {"type": "step", **step})
            return {**update, "steps": [step], "node_visits": [name]}

        node.__name__ = name
        return node

    return wrap


def _error_finding(code: ReasonCode, message: str, node: str) -> dict[str, Any]:
    return Finding.of(code, message, node).model_dump(mode="json")


def findings_json(findings: list[Finding]) -> list[dict[str, Any]]:
    return [f.model_dump(mode="json") for f in findings]
