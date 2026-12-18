"""The coordinator and its sub-graphs with the FakeLLM: routing, the timeline, re-reads, limits and fail-closed."""

import uuid
from collections import Counter

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from backend.agents.common import agent_step
from backend.agents.coordinator import build_graph, run_config, run_invoice
from backend.llm.chain import UsageMeter
from backend.llm.fake import FakeLLM
from backend.rules.config import load_policy
from backend.tests.helpers import make_context, run_spec, spec

FULL_PATH = [
    "ingest",
    "extract",
    "check_extraction",
    "resolve",
    "match",
    "gst",
    "policy",
    "decide",
    "explain",
    "recheck",
    "schedule",
]


def approved_clean(nth: int = 0):
    found = [s for s in (spec("clean", nth=i) for i in range(8)) if s.expected_decision.value == "APPROVE"]
    return found[nth]


def nodes(out: dict) -> list[str]:
    return [st["node"] for st in out["steps"]]


def prompts(llm: FakeLLM) -> list[str]:
    return [p.prompt_id for p in llm.calls]


async def test_clean_invoice_takes_the_full_path_once() -> None:
    ctx = make_context()
    out = await run_spec(approved_clean(), ctx)
    assert out["decision"]["decision"] == "APPROVE"
    assert out["status"] == "approved"
    assert nodes(out) == FULL_PATH
    assert out["node_visits"] == FULL_PATH
    assert all(st["status"] == "ok" for st in out["steps"])
    assert [a["event"] for a in ctx.sink.audit_log] == ["decision", "approved"]
    assert [st["node"] for st in ctx.sink.steps] == FULL_PATH


async def test_sub_graphs_do_not_duplicate_findings() -> None:
    out = await run_spec(spec("price_over_tolerance"))
    codes = Counter(f["code"] for f in out["findings"])
    assert codes["PRICE_OVER_TOLERANCE"] == 1
    assert out["decision"]["reason_codes"].count("PRICE_OVER_TOLERANCE") == 1


async def test_reread_recovers_a_missed_field() -> None:
    llm = FakeLLM(misread={"invoice_number": None})
    out = await run_spec(approved_clean(), make_context(llm))
    assert prompts(llm) == ["extract_invoice", "reread_fields"]
    assert out["reread_fields"] == ["invoice_number"]
    assert out["extraction_qa"]["first_suspects"] == {"invoice_number": "missing"}
    assert out["decision"]["decision"] == "APPROVE"
    assert nodes(out)[:5] == ["ingest", "extract", "check_extraction", "reread", "check_extraction"]


async def test_misread_gstin_is_snapped_to_the_text_layer_without_a_reread() -> None:
    s = approved_clean()
    gstin = s.truth.vendor_gstin
    assert gstin
    wrong = gstin[:5] + ("0" if gstin[5] != "0" else "1") + gstin[6:]
    llm = FakeLLM(misread={"vendor_gstin": wrong})
    out = await run_spec(s, make_context(llm))
    assert out["extraction_qa"]["snapped"] == {"vendor_gstin": {"from": wrong, "to": gstin}}
    assert prompts(llm) == ["extract_invoice"]
    assert out["decision"]["decision"] == "APPROVE"


async def test_rereads_stop_at_the_limit_and_the_invoice_holds() -> None:
    s = approved_clean()
    assert s.truth.total is not None
    llm = FakeLLM(
        misread={"total": str(s.truth.total + 900)}, reread_misread={"total": str(s.truth.total + 700)}
    )
    ctx = make_context(llm)
    out = await run_spec(s, ctx)
    assert 1 <= prompts(llm).count("reread_fields") <= ctx.policy.runtime.max_rereads
    assert out["decision"]["decision"] == "HOLD"
    assert "TOTAL_MISMATCH" in out["decision"]["reason_codes"]


async def test_unreadable_scan_holds_after_rereads() -> None:
    llm = FakeLLM()
    out = await run_spec(spec("unreadable_scan", split="adversarial", scan="heavy"), make_context(llm))
    assert "reread_fields" in prompts(llm)
    assert out["decision"]["decision"] == "HOLD"
    assert "EXTRACTION_LOW_CONFIDENCE" in out["decision"]["reason_codes"]
    assert {"match", "gst"} <= set(nodes(out))
    skipped = {st["node"]: st["detail"].get("skipped") for st in out["steps"]}
    assert skipped["match"] == skipped["gst"] == "low extraction confidence"


async def test_failed_reread_keeps_the_first_reading() -> None:
    llm = FakeLLM(misread={"invoice_number": None}, fail_prompts={"reread_fields"})
    out = await run_spec(approved_clean(), make_context(llm))
    assert out["decision"]["decision"] == "HOLD"
    assert "MISSING_INVOICE_NUMBER" in out["decision"]["reason_codes"]
    assert "INTERNAL_ERROR" not in out["decision"]["reason_codes"]


async def test_spent_token_budget_stops_rereads() -> None:
    llm = FakeLLM(misread={"invoice_number": None})
    ctx = make_context(llm, meter=UsageMeter(token_budget=1))
    out = await run_spec(approved_clean(), ctx)
    assert prompts(llm) == ["extract_invoice"]
    assert out["decision"]["decision"] == "HOLD"


async def test_no_budget_at_all_skips_to_the_decision() -> None:
    out = await run_spec(approved_clean(), make_context(meter=UsageMeter(token_budget=0)))
    assert out["decision"]["decision"] == "HOLD"
    assert "EXTRACTION_FAILED" in out["decision"]["reason_codes"]
    assert "resolve" not in nodes(out)


async def test_unreadable_upload_routes_straight_to_the_decision() -> None:
    ctx = make_context()
    uri = ctx.files.put("broken.pdf", b"%PDF-1.7 not really a pdf")
    run_id = str(uuid.uuid4())
    state = {"run_id": run_id, "file_uri": uri, "file_name": "broken.pdf", "source": "eval", "mime_type": ""}
    out = await run_invoice(build_graph(InMemorySaver()), state, ctx)
    assert nodes(out) == ["ingest", "decide", "explain", "request_approval"]
    assert out["decision"]["decision"] == "HOLD"
    assert out["status"] == "awaiting_approval"
    assert "__interrupt__" in out


async def test_extraction_failure_holds() -> None:
    out = await run_spec(spec("clean"), make_context(FakeLLM(fail_prompts={"extract_invoice"})))
    assert out["decision"]["decision"] == "HOLD"
    assert "EXTRACTION_FAILED" in out["decision"]["reason_codes"]
    assert "resolve" not in nodes(out)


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
    explain = next(st for st in out["steps"] if st["node"] == "explain")
    assert explain["detail"]["source"] == "template"


async def test_node_exception_fails_closed(monkeypatch) -> None:
    from backend.agents import reconciliation

    async def boom(*args, **kwargs):
        raise RuntimeError("erp exploded")

    monkeypatch.setattr(reconciliation, "resolve_vendor", boom)
    out = await run_spec(spec("clean"))
    assert out["decision"]["decision"] == "HOLD"
    assert "INTERNAL_ERROR" in out["decision"]["reason_codes"]
    assert any(st["status"] == "error" for st in out["steps"])


async def test_loop_guard_stops_a_node_entered_too_often() -> None:
    ran = []

    @agent_step("spin", "test")
    async def spin(state, ctx):
        ran.append(1)
        return {}

    ctx = make_context()
    limit = ctx.policy.runtime.max_node_visits
    out = await spin({"run_id": "r", "node_visits": ["spin"] * limit}, runtime=Runtime(context=ctx))
    assert ran == []
    assert out["findings"][0]["code"] == "INTERNAL_ERROR"
    assert "loop" in out["findings"][0]["message"]


async def test_step_limit_ends_in_a_recorded_hold() -> None:
    policy = load_policy()
    tight = policy.model_copy(update={"runtime": policy.runtime.model_copy(update={"recursion_limit": 3})})
    ctx = make_context(policy=tight)
    out = await run_spec(approved_clean(), ctx)
    assert out["decision"]["decision"] == "HOLD"
    assert out["decision"]["reason_codes"] == ["INTERNAL_ERROR"]
    assert ctx.sink.results[out["run_id"]]["status"] == "awaiting_approval"


async def test_checkpoint_holds_the_sub_graph_results() -> None:
    graph = build_graph(InMemorySaver())
    ctx = make_context()
    out = await run_spec(approved_clean(), ctx, graph=graph)
    saved = await graph.aget_state(run_config(out["run_id"], ctx))
    assert saved.values["decision"] == out["decision"]
    assert [st["node"] for st in saved.values["steps"]] == FULL_PATH
    assert saved.values["match"]["lines"]
