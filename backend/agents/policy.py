"""Policy agent step: sends the invoice and its context to the Policy & Fraud agent and checks the answer.

In the service the client speaks A2A to a separate process (`backend.agents.a2a_client`). Without a configured
client (unit tests, offline evals) the same checks run in-process, through the same JSON contract. Any failure to
get a valid answer adds POLICY_SERVICE_UNAVAILABLE, a hold: fraud checks that did not run never count as passed.
"""

from __future__ import annotations

from typing import Any, Protocol

from backend.agents.common import agent_step, findings_json
from backend.agents.context import RunContext
from backend.agents.state import InvoiceState
from backend.rules.config import PolicyConfig
from backend.rules.models import BankAccount, ExtractedInvoice, Finding, LedgerInvoice, ReasonCode, Vendor
from policy_agent.contract import (
    CONTRACT_VERSION,
    INJECTION_CODES,
    POLICY_CODES,
    DocumentScanIn,
    InFlightInvoice,
    PolicyRequest,
    PolicyResponse,
)

R = ReasonCode


class PolicyClient(Protocol):
    async def check(self, request: PolicyRequest) -> PolicyResponse: ...


class InProcessPolicy:
    """The policy checks without the network hop. Requests and responses still go through JSON, as on the wire."""

    def __init__(self, policy: PolicyConfig) -> None:
        self.policy = policy

    async def check(self, request: PolicyRequest) -> PolicyResponse:
        from policy_agent.checks import run_checks

        wire = PolicyRequest.model_validate_json(request.model_dump_json())
        return PolicyResponse.model_validate_json(run_checks(wire, self.policy).model_dump_json())


async def in_flight_for(state: InvoiceState, ctx: RunContext) -> list[dict[str, Any]]:
    if ctx.in_flight is None:
        return list(state.get("in_flight", []))
    vendor = state.get("vendor") or {}
    return await ctx.in_flight.find(state["run_id"], vendor.get("vendor_id"), state.get("sha256"))


def build_request(state: InvoiceState, ctx: RunContext) -> PolicyRequest:
    vendor = Vendor.model_validate(state["vendor"]) if state.get("vendor") else None
    return PolicyRequest(
        request_id=state["run_id"],
        invoice=ExtractedInvoice.model_validate(state["extracted"]),
        file_hash=state.get("sha256"),
        vendor=vendor,
        bank_accounts=[BankAccount.model_validate(b) for b in (vendor.bank_accounts if vendor else [])],
        history=[LedgerInvoice.model_validate(h) for h in state.get("history", [])],
        in_flight=[InFlightInvoice.model_validate(i) for i in state.get("in_flight", [])],
        scan=DocumentScanIn.model_validate(state.get("scan") or {}),
        include_injection_checks=ctx.checks.injection,
    )


def response_problems(request: PolicyRequest, response: PolicyResponse) -> list[str]:
    """Reasons not to trust a response. The agent may only add policy findings about this request."""
    problems = []
    if response.contract_version != CONTRACT_VERSION:
        problems.append(f"contract version {response.contract_version}, expected {CONTRACT_VERSION}")
    if response.request_id != request.request_id:
        problems.append("answer is for a different request")
    unknown = sorted({f.code.value for f in response.findings if f.code not in POLICY_CODES})
    if unknown:
        problems.append(f"codes outside the policy agent's remit: {unknown}")
    if any(f.source != "policy" for f in response.findings):
        problems.append("findings attributed to another check")
    return problems


def unavailable(message: str, **evidence: Any) -> Finding:
    return Finding.of(R.POLICY_SERVICE_UNAVAILABLE, f"Fraud and policy checks did not complete: {message}.",
                      "policy", **evidence)  # fmt: skip


@agent_step("policy", "policy")
async def policy_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    if not state.get("extracted"):
        return {"_detail": {"skipped": "nothing extracted"}}
    if not (ctx.checks.policy or ctx.checks.injection):
        return {"_detail": {"skipped": "policy checks off"}}
    request = build_request({**state, "in_flight": await in_flight_for(state, ctx)}, ctx)
    client: PolicyClient = ctx.policy_client or InProcessPolicy(ctx.policy)
    transport = "a2a" if ctx.policy_client is not None else "in-process"
    try:
        response = await client.check(request)
    except Exception as err:
        finding = unavailable(f"{type(err).__name__}: {str(err)[:160]}", transport=transport)
        return {
            "findings": findings_json([finding]),
            "_detail": {"transport": transport, "error": str(err)[:200]},
        }
    problems = response_problems(request, response)
    if problems:
        finding = unavailable("; ".join(problems), transport=transport)
        return {
            "findings": findings_json([finding]),
            "_detail": {"transport": transport, "invalid": problems},
        }
    findings = response.findings
    if not ctx.checks.policy:
        findings = [f for f in findings if f.code in INJECTION_CODES]
    return {
        "policy": response.model_dump(mode="json"),
        "findings": findings_json(findings),
        "_detail": {"transport": transport, "checks": response.checks_run,
                    "findings": [f.code.value for f in findings]},
    }  # fmt: skip
