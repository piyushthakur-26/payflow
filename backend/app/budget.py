"""The daily cap on model spend for the public demo.

Every model call's usage is recorded in `llm_usage` with its estimated cost. Before a new run starts, today's
spend (India time) is compared with `DAILY_LLM_BUDGET_INR`; over the cap, uploads are refused with a message that
says when they open again. Runs already started finish: a half-processed invoice would be worse than a few paise.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from backend.db import models as m
from backend.db.engine import session
from backend.llm.base import LLMUsage
from backend.llm.chain import estimate_cost_inr

IST = ZoneInfo("Asia/Kolkata")


class DailyBudgetExceeded(RuntimeError):
    """Today's model budget is used up. The message is meant for the person using the demo."""


def today_ist(now: dt.datetime | None = None) -> dt.date:
    return (now or dt.datetime.now(dt.UTC)).astimezone(IST).date()


def budget_message(limit_inr: float, now: dt.datetime | None = None) -> str:
    now = (now or dt.datetime.now(dt.UTC)).astimezone(IST)
    midnight = dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time(), tzinfo=IST)
    hours, rest = divmod(int((midnight - now).total_seconds()), 3600)
    return (
        f"The demo's model budget for today (₹{limit_inr:,.0f}) is used up, so new invoices can't be processed "
        f"right now. It resets at midnight India time, in {hours} h {rest // 60} min. You can still open "
        "processed invoices, the approval inbox and the eval results."
    )


async def spent_today(now: dt.datetime | None = None) -> Decimal:
    async with session() as s:
        q = select(func.coalesce(func.sum(m.LLMUsageRow.cost_inr), 0)).where(
            m.LLMUsageRow.day == today_ist(now)
        )
        return Decimal((await s.execute(q)).scalar_one())


async def check_daily_budget(limit_inr: float, now: dt.datetime | None = None) -> None:
    if limit_inr <= 0:
        return  # 0 disables the cap (local development)
    if await spent_today(now) >= Decimal(str(limit_inr)):
        raise DailyBudgetExceeded(budget_message(limit_inr, now))


async def record_usage(run_id: str | None, calls: list[LLMUsage], now: dt.datetime | None = None) -> None:
    if not calls:
        return
    day = today_ist(now)
    async with session() as s:
        s.add_all(
            m.LLMUsageRow(
                day=day, run_id=run_id, provider=c.provider, model=c.model[:80], prompt_id=c.prompt_id[:60],
                tokens_in=c.input_tokens, tokens_out=c.output_tokens,
                cost_inr=Decimal(str(round(estimate_cost_inr(c), 4))),
            )
            for c in calls
        )  # fmt: skip
        await s.commit()
