"""Vendors, dashboard metrics, eval results and Ask PayFlow."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from backend.app import queries
from backend.app.api.deps import SvcDep
from backend.app.ask import ask
from backend.app.budget import DailyBudgetExceeded, check_daily_budget, record_usage
from backend.app.limits import LIMITER
from backend.app.settings import REPO_ROOT, get_settings
from backend.llm.base import LLMProvider
from backend.llm.chain import UsageMeter

router = APIRouter(tags=["insights"])
EVAL_RESULTS = REPO_ROOT / "evals" / "results"


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=300)


@router.get("/vendors", summary="Vendor master with invoice counts")
async def vendors() -> list[dict[str, Any]]:
    return await queries.vendors()


@router.get("/dashboard/metrics", summary="KPIs, trend, top reasons, vendors with issues")
async def dashboard(days: Annotated[int, Query(ge=1, le=365)] = 30) -> dict[str, Any]:
    return await queries.dashboard(days)


@router.get("/evals/latest", summary="Latest eval results: agents vs baseline, ablation, all runs")
async def evals_latest() -> dict[str, Any]:
    from evals.report import ABLATION_ROWS, latest_runs

    runs = latest_runs(EVAL_RESULTS) if (EVAL_RESULTS / "runs").is_dir() else []
    labels = dict(ABLATION_ROWS)
    reference = EVAL_RESULTS / "gate_reference.json"
    return {
        "runs": [{"meta": r["meta"], "metrics": {k: v for k, v in r["metrics"].items() if k != "unsafe_ids"}}
                 for r in runs],
        "ablation_labels": labels,
        "gate_reference": json.loads(reference.read_text()) if reference.is_file() else None,
    }  # fmt: skip


@router.post("/ask", summary="Ask a question about invoices and decisions")
@LIMITER.limit(lambda: get_settings().rate_limit_ask)
async def ask_payflow(request: Request, body: AskIn, svc: SvcDep) -> dict[str, Any]:
    llm: LLMProvider | None = svc.llm
    try:
        await check_daily_budget(svc.settings.daily_llm_budget_inr)
    except DailyBudgetExceeded:
        llm = None  # keyword routing and a template answer still work
    meter = UsageMeter(20_000)
    try:
        answer = await ask(body.question, llm, meter)
    finally:
        await record_usage(None, meter.calls)
    return answer.model_dump()
