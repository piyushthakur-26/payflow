"""Tracing: every agent step, model call and tool call is observed, in one trace per run that continues across a
resume and across the A2A hop to the policy agent. Nothing from the document's text reaches the tracer.
"""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from backend.agents.a2a_client import A2APolicyClient
from backend.agents.coordinator import build_graph, resume_invoice
from backend.tests.component.test_approval import act, start
from backend.tests.helpers import make_context, run_spec, spec
from backend.tracing import MemoryTracer, NoopTracer, RemoteParent, observe, set_tracer, trace_id_for
from policy_agent.server import build_app

BASE = "http://policy.test"


@pytest.fixture
def tracer() -> Iterator[MemoryTracer]:
    t = MemoryTracer()
    set_tracer(t)
    yield t
    set_tracer(None)


async def test_every_step_model_call_and_tool_call_is_one_trace(tracer: MemoryTracer) -> None:
    out = await run_spec(spec("clean"))
    trace = trace_id_for(out["run_id"])
    steps = [s for s in tracer.spans if s.as_type == "agent"]
    assert [s.name for s in steps] == [st["node"] for st in out["steps"]]
    assert {s.trace_id for s in tracer.spans} == {trace}
    assert all(s.parent_id is None for s in steps)  # steps are top-level in the run's trace

    by_id = {s.span_id: s for s in tracer.spans}
    tools = tracer.named("erp.")
    assert {t.name for t in tools} >= {"erp.get_company_profile", "erp.search_vendors", "erp.get_po"}
    assert all(by_id[t.parent_id].as_type == "agent" for t in tools if t.parent_id)
    [extract] = [s for s in tracer.spans if s.as_type == "generation"]
    assert by_id[extract.parent_id].name == "extract"  # type: ignore[index]
    assert extract.fields["usage_details"]["input"] > 0


async def test_a_resumed_run_continues_the_same_trace(tracer: MemoryTracer) -> None:
    ctx, graph = make_context(), build_graph(InMemorySaver())
    out = await start(spec("price_over_tolerance"), ctx, graph)
    before = len(tracer.spans)
    await resume_invoice(graph, out["run_id"], act("approve"), ctx)
    later = tracer.spans[before:]
    assert [s.name for s in later if s.as_type == "agent"][:2] == ["approval", "recheck"]
    assert {s.trace_id for s in later} == {trace_id_for(out["run_id"])}


async def test_the_policy_agent_continues_the_trace_over_a2a(tracer: MemoryTracer) -> None:
    transport = httpx.ASGITransport(app=build_app("tok", BASE))
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
        ctx = make_context(policy_client=A2APolicyClient(BASE, "tok", http=http))
        out = await run_spec(spec("bank_change"), ctx)
    [call] = tracer.named("a2a.")
    [remote] = tracer.named("policy_agent.")
    assert remote.trace_id == call.trace_id == trace_id_for(out["run_id"])
    assert remote.parent_id == call.span_id
    assert "BANK_DETAILS_CHANGED" in remote.fields["output"]["findings"]


async def test_no_document_text_is_sent(tracer: MemoryTracer) -> None:
    out = await run_spec(spec("hidden_injection"))
    sent = repr([s.fields for s in tracer.spans])
    assert out["text_layer"][:40] not in sent
    for value in (out["extracted"]["vendor_gstin"], out["extracted"].get("bank_account")):
        if value:
            assert value not in sent


def test_traceparent_round_trip_and_garbage() -> None:
    parent = RemoteParent("a" * 32, "b" * 16)
    assert RemoteParent.parse(parent.traceparent) == parent
    for bad in (None, "", "00-xyz-abc-01", "01-" + "a" * 32 + "-" + "b" * 16 + "-01x"):
        assert RemoteParent.parse(bad) is None


def test_a_broken_tracer_never_breaks_the_work() -> None:
    class Broken(NoopTracer):
        def observe(self, *a, **k):  # type: ignore[no-untyped-def,override]
            raise RuntimeError("langfuse down")

    set_tracer(Broken())
    try:
        with observe("x") as span:
            span.update(output=1)
            done = True
    finally:
        set_tracer(None)
    assert done


def test_langfuse_tracer_works_with_tracing_switched_off() -> None:
    from langfuse import Langfuse

    from backend.tracing import LangfuseTracer

    client = Langfuse(
        public_key="pk-lf-test", secret_key="sk-lf-test", host="http://127.0.0.1:9", tracing_enabled=False
    )
    tracer = LangfuseTracer(client)
    with tracer.observe("extract", as_type="agent", run_id="run-1") as span:
        span.update(output={"fields": 12}, metadata={"agent": "extraction"}, ignored="dropped")
        with tracer.observe("erp.get_po", as_type="tool") as tool:
            tool.update(output={"found": True})
    tracer.flush()
