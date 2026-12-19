"""Builds the long-lived services once per process: the checkpointer, the graph, the MCP session to the ERP, the
A2A client and the model chain. Each run then gets a fresh `RunContext` with its own token meter.

The same wiring serves the API, the CLI and the kill-and-resume test, so a run started by one process can be
approved from another.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from backend.agents.a2a_client import A2APolicyClient
from backend.agents.context import RunContext
from backend.agents.coordinator import build_graph
from backend.app.samples import RecordedFirstLLM
from backend.app.settings import Settings, get_settings
from backend.app.storage import FileStorage, build_storage
from backend.db.ledger import SqlLedger
from backend.db.runs import SqlInFlight, SqlSink
from backend.llm.base import LLMProvider
from backend.llm.chain import UsageMeter
from backend.llm.factory import build_llm
from backend.mcp_erp.client import mcp_erp
from backend.mcp_erp.erp import ErpReader
from backend.mcp_erp.server import build_erp_server, sql_reader
from backend.rules.config import GstRateTable, PolicyConfig, load_gst_rates, load_policy


@dataclass
class Services:
    settings: Settings
    graph: Any
    erp: ErpReader
    llm: LLMProvider
    files: FileStorage
    policy_client: A2APolicyClient | None
    sample_llm: LLMProvider | None = None
    policy: PolicyConfig = field(default_factory=load_policy)
    rates: GstRateTable = field(default_factory=load_gst_rates)
    sink: SqlSink = field(default_factory=SqlSink)
    ledger: SqlLedger = field(default_factory=SqlLedger)
    in_flight: SqlInFlight = field(default_factory=SqlInFlight)

    def context(self, actor: str = "payflow", *, sample: bool = False) -> RunContext:
        """A fresh context per invocation. Demo samples are never posted and never seen as in flight."""
        return RunContext(
            llm=(self.sample_llm or self.llm) if sample else self.llm, erp=self.erp, files=self.files,
            sink=self.sink, ledger=None if sample else self.ledger, policy_client=self.policy_client,
            policy=self.policy, rates=self.rates, in_flight=None if sample else self.in_flight,
            meter=UsageMeter(self.policy.runtime.run_token_budget), actor=actor,
        )  # fmt: skip


def checkpoint_pool(dsn: str) -> AsyncConnectionPool[Any]:
    """A small pool that tests each connection before handing it out. A single long-lived connection breaks when a
    serverless Postgres (Neon) suspends its compute after a few idle minutes while the API instance stays up.
    prepare_threshold=0: no server-side prepared statements, so a transaction-mode pooler in front is also fine.
    """
    return AsyncConnectionPool(
        dsn, min_size=1, max_size=5, open=False, check=AsyncConnectionPool.check_connection,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )  # fmt: skip


@asynccontextmanager
async def services(settings: Settings | None = None) -> AsyncIterator[Services]:
    settings = settings or get_settings()
    async with AsyncExitStack() as stack:
        saver = AsyncPostgresSaver(await stack.enter_async_context(checkpoint_pool(settings.database_url)))
        await saver.setup()  # creates or migrates LangGraph's own checkpoint tables; idempotent
        # The agents read the ERP only through MCP tools, here over an in-process session on the read-only role.
        erp = await stack.enter_async_context(mcp_erp(build_erp_server(sql_reader)))
        policy_client = None
        if settings.policy_agent_url:
            policy_client = A2APolicyClient(
                settings.policy_agent_url, settings.a2a_shared_token, settings.policy_agent_timeout_s
            )
            stack.push_async_callback(policy_client.aclose)
        llm = build_llm(settings)
        yield Services(
            settings=settings, graph=build_graph(saver), erp=erp, llm=llm, files=build_storage(settings),
            policy_client=policy_client, sample_llm=RecordedFirstLLM(settings.samples_dir / "recordings", llm),
        )  # fmt: skip
