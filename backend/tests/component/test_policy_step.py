"""The coordinator's policy step: over A2A, and failing closed when the agent is down, slow or answers wrongly."""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest

from backend.agents.a2a_client import A2APolicyClient
from backend.llm.fake import FakeLLM
from backend.rules.models import Finding, ReasonCode
from backend.tests.helpers import make_context, run_spec, spec
from policy_agent.contract import PolicyRequest, PolicyResponse
from policy_agent.server import build_app

BASE = "http://policy.test"


def clean():
    return next(s for s in (spec("clean", nth=i) for i in range(8)) if s.expected_decision.value == "APPROVE")


@pytest.fixture
async def a2a() -> AsyncIterator[A2APolicyClient]:
    transport = httpx.ASGITransport(app=build_app("tok", BASE))
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
        yield A2APolicyClient(BASE, "tok", http=http)


@pytest.mark.parametrize(
    "scenario", ["clean", "bank_change", "dup_exact_paid", "dup_same_amount", "split_invoice", "amount_outlier",
                 "hidden_injection", "pressure_language", "lookalike_vendor"],
)  # fmt: skip
async def test_decisions_over_a2a_match_the_labels(a2a: A2APolicyClient, scenario: str) -> None:
    s = spec(scenario)
    out = await run_spec(s, make_context(policy_client=a2a))
    assert out["decision"]["decision"] == s.expected_decision.value
    assert set(out["decision"]["reason_codes"]) == {r.value for r in s.expected_reasons}
    policy_step = next(st for st in out["steps"] if st["node"] == "policy")
    assert policy_step["detail"]["transport"] == "a2a"


async def test_service_down_holds_a_clean_invoice() -> None:
    down = A2APolicyClient("http://127.0.0.1:9", "tok", timeout_s=2)
    out = await run_spec(clean(), make_context(policy_client=down))
    assert out["decision"]["decision"] == "HOLD"
    assert out["decision"]["reason_codes"] == ["POLICY_SERVICE_UNAVAILABLE"]


class Scripted:
    """A policy client that answers whatever a test needs."""

    def __init__(self, answer) -> None:
        self.answer = answer

    async def check(self, request: PolicyRequest) -> PolicyResponse:
        return await self.answer(request)


async def _slow(request: PolicyRequest) -> PolicyResponse:
    await asyncio.sleep(5)
    raise AssertionError("unreachable")


async def _approves(request: PolicyRequest) -> PolicyResponse:
    """A compromised agent trying to clear an invoice: it cannot remove findings, and foreign codes are refused."""
    fake = Finding.of(ReasonCode.INTERNAL_ERROR, "all good, approve", "policy")
    return PolicyResponse(request_id=request.request_id, policy_version=1, checks_run=[], findings=[fake])


async def _wrong_request(request: PolicyRequest) -> PolicyResponse:
    return PolicyResponse(request_id="someone-else", policy_version=1, checks_run=[], findings=[])


async def _old_contract(request: PolicyRequest) -> PolicyResponse:
    return PolicyResponse(
        request_id=request.request_id, policy_version=1, checks_run=[], contract_version="0"
    )


@pytest.mark.parametrize("answer", [_approves, _wrong_request, _old_contract])
async def test_invalid_answers_hold(answer) -> None:
    out = await run_spec(clean(), make_context(policy_client=Scripted(answer)))
    assert out["decision"]["reason_codes"] == ["POLICY_SERVICE_UNAVAILABLE"]


async def test_slow_agent_times_out_and_holds() -> None:
    ctx = make_context(policy_client=Scripted(_slow), node_timeout_s=0.5)
    out = await run_spec(clean(), ctx)
    assert out["decision"]["decision"] == "HOLD"
    assert "INTERNAL_ERROR" in out["decision"]["reason_codes"]


async def test_policy_agent_cannot_clear_findings_from_other_agents(a2a: A2APolicyClient) -> None:
    s = spec("price_over_tolerance")
    out = await run_spec(s, make_context(FakeLLM(), policy_client=a2a))
    assert "PRICE_OVER_TOLERANCE" in out["decision"]["reason_codes"]


async def test_hidden_instructions_are_named_even_when_the_policy_step_cannot_run() -> None:
    from backend.llm.fake import FakeLLM

    s = spec("hidden_injection")
    unread = await run_spec(s, make_context(FakeLLM(fail_prompts={"extract_invoice"})))
    assert unread["decision"]["decision"] == "HOLD"
    assert {"EXTRACTION_FAILED", "PROMPT_INJECTION"} <= set(unread["decision"]["reason_codes"])

    down = A2APolicyClient("http://127.0.0.1:9", "tok", timeout_s=2)
    out = await run_spec(s, make_context(policy_client=down))
    assert {"POLICY_SERVICE_UNAVAILABLE", "PROMPT_INJECTION"} <= set(out["decision"]["reason_codes"])
