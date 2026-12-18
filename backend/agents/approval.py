"""After the decision: human approval (durable), the final re-check, and posting + payment scheduling.

    APPROVE -> recheck -> schedule
    HOLD    -> request_approval -> approval (interrupt, possibly for days) -> recheck -> schedule
    REJECT  -> finalize

The approval step pauses the graph with `interrupt()`; the checkpoint lives in Postgres, so the run survives
restarts and resumes when the approval API sends `Command(resume=...)`. Above the dual-control limit two different
people must approve. Before anything is posted the re-check runs again on fresh ERP data: if something changed while
the invoice waited (a duplicate got paid, the vendor was blocked, another invoice used up the PO), the approvals so
far no longer count and the invoice goes back for approval with the new reasons.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from langgraph.types import interrupt
from pydantic import BaseModel, Field, ValidationError

from backend.agents.common import agent_step, findings_json
from backend.agents.context import RunContext
from backend.agents.decision import current_findings, decision_json
from backend.agents.policy import InProcessPolicy, build_request, in_flight_for, unavailable
from backend.agents.state import InvoiceState
from backend.guardrails.safety import assert_payable, distinct_approvers, merge_decisions
from backend.rules.decision import decide
from backend.rules.models import (
    Decision,
    ExtractedInvoice,
    Finding,
    ReasonCode,
    Severity,
    Vendor,
)
from backend.rules.three_way_match import three_way_match
from policy_agent.contract import INJECTION_CODES

R = ReasonCode


class ApprovalAction(BaseModel):
    """What the approval API sends to resume a run."""

    action: Literal["approve", "reject", "request_info"]
    approver: str = Field(min_length=1, max_length=120)
    role: str = Field(default="approver", max_length=60)
    comment: str | None = Field(default=None, max_length=2000)


def current_round(state: InvoiceState) -> list[dict[str, Any]]:
    round_ = state.get("approval_round", 0)
    return [a for a in state.get("approvals", []) if a.get("round", 0) == round_]


def approvers_so_far(state: InvoiceState) -> set[str]:
    return distinct_approvers(state.get("approvals", []), state.get("approval_round", 0))


def required_approvers(state: InvoiceState) -> int:
    return max(1, int(state.get("decision", {}).get("required_approvers", 1)))


@agent_step("request_approval", "coordinator")
async def request_approval_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    status = "awaiting_approval"
    await ctx.sink.audit(state["run_id"], ctx.actor, "awaiting_approval", {
        "reasons": state["decision"]["reason_codes"], "required_approvers": required_approvers(state),
        "round": state.get("approval_round", 0)})  # fmt: skip
    await ctx.sink.save_result(state["run_id"], {**state, "status": status})
    return {"status": status, "_detail": {"required_approvers": required_approvers(state)}}


@agent_step("approval", "human", loop_guard=False)
async def approval_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    """Pause until a person acts. LangGraph runs this node again from the top on every resume, so nothing before
    `interrupt()` may have side effects.
    """
    payload = interrupt({
        "run_id": state["run_id"],
        "decision": state["decision"]["decision"],
        "reason_codes": state["decision"]["reason_codes"],
        "required_approvers": required_approvers(state),
        "approved_by": sorted(approvers_so_far(state)),
    })  # fmt: skip
    try:
        act = ApprovalAction.model_validate(payload)
    except ValidationError:
        return {"last_action": "invalid", "_detail": {"ignored": "invalid approval payload"}}
    if act.action == "approve" and act.approver.strip().lower() in approvers_so_far(state):
        # Two approvals must come from two people. The API refuses this too; the graph does not rely on it.
        return {
            "last_action": "duplicate_approver",
            "_detail": {"ignored": f"{act.approver} already approved"},
        }
    entry = {
        **act.model_dump(), "round": state.get("approval_round", 0),
        "at": dt.datetime.now(dt.UTC).isoformat(),
    }  # fmt: skip
    await ctx.sink.approval(state["run_id"], entry)
    await ctx.sink.audit(state["run_id"], act.approver, f"approval.{act.action}",
                         {"role": act.role, "comment": act.comment, "round": entry["round"]})  # fmt: skip
    status = {"reject": "rejected", "request_info": "info_requested"}.get(act.action, "awaiting_approval")
    update: dict[str, Any] = {"approvals": [entry], "last_action": act.action, "status": status,
                              "_detail": {"action": act.action, "approver": act.approver}}  # fmt: skip
    if act.action == "request_info":
        await ctx.sink.save_result(state["run_id"], {**state, "status": status})
    return update


def route_after_schedule(state: InvoiceState) -> str:
    """A schedule step that did not post (it failed, or the guard refused) reopens the invoice instead of ending."""
    return "end" if state.get("status") in ("scheduled", "approved") and state.get("posting") else "reopen"


def route_after_approval(state: InvoiceState) -> str:
    action = state.get("last_action")
    if action == "reject":
        return "finalize"
    if action == "approve" and len(approvers_so_far(state)) >= required_approvers(state):
        return "recheck"
    return "approval"


async def recheck_findings(state: InvoiceState, ctx: RunContext) -> list[Finding]:
    """The checks whose inputs can change while an invoice waits, on fresh ERP data."""
    invoice = ExtractedInvoice.model_validate(state["extracted"])
    found: list[Finding] = []
    vendor: Vendor | None = None
    known_vendor, known_po = state.get("vendor"), state.get("po")
    if known_vendor:
        vendor = await ctx.erp.get_vendor(known_vendor["vendor_id"])
        if vendor is None or not vendor.active:
            found.append(Finding.of(R.VENDOR_INACTIVE, "The vendor was blocked or removed after the decision.",
                                    "recheck"))  # fmt: skip
    po = await ctx.erp.get_po(known_po["po_number"]) if known_po else None
    history_vendor = vendor.vendor_id if vendor else po.vendor_id if po else None
    history = await ctx.erp.get_vendor_invoice_history(history_vendor) if history_vendor else []
    if po is not None:
        if po.status != "open":
            found.append(Finding.of(R.PO_CLOSED, f"{po.po_number} was closed after the decision.", "recheck"))
        if ctx.checks.match:
            grns = await ctx.erp.get_grns_for_po(po.po_number)
            found += three_way_match(
                invoice, po, grns, history if ctx.checks.full_match else [], ctx.policy
            ).findings
    if state.get("extracted") and (ctx.checks.policy or ctx.checks.injection):
        fresh: dict[str, Any] = {**state, "vendor": vendor.model_dump(mode="json") if vendor else None,
                                 "history": [h.model_dump(mode="json") for h in history]}  # fmt: skip
        fresh["in_flight"] = await in_flight_for(fresh, ctx)  # type: ignore[arg-type]
        client = ctx.policy_client or InProcessPolicy(ctx.policy)
        try:
            response = await client.check(build_request(fresh, ctx))  # type: ignore[arg-type]
            found += [f for f in response.findings if ctx.checks.policy or f.code in INJECTION_CODES]
        except Exception as err:
            found.append(unavailable(f"re-check {type(err).__name__}"))
    return found


@agent_step("recheck", "coordinator", on_error=ReasonCode.RECHECK_FAILED)
async def recheck_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    round_ = state.get("approval_round", 0)
    if not ctx.checks.recheck or not state.get("extracted"):
        return {"recheck": {"passed": True, "skipped": True, "round": round_}, "_detail": {"skipped": True}}
    fresh = await recheck_findings(state, ctx)
    known = {f["code"] for f in state.get("findings", [])} | set(state["decision"]["reason_codes"])
    new = [f for f in fresh if f.code.value not in known and f.severity is not Severity.INFO]
    at = dt.datetime.now(dt.UTC).isoformat()
    if not new:
        return {"recheck": {"passed": True, "round": round_, "at": at}, "_detail": {"passed": True}}
    failed = Finding.of(R.RECHECK_FAILED, "Something changed while the invoice waited: "
                        + "; ".join(f.message for f in new[:3]), "recheck", new=[f.code.value for f in new])  # fmt: skip
    codes = [f.code.value for f in new]
    await ctx.sink.audit(state["run_id"], ctx.actor, "recheck_failed", {"new": codes, "round": round_})
    return {
        "recheck": {"passed": False, "round": round_, "at": at, "new": codes},
        "findings": findings_json([*new, failed]),
        "_detail": {"passed": False, "new": codes},
    }


def route_after_recheck(state: InvoiceState) -> str:
    """Schedule only on a re-check that passed in this approval round. A re-check that failed, or crashed (the step
    then records RECHECK_FAILED and no result), reopens the invoice.
    """
    rc = state.get("recheck") or {}
    return (
        "schedule"
        if rc.get("passed") is True and rc.get("round") == state.get("approval_round", 0)
        else "reopen"
    )


@agent_step("reopen", "decision")
async def reopen_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    """Decide again with everything found so far; the approvals given before no longer count."""
    invoice = ExtractedInvoice.model_validate(state["extracted"]) if state.get("extracted") else None
    findings = current_findings(state)
    if not any(f.code is R.RECHECK_FAILED for f in findings):
        findings.append(
            Finding.of(R.RECHECK_FAILED, "The re-check before payment did not complete.", "recheck")
        )
    decision = merge_decisions(state["decision"], decision_json(decide(invoice, findings, ctx.policy)))
    if decision["decision"] == Decision.APPROVE.value:
        decision["decision"] = Decision.HOLD.value  # a reopened invoice always goes to a person
    round_ = state.get("approval_round", 0) + 1
    await ctx.sink.audit(state["run_id"], ctx.actor, "decision",
                         {"decision": decision["decision"], "reasons": decision["reason_codes"], "round": round_})  # fmt: skip
    return {"decision": decision, "approval_round": round_,
            "_detail": {"decision": decision["decision"], "reasons": decision["reason_codes"]}}  # fmt: skip


def route_after_reopen(state: InvoiceState) -> str:
    return "finalize" if state["decision"]["decision"] == Decision.REJECT.value else "request_approval"


@agent_step("schedule", "coordinator")
async def schedule_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    """Post the invoice to the AP ledger and schedule the (simulated) payment by its due date."""
    assert_payable(
        dict(state)
    )  # the route checked this already; a routing bug must still not reach the ledger
    run_id = state["run_id"]
    approvers = sorted(a["approver"] for a in current_round(state) if a["action"] == "approve")
    by = ", ".join(approvers) or "auto"
    if ctx.ledger is None or not state.get("vendor"):
        why = (
            "no ledger configured"
            if ctx.ledger is None
            else "vendor not in the master; onboard it, then post"
        )
        await ctx.sink.audit(run_id, by, "approved", {"posting": why})
        out = {"status": "approved", "posting": {"skipped": why}}
        await ctx.sink.save_result(run_id, {**state, **out})
        return {**out, "_detail": {"skipped": why}}
    invoice = ExtractedInvoice.model_validate(state["extracted"])
    vendor = Vendor.model_validate(state["vendor"])
    if (
        R.BANK_DETAILS_CHANGED.value in state["decision"]["reason_codes"]
        and approvers
        and invoice.bank_account
    ):
        # A person checked the new account; record it so the vendor's next invoice to it is not flagged again.
        await ctx.ledger.approve_bank_account(vendor.vendor_id, invoice.bank_account, invoice.ifsc or "", by)
    match_lines = (state.get("match") or {}).get("lines", [])
    po_line_by_invoice_line = {ln["invoice_line"]: ln.get("po_line_no") for ln in match_lines}
    lines = [
        {"po_line_no": po_line_by_invoice_line.get(i), "sku": ln.sku, "description": ln.description,
         "qty": str(ln.qty), "unit_price": str(ln.unit_price)}
        for i, ln in enumerate(invoice.lines, start=1)
    ]  # fmt: skip
    po_number = (state.get("po") or {}).get("po_number")
    invoice_id = await ctx.ledger.post_invoice(
        run_id, invoice.model_dump(mode="json"), vendor.vendor_id, po_number, lines, state.get("sha256")
    )
    due = (invoice.invoice_date or dt.date.today()) + dt.timedelta(days=vendor.payment_terms_days)
    pay_to = invoice.bank_account or next(
        (b.account_number for b in vendor.bank_accounts if b.status == "approved"), None
    )
    payment_id = await ctx.ledger.schedule_payment(
        invoice_id, vendor.vendor_id, str(invoice.total), due.isoformat(), pay_to
    )
    posting = {
        "invoice_id": invoice_id,
        "payment_id": payment_id,
        "due_date": due.isoformat(),
        "approved_by": by,
    }
    await ctx.sink.audit(run_id, by, "scheduled", {k: v for k, v in posting.items() if k != "approved_by"})
    out = {"status": "scheduled", "posting": posting}
    await ctx.sink.save_result(run_id, {**state, **out})
    return {**out, "_detail": posting}
