"""Decision node (pure rules) and explanation node (the model words the reasons; it cannot change them)."""

from __future__ import annotations

from typing import Any

from backend.agents.common import agent_step
from backend.agents.context import RunContext
from backend.agents.state import InvoiceState
from backend.guardrails.document import scan_findings
from backend.llm.base import LLMError
from backend.llm.chain import MeteredLLM
from backend.llm.prompts import render
from backend.rules.decision import DecisionResult, decide
from backend.rules.models import Decision, ExtractedInvoice, Finding, Severity


def current_findings(state: InvoiceState) -> list[Finding]:
    return [Finding.model_validate(f) for f in state.get("findings", [])]


def decision_json(result: DecisionResult) -> dict[str, Any]:
    return {
        "decision": result.decision.value,
        "reason_codes": [c.value for c in result.reason_codes],
        "required_approvers": result.required_approvers,
        "findings": [f.model_dump(mode="json") for f in result.findings],
    }


@agent_step("decide", "decision")
async def decide_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    invoice = ExtractedInvoice.model_validate(state["extracted"]) if state.get("extracted") else None
    findings = current_findings(state)
    if ctx.checks.injection and not state.get("policy"):
        # The policy agent did not run (nothing extracted) or did not answer: name what the scan found anyway.
        findings += scan_findings(state.get("scan") or {})
    result = decide(invoice, findings, ctx.policy)
    decision = decision_json(result)
    await ctx.sink.audit(state["run_id"], ctx.actor, "decision",
                         {"decision": decision["decision"], "reasons": decision["reason_codes"]})  # fmt: skip
    return {
        "decision": decision,
        "_detail": {"decision": decision["decision"], "reasons": decision["reason_codes"]},
    }


def template_explanation(decision: str, findings: list[dict[str, Any]]) -> str:
    blocking = [f for f in findings if f["severity"] != Severity.INFO.value]
    if decision == Decision.APPROVE.value:
        return (
            "Approved automatically: the invoice matches the purchase order and goods receipt, the GST details are "
            "consistent and no fraud signals were found."
        )
    verb = "Rejected" if decision == Decision.REJECT.value else "On hold for approval"
    return f"{verb}: " + " ".join(f["message"] for f in blocking[:4])


@agent_step("explain", "decision")
async def explain_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    decision = state["decision"]
    findings = decision["findings"]
    invoice = state.get("extracted") or {}
    blocking = [f for f in findings if f["severity"] != Severity.INFO.value]
    if not ctx.llm_explanations:
        return {
            "explanation": template_explanation(decision["decision"], findings),
            "_detail": {"source": "template"},
        }
    prompt = render(
        "explain_decision",
        invoice_number=invoice.get("invoice_number") or "(no number)",
        vendor_name=invoice.get("vendor_name") or "an unknown vendor",
        total=invoice.get("total") or "?",
        decision=decision["decision"],
        reason_lines="\n".join(f"- {f['code']}: {f['message']}" for f in blocking)
        or "- none: all checks passed",
        reasons=blocking,
    )
    try:
        response = await MeteredLLM(ctx.llm, ctx.meter).complete(prompt)
        text, source = response.text.strip(), "llm"
    except LLMError:
        text, source = template_explanation(decision["decision"], findings), "template"
    if not text:
        text, source = template_explanation(decision["decision"], findings), "template"
    return {"explanation": text, "_detail": {"source": source}}
