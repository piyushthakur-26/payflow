"""Human approval, the re-check before payment and posting, with an in-memory checkpointer and ledger.

The kill-and-resume test with Postgres and separate processes is in tests/integration/test_durable_hitl.py.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from backend.agents.context import MemoryFiles, MemoryLedger, MemorySink, RunContext
from backend.agents.coordinator import build_graph, pending_approval, resume_invoice, run_invoice
from backend.datagen.render import render
from backend.datagen.world import InvoiceSpec
from backend.mcp_erp.erp import WorldErp
from backend.rules.config import load_policy
from backend.rules.models import Vendor
from backend.tests.helpers import make_context, spec, world


class ChangingErp(WorldErp):
    """The ERP as it looks some time after the decision: the vendor may be blocked meanwhile."""

    def __init__(self) -> None:
        super().__init__(world())
        self.blocked: set[str] = set()

    async def get_vendor(self, vendor_id: str) -> Vendor | None:
        vendor = await super().get_vendor(vendor_id)
        if vendor is not None and vendor_id in self.blocked:
            return vendor.model_copy(update={"active": False})
        return vendor


def context(**kw: Any) -> RunContext:
    kw.setdefault("ledger", MemoryLedger())
    return make_context(**kw)


async def start(s: InvoiceSpec, ctx: RunContext, graph: Any) -> dict[str, Any]:
    assert isinstance(ctx.files, MemoryFiles)
    uri = ctx.files.put(s.file_name, render(s))
    state = {"run_id": str(uuid.uuid4()), "file_uri": uri, "file_name": s.file_name, "source": "eval",
             "mime_type": ""}  # fmt: skip
    return await run_invoice(graph, state, ctx)


def act(action: str, approver: str = "asha@acme.test", **kw: Any) -> dict[str, Any]:
    return {"action": action, "approver": approver, "role": "ap_manager", **kw}


def nodes(out: dict[str, Any]) -> list[str]:
    return [st["node"] for st in out["steps"]]


def ledger(ctx: RunContext) -> MemoryLedger:
    assert isinstance(ctx.ledger, MemoryLedger)
    return ctx.ledger


async def test_clean_invoice_is_rechecked_posted_and_scheduled() -> None:
    ctx, graph = context(), build_graph(InMemorySaver())
    s = spec("clean")
    out = await start(s, ctx, graph)
    assert out["status"] == "scheduled"
    assert nodes(out)[-2:] == ["recheck", "schedule"]
    assert out["recheck"]["passed"] is True
    [posted] = ledger(ctx).invoices
    [payment] = ledger(ctx).payments
    assert posted["vendor_id"] == s.vendor_id and posted["file_hash"] == out["sha256"]
    assert payment["invoice_id"] == posted["invoice_id"] and Decimal(payment["amount"]) == Decimal(
        out["extracted"]["total"]
    )
    assert out["posting"]["approved_by"] == "auto"


async def test_held_invoice_waits_then_an_approval_schedules_it() -> None:
    ctx, graph = context(), build_graph(InMemorySaver())
    out = await start(spec("price_over_tolerance"), ctx, graph)
    run_id = out["run_id"]
    assert out["status"] == "awaiting_approval"
    assert ledger(ctx).invoices == []
    waiting = await pending_approval(graph, run_id, ctx)
    assert waiting is not None and "PRICE_OVER_TOLERANCE" in waiting["reason_codes"]

    out = await resume_invoice(graph, run_id, act("approve", comment="price agreed by phone"), ctx)
    assert out["status"] == "scheduled"
    assert out["posting"]["approved_by"] == "asha@acme.test"
    assert await pending_approval(graph, run_id, ctx) is None
    assert [a["action"] for a in ctx.sink.approvals] == ["approve"]  # type: ignore[attr-defined]
    events = [a["event"] for a in ctx.sink.audit_log]  # type: ignore[attr-defined]
    assert events == ["decision", "awaiting_approval", "approval.approve", "scheduled"]


async def test_rejection_ends_the_run_without_posting() -> None:
    ctx, graph = context(), build_graph(InMemorySaver())
    out = await start(spec("price_over_tolerance"), ctx, graph)
    out = await resume_invoice(graph, out["run_id"], act("reject", comment="not ordered at this price"), ctx)
    assert out["status"] == "rejected"
    assert nodes(out)[-1] == "finalize"
    assert ledger(ctx).invoices == []


async def test_request_info_keeps_waiting_until_approved() -> None:
    ctx, graph = context(), build_graph(InMemorySaver())
    out = await start(spec("missing_po"), ctx, graph)
    run_id = out["run_id"]
    for _ in range(
        ctx.policy.runtime.max_node_visits + 1
    ):  # people may ask more often than the loop guard allows
        out = await resume_invoice(graph, run_id, act("request_info", comment="which PO?"), ctx)
        assert out["status"] == "info_requested"
        assert await pending_approval(graph, run_id, ctx) is not None
    out = await resume_invoice(graph, run_id, act("approve"), ctx)
    assert out["status"] in {"scheduled", "approved"}


async def test_invalid_payload_is_ignored_and_the_run_keeps_waiting() -> None:
    ctx, graph = context(), build_graph(InMemorySaver())
    out = await start(spec("price_over_tolerance"), ctx, graph)
    out = await resume_invoice(graph, out["run_id"], {"action": "pay_now", "approver": "x"}, ctx)
    assert out["status"] == "awaiting_approval"
    assert await pending_approval(graph, out["run_id"], ctx) is not None
    assert ledger(ctx).invoices == []


async def test_above_the_dual_limit_two_different_people_must_approve() -> None:
    policy = load_policy()
    policy = policy.model_copy(
        update={"approval": policy.approval.model_copy(update={"dual_approval_limit_inr": Decimal(1000)})}
    )
    ctx, graph = context(policy=policy), build_graph(InMemorySaver())
    out = await start(spec("price_over_tolerance"), ctx, graph)
    run_id = out["run_id"]
    assert out["decision"]["required_approvers"] == 2

    out = await resume_invoice(graph, run_id, act("approve", "asha@acme.test"), ctx)
    assert out["status"] == "awaiting_approval"
    out = await resume_invoice(graph, run_id, act("approve", "ASHA@acme.test "), ctx)  # same person again
    assert out["status"] == "awaiting_approval"
    assert out["last_action"] == "duplicate_approver"
    assert ledger(ctx).invoices == []

    out = await resume_invoice(graph, run_id, act("approve", "ravi@acme.test", role="finance_head"), ctx)
    assert out["status"] == "scheduled"
    assert out["posting"]["approved_by"] == "asha@acme.test, ravi@acme.test"


async def test_approving_a_bank_change_records_the_account() -> None:
    ctx, graph = context(), build_graph(InMemorySaver())
    s = spec("bank_change")
    out = await start(s, ctx, graph)
    assert "BANK_DETAILS_CHANGED" in out["decision"]["reason_codes"]
    out = await resume_invoice(
        graph, out["run_id"], act("approve", comment="called the vendor to confirm"), ctx
    )
    assert out["status"] == "scheduled"
    [approved] = ledger(ctx).bank_approvals
    assert approved["vendor_id"] == s.vendor_id
    assert approved["account_number"] == out["extracted"]["bank_account"]
    assert ledger(ctx).payments[0]["bank_account"] == approved["account_number"]


async def test_vendor_blocked_while_waiting_sends_it_back_for_approval() -> None:
    erp = ChangingErp()
    ctx, graph = context(erp=erp), build_graph(InMemorySaver())
    s = spec("price_over_tolerance")
    out = await start(s, ctx, graph)
    erp.blocked.add(s.vendor_id)

    out = await resume_invoice(graph, out["run_id"], act("approve"), ctx)
    assert out["status"] == "awaiting_approval"
    assert out["recheck"] == {**out["recheck"], "passed": False, "new": ["VENDOR_INACTIVE"]}
    assert out["approval_round"] == 1
    assert {"VENDOR_INACTIVE", "RECHECK_FAILED"} <= set(out["decision"]["reason_codes"])
    assert ledger(ctx).invoices == []

    # The first approval was for the old reasons; a new one is needed, and the re-check then passes.
    erp.blocked.clear()
    out = await resume_invoice(graph, out["run_id"], act("approve", comment="vendor unblocked"), ctx)
    assert out["status"] == "scheduled"


async def test_auto_approved_invoice_is_held_if_the_recheck_finds_something() -> None:
    s = spec("clean")

    class BlockedAfterDecision(ChangingErp):
        """The vendor gets blocked between the decision's lookup and the re-check's."""

        async def search_vendors(self, name: str | None = None, gstin: str | None = None) -> list[Vendor]:
            found = await super().search_vendors(name, gstin)
            self.blocked.update(v.vendor_id for v in found)
            return found

    ctx, graph = context(erp=BlockedAfterDecision()), build_graph(InMemorySaver())
    out = await start(s, ctx, graph)
    assert out["status"] == "awaiting_approval"
    assert nodes(out)[-3:] == ["recheck", "reopen", "request_approval"]
    assert ledger(ctx).invoices == []


async def test_recheck_crash_never_schedules() -> None:
    class BrokenAfterDecision(WorldErp):
        calls = 0

        async def get_po(self, po_number: str) -> Any:
            self.calls += 1
            if self.calls > 1:
                raise ConnectionError("ERP down")
            return await super().get_po(po_number)

    ctx = context(erp=BrokenAfterDecision(world()))
    out = await start(spec("clean"), ctx, build_graph(InMemorySaver()))
    assert out["status"] == "awaiting_approval"
    assert "RECHECK_FAILED" in out["decision"]["reason_codes"]
    assert ledger(ctx).invoices == []


async def test_without_a_ledger_an_approval_ends_at_approved() -> None:
    ctx = make_context()
    ctx.sink = MemorySink()
    graph = build_graph(InMemorySaver())
    out = await start(spec("price_over_tolerance"), ctx, graph)
    out = await resume_invoice(graph, out["run_id"], act("approve"), ctx)
    assert out["status"] == "approved"
    assert out["posting"] == {"skipped": "no ledger configured"}
