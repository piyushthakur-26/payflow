"""Per-invocation dependencies, passed to the graph as LangGraph runtime context (never checkpointed).

A run resumed days later gets fresh dependencies from whoever resumes it, so nothing in the checkpoint points at a
dead connection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from backend.llm.base import LLMProvider
from backend.llm.chain import UsageMeter
from backend.mcp_erp.erp import ErpReader
from backend.rules.config import GstRateTable, PolicyConfig, load_gst_rates, load_policy


@dataclass(frozen=True)
class CheckFlags:
    """Which layers run. All on in production; the ablation study switches them off one by one."""

    match: bool = True
    gst: bool = True
    policy: bool = True
    injection: bool = True
    recheck: bool = True
    full_match: bool = True  # False = the thin-slice match (price and received qty only)


class RunSink(Protocol):
    """Where a run's timeline, audit events, approvals and result go (Postgres in the service, memory in evals)."""

    async def step(self, run_id: str, step: dict[str, Any]) -> None: ...
    async def audit(self, run_id: str, actor: str, event: str, payload: dict[str, Any]) -> None: ...
    async def approval(self, run_id: str, entry: dict[str, Any]) -> None: ...
    async def save_result(self, run_id: str, state: dict[str, Any]) -> None: ...


class LedgerWriter(Protocol):
    """The only writes PayFlow makes to the ERP. Called by the coordinator after a decision or an approval and a
    passing re-check; never exposed to an agent or a tool.
    """

    async def post_invoice(
        self,
        run_id: str,
        invoice: dict[str, Any],
        vendor_id: str,
        po_number: str | None,
        lines: list[dict[str, Any]],
        file_hash: str | None,
    ) -> str: ...
    async def schedule_payment(
        self, invoice_id: str, vendor_id: str, amount: str, due_date: str, bank_account: str | None
    ) -> int: ...
    async def approve_bank_account(
        self, vendor_id: str, account_number: str, ifsc: str, approver: str
    ) -> None: ...


class InFlightSource(Protocol):
    """Other invoices being processed or waiting for approval: not in the ledger yet, but a duplicate or a split
    can hide among them.
    """

    async def find(
        self, run_id: str, vendor_id: str | None, file_hash: str | None
    ) -> list[dict[str, Any]]: ...


class FileStore(Protocol):
    async def get(self, uri: str) -> bytes: ...


class MemorySink:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []
        self.results: dict[str, dict[str, Any]] = {}
        self.approvals: list[dict[str, Any]] = []

    async def step(self, run_id: str, step: dict[str, Any]) -> None:
        self.steps.append({"run_id": run_id, **step})

    async def audit(self, run_id: str, actor: str, event: str, payload: dict[str, Any]) -> None:
        self.audit_log.append({"run_id": run_id, "actor": actor, "event": event, "payload": payload})

    async def approval(self, run_id: str, entry: dict[str, Any]) -> None:
        self.approvals.append({"run_id": run_id, **entry})

    async def save_result(self, run_id: str, state: dict[str, Any]) -> None:
        self.results[run_id] = state


class MemoryLedger:
    def __init__(self) -> None:
        self.invoices: list[dict[str, Any]] = []
        self.payments: list[dict[str, Any]] = []
        self.bank_approvals: list[dict[str, Any]] = []

    async def post_invoice(
        self, run_id: str, invoice: dict[str, Any], vendor_id: str, po_number: str | None,
        lines: list[dict[str, Any]], file_hash: str | None,
    ) -> str:  # fmt: skip
        invoice_id = f"AP-R{len(self.invoices) + 1:05d}"
        self.invoices.append({"invoice_id": invoice_id, "run_id": run_id, "vendor_id": vendor_id,
                              "po_number": po_number, "invoice": invoice, "lines": lines, "file_hash": file_hash})  # fmt: skip
        return invoice_id

    async def schedule_payment(
        self, invoice_id: str, vendor_id: str, amount: str, due_date: str, bank_account: str | None
    ) -> int:
        self.payments.append({"invoice_id": invoice_id, "vendor_id": vendor_id, "amount": amount,
                              "due_date": due_date, "bank_account": bank_account})  # fmt: skip
        return len(self.payments)

    async def approve_bank_account(
        self, vendor_id: str, account_number: str, ifsc: str, approver: str
    ) -> None:
        self.bank_approvals.append({"vendor_id": vendor_id, "account_number": account_number, "ifsc": ifsc,
                                    "approver": approver})  # fmt: skip


class MemoryFiles:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def put(self, uri: str, data: bytes) -> str:
        self.files[uri] = data
        return uri

    async def get(self, uri: str) -> bytes:
        return self.files[uri]


@dataclass
class RunContext:
    llm: LLMProvider
    erp: ErpReader
    files: FileStore
    sink: RunSink
    policy_client: Any = None  # A2A client; None = run the policy checks in-process (tests)
    ledger: LedgerWriter | None = None  # None: nothing is posted (evals); the run ends at "approved"
    in_flight: InFlightSource | None = (
        None  # None: only the ledger is compared (evals, one invoice at a time)
    )
    policy: PolicyConfig = field(default_factory=load_policy)
    rates: GstRateTable = field(default_factory=load_gst_rates)
    checks: CheckFlags = field(default_factory=CheckFlags)
    meter: UsageMeter = field(default_factory=lambda: UsageMeter(load_policy().runtime.run_token_budget))
    node_timeout_s: float | None = None  # None: policy.runtime.node_timeout_s
    llm_explanations: bool = True  # evals switch this off: wording does not affect the decision
    actor: str = "payflow"

    @property
    def timeout_s(self) -> float:
        return self.node_timeout_s or self.policy.runtime.node_timeout_s
