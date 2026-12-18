"""The coordinator graph end to end with the FakeLLM: decisions, the timeline and fail-closed behaviour."""

from backend.llm.fake import FakeLLM
from backend.tests.helpers import make_context, run_spec, spec


async def test_clean_invoice_is_approved_with_a_full_timeline() -> None:
    s = next(x for x in [spec("clean", nth=i) for i in range(6)] if x.expected_decision.value == "APPROVE")
    ctx = make_context()
    out = await run_spec(s, ctx)
    assert out["decision"]["decision"] == "APPROVE"
    assert out["status"] == "approved"
    assert [st["node"] for st in out["steps"]][:3] == ["ingest", "extract", "reconcile"]
    assert all(st["status"] == "ok" for st in out["steps"])
    assert ctx.sink.audit_log[-1]["event"] == "decision"


async def test_extraction_failure_holds() -> None:
    out = await run_spec(spec("clean"), make_context(FakeLLM(fail_prompts={"extract_invoice"})))
    assert out["decision"]["decision"] == "HOLD"
    assert "EXTRACTION_FAILED" in out["decision"]["reason_codes"]


async def test_garbage_model_output_holds() -> None:
    out = await run_spec(spec("clean"), make_context(FakeLLM(garbage_prompts={"extract_invoice"})))
    assert out["decision"]["decision"] == "HOLD"


async def test_explanation_failure_does_not_change_the_decision() -> None:
    s = spec("clean")
    ctx = make_context(FakeLLM(fail_prompts={"explain_decision"}))
    ctx.llm_explanations = True
    out = await run_spec(s, ctx)
    assert out["decision"]["decision"] == s.expected_decision.value
    assert out["explanation"]
    assert out["steps"][-2]["detail"]["source"] == "template"


async def test_node_exception_fails_closed(monkeypatch) -> None:
    from backend.agents import reconciliation

    async def boom(*args, **kwargs):
        raise RuntimeError("erp exploded")

    monkeypatch.setattr(reconciliation, "resolve_vendor", boom)
    out = await run_spec(spec("clean"))
    assert out["decision"]["decision"] == "HOLD"
    assert "INTERNAL_ERROR" in out["decision"]["reason_codes"]
    assert any(st["status"] == "error" for st in out["steps"])
