"""The run service against Postgres: the daily budget cap, and the checks made before a person's action resumes
a run (unknown run, finished run, same approver twice, malformed action).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from backend.app.budget import DailyBudgetExceeded, record_usage, spent_today
from backend.app.runs import InvalidAction, NotAwaitingApproval, RunNotFound, RunService, SameApprover
from backend.app.settings import Settings
from backend.app.wiring import services
from backend.datagen.render import render
from backend.guardrails.document import UploadRejected
from backend.llm.base import LLMUsage
from backend.tests.helpers import spec

pytestmark = pytest.mark.integration


def settings(tmp_path: Path, **kw: object) -> Settings:
    return Settings(_env_file=None, llm_provider="fake", policy_agent_url="", upload_dir=tmp_path, **kw)  # type: ignore[arg-type]


async def test_uploads_stop_when_the_daily_budget_is_spent(clean_db: Engine, tmp_path: Path) -> None:
    big = LLMUsage(prompt_id="extract_invoice", provider="gemini", model="gemini-3.5-flash",
                   input_tokens=4_000_000, output_tokens=1_000_000)  # fmt: skip
    await record_usage(None, [big])
    assert await spent_today() > Decimal(1)
    async with services(settings(tmp_path, daily_llm_budget_inr=1.0)) as svc:
        with pytest.raises(DailyBudgetExceeded, match="resets at midnight India time"):
            await RunService(svc).start(render(spec("clean")), "clean.pdf")
    with clean_db.connect() as conn:
        assert (
            conn.execute(text("SELECT count(*) FROM runs")).scalar() == 0
        )  # refused before anything was stored


async def test_samples_skip_the_budget_only_when_recorded(clean_db: Engine, tmp_path: Path) -> None:
    big = LLMUsage(prompt_id="extract_invoice", provider="gemini", model="gemini-3.5-flash",
                   input_tokens=4_000_000, output_tokens=1_000_000)  # fmt: skip
    await record_usage(None, [big])
    unrecorded, recorded = tmp_path / "unrecorded", tmp_path / "recorded"
    (recorded / "recordings").mkdir(parents=True)
    (recorded / "recordings" / "answer.json").write_text("{}")
    async with services(settings(tmp_path, daily_llm_budget_inr=1.0, samples_dir=unrecorded)) as svc:
        with pytest.raises(DailyBudgetExceeded):
            await RunService(svc).create_sample("clean")
    async with services(settings(tmp_path, daily_llm_budget_inr=1.0, samples_dir=recorded)) as svc:
        state = await RunService(svc).create_sample("clean")
        assert state["source"] == "sample"


async def test_actions_are_checked_before_resuming(clean_db: Engine, tmp_path: Path) -> None:
    async with services(settings(tmp_path)) as svc:
        runs = RunService(svc)
        with pytest.raises(UploadRejected):
            await runs.start(b"not a pdf", "x.pdf")
        out = await runs.start(render(spec("price_over_tolerance")), "held.pdf")
        run_id = out["run_id"]
        assert out["status"] == "awaiting_approval"

        with pytest.raises(RunNotFound):
            await runs.act("00000000-0000-0000-0000-000000000000", {"action": "approve", "approver": "asha"})
        with pytest.raises(InvalidAction):
            await runs.act(run_id, {"action": "pay_now", "approver": "asha"})

        # Two approvers are needed here (policy override below); the same person twice is refused up front.
        svc.policy = svc.policy.model_copy(update={"approval": svc.policy.approval.model_copy(
            update={"dual_approval_limit_inr": Decimal(1000)})})  # fmt: skip
        held = await runs.start(render(spec("price_over_tolerance")), "held-again.pdf")
        assert held["decision"]["required_approvers"] == 2
        # The same file is still waiting in the first run: not in the ledger yet, but caught as in flight.
        dup = next(f for f in held["decision"]["findings"] if f["code"] == "DUPLICATE_SUSPECTED")
        assert dup["evidence"]["matched"] == f"run {run_id}"
        first = await runs.act(held["run_id"], {"action": "approve", "approver": "asha"})
        assert first["status"] == "awaiting_approval"
        with pytest.raises(SameApprover):
            await runs.act(held["run_id"], {"action": "approve", "approver": "Asha"})
        done = await runs.act(held["run_id"], {"action": "approve", "approver": "ravi"})
        assert done["status"] == "scheduled"
        with pytest.raises(NotAwaitingApproval):
            await runs.act(held["run_id"], {"action": "approve", "approver": "meera"})
