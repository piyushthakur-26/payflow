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
    """Where a run's timeline, audit events and result go (Postgres in the service, memory in evals)."""

    async def step(self, run_id: str, step: dict[str, Any]) -> None: ...
    async def audit(self, run_id: str, actor: str, event: str, payload: dict[str, Any]) -> None: ...
    async def save_result(self, run_id: str, state: dict[str, Any]) -> None: ...


class FileStore(Protocol):
    async def get(self, uri: str) -> bytes: ...


class MemorySink:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []
        self.results: dict[str, dict[str, Any]] = {}

    async def step(self, run_id: str, step: dict[str, Any]) -> None:
        self.steps.append({"run_id": run_id, **step})

    async def audit(self, run_id: str, actor: str, event: str, payload: dict[str, Any]) -> None:
        self.audit_log.append({"run_id": run_id, "actor": actor, "event": event, "payload": payload})

    async def save_result(self, run_id: str, state: dict[str, Any]) -> None:
        self.results[run_id] = state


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
