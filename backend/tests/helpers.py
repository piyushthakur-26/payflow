"""Helpers for running the graph against generated invoices without a database."""

from __future__ import annotations

import hashlib
import json
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from backend.agents.context import CheckFlags, MemoryFiles, MemorySink, RunContext
from backend.agents.coordinator import build_graph, run_invoice
from backend.datagen.render import render
from backend.datagen.world import InvoiceSpec, World, build_world
from backend.llm.base import LLMProvider
from backend.llm.fake import FakeLLM, remember_label
from backend.mcp_erp.client import mcp_erp
from backend.mcp_erp.erp import ErpReader, WorldErp
from backend.mcp_erp.server import build_erp_server, fixed_reader

ROOT = Path(__file__).resolve().parents[2]


@lru_cache
def world() -> World:
    return build_world(7)


@lru_cache
def labels() -> dict[str, dict[str, Any]]:
    lines = (ROOT / "evals" / "datasets" / "labels.jsonl").read_text().splitlines()
    return {rec["invoice_id"]: rec for rec in map(json.loads, lines)}


def spec(scenario: str, *, split: str = "dev", scan: str = "none", nth: int = 0) -> InvoiceSpec:
    found = [s for s in world().invoices if s.scenario == scenario and s.split == split and s.scan == scan]
    if not found:
        found = [s for s in world().invoices if s.scenario == scenario and s.scan == scan]
    return found[nth]


def render_known(s: InvoiceSpec) -> bytes:
    """Render an invoice and tell the fake model its label. Text PDFs are byte-identical everywhere; scans are not
    (pdfium rasterises differently on another OS or CPU), so their hash may not be the one in labels.jsonl.
    """
    data = render(s)
    remember_label(hashlib.sha256(data).hexdigest(), labels()[s.invoice_id])
    return data


def make_context(
    llm: LLMProvider | None = None, checks: CheckFlags | None = None, erp: ErpReader | None = None, **kw: Any
) -> RunContext:
    return RunContext(
        llm=llm or FakeLLM(), erp=erp or WorldErp(world()), files=MemoryFiles(), sink=MemorySink(),
        checks=checks or CheckFlags(), llm_explanations=False, **kw,
    )  # fmt: skip


async def run_spec(
    s: InvoiceSpec, ctx: RunContext | None = None, graph: Any = None, *, via_mcp: bool = True
) -> dict[str, Any]:
    """Run one generated invoice through the graph. By default the agents read the ERP over an in-memory MCP
    session, exactly as in the service; `via_mcp=False` hands them the reader directly.
    """
    ctx = ctx or make_context()
    assert isinstance(ctx.files, MemoryFiles)
    uri = ctx.files.put(s.file_name, render_known(s))
    run_id = str(uuid.uuid4())
    graph = graph or build_graph(InMemorySaver())
    state = {"run_id": run_id, "file_uri": uri, "file_name": s.file_name, "source": "eval", "mime_type": ""}
    if not via_mcp:
        return await run_invoice(graph, state, ctx)
    async with mcp_erp(build_erp_server(fixed_reader(ctx.erp))) as erp:
        ctx.erp = erp
        return await run_invoice(graph, state, ctx)
