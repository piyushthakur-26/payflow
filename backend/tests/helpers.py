"""Helpers for running the graph against generated invoices without a database."""

from __future__ import annotations

import json
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from backend.agents.context import CheckFlags, MemoryFiles, MemorySink, RunContext
from backend.agents.coordinator import build_graph
from backend.datagen.render import render
from backend.datagen.world import InvoiceSpec, World, build_world
from backend.llm.base import LLMProvider
from backend.llm.fake import FakeLLM
from backend.mcp_erp.erp import WorldErp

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


def make_context(llm: LLMProvider | None = None, checks: CheckFlags | None = None, **kw: Any) -> RunContext:
    return RunContext(
        llm=llm or FakeLLM(), erp=WorldErp(world()), files=MemoryFiles(), sink=MemorySink(),
        checks=checks or CheckFlags(), llm_explanations=False, **kw,
    )  # fmt: skip


async def run_spec(s: InvoiceSpec, ctx: RunContext | None = None, graph: Any = None) -> dict[str, Any]:
    ctx = ctx or make_context()
    assert isinstance(ctx.files, MemoryFiles)
    uri = ctx.files.put(s.file_name, render(s))
    run_id = str(uuid.uuid4())
    graph = graph or build_graph(InMemorySaver())
    state = {"run_id": run_id, "file_uri": uri, "file_name": s.file_name, "source": "eval", "mime_type": ""}
    return await graph.ainvoke(state, {"configurable": {"thread_id": run_id}}, context=ctx)
