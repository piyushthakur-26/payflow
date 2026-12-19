"""Ask PayFlow: questions about invoices and decisions, answered from read-only queries.

The model picks one of a fixed set of queries and words the answer; it never writes SQL and never sees anything the
query did not return. Queries run on the read-only database role. Links to invoices are built by code from the rows,
not by the model. With no model available (budget spent, provider down) a keyword planner and a template answer
take over.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Text, cast, or_, select
from sqlalchemy.dialects.postgresql import JSONB

from backend.db import models as m
from backend.db.engine import readonly_session
from backend.llm.base import LLMError, LLMProvider, complete_structured
from backend.llm.chain import MeteredLLM, UsageMeter
from backend.llm.prompts import render
from backend.rules.models import ReasonCode
from backend.rules.text import normalise_invoice_number

Tool = Literal["invoice_status", "list_invoices", "top_reasons", "vendor_issues", "totals", "none"]
MAX_ROWS = 20


class PlanArgs(BaseModel):
    invoice_number: str | None = Field(default=None, max_length=64)
    decision: Literal["APPROVE", "HOLD", "REJECT"] | None = None
    reason: ReasonCode | None = None
    vendor: str | None = Field(default=None, max_length=120)
    days: int = Field(default=30, ge=1, le=365)


class Plan(BaseModel):
    tool: Tool
    args: PlanArgs = Field(default_factory=PlanArgs)


class Answer(BaseModel):
    answer: str
    tool: str
    links: list[dict[str, str]] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    source: Literal["model", "rules"] = "model"


# Invoice numbers take many shapes (GFM/26-27/0086, 2627GE0383, INV-087): any token of 4+ characters with a digit.
_INVOICE_NO = re.compile(r"(?<![\w/-])([A-Za-z0-9][A-Za-z0-9/-]{2,}[A-Za-z0-9])(?![\w/-])")
_DAYS = {"today": 1, "week": 7, "month": 30, "quarter": 90, "year": 365}


def rule_plan(question: str) -> Plan:
    """Keyword routing: the fallback when no model is available, and the oracle for tests."""
    q = question.lower()
    days = next((d for word, d in _DAYS.items() if word in q), 30)
    number = next((t for t in _INVOICE_NO.findall(question) if any(ch.isdigit() for ch in t)), None)
    if number and any(w in q for w in ("why", "status", "what happened", "held", "rejected", "approved")):
        return Plan(tool="invoice_status", args=PlanArgs(invoice_number=number))
    if "vendor" in q or "supplier" in q:
        return Plan(tool="vendor_issues", args=PlanArgs(days=days))
    if "reason" in q or "why" in q or "most common" in q:
        return Plan(tool="top_reasons", args=PlanArgs(days=days))
    decision = "HOLD" if "held" in q or "hold" in q else "REJECT" if "reject" in q else None
    reason = next((c for c in ReasonCode if c.value.lower().replace("_", " ") in q), None)
    if decision or reason or "list" in q or "show" in q:
        return Plan(tool="list_invoices", args=PlanArgs(decision=decision, reason=reason, days=days))
    if any(w in q for w in ("how many", "total", "rate", "count", "protected", "saved")):
        return Plan(tool="totals", args=PlanArgs(days=days))
    return Plan(tool="none")


def _row(r: m.RunRow) -> dict[str, Any]:
    return {
        "run_id": r.run_id, "invoice_number": r.invoice_number, "vendor": r.vendor_name, "decision": r.decision,
        "status": r.status, "reasons": r.reasons or [], "total": f"{r.invoice_total:.2f}" if r.invoice_total else None,
        "date": r.invoice_date.isoformat() if r.invoice_date else None,
    }  # fmt: skip


async def execute(plan: Plan, now: dt.datetime | None = None) -> list[dict[str, Any]]:
    since = (now or dt.datetime.now(dt.UTC)) - dt.timedelta(days=plan.args.days)
    recent = [m.RunRow.created_at >= since, m.RunRow.decision.is_not(None)]
    async with readonly_session() as s:
        if plan.tool == "invoice_status":
            norm = normalise_invoice_number(plan.args.invoice_number)
            q = select(m.RunRow).where(or_(m.RunRow.invoice_number_norm == norm,
                                           cast(m.RunRow.run_id, Text).ilike(f"{plan.args.invoice_number}%")))  # fmt: skip
            rows = (await s.execute(q.order_by(m.RunRow.created_at.desc()).limit(5))).scalars().all()
            return [{**_row(r), "explanation": r.explanation} for r in rows]
        if plan.tool == "list_invoices":
            where = list(recent)
            if plan.args.decision:
                where.append(m.RunRow.decision == plan.args.decision)
            if plan.args.reason:
                where.append(cast(m.RunRow.reasons, JSONB).contains([plan.args.reason.value]))
            if plan.args.vendor:
                where.append(m.RunRow.vendor_name.ilike(f"%{plan.args.vendor}%"))
            q = select(m.RunRow).where(*where).order_by(m.RunRow.created_at.desc()).limit(MAX_ROWS)
            return [_row(r) for r in (await s.execute(q)).scalars().all()]
        if plan.tool in ("top_reasons", "vendor_issues", "totals"):
            rows = (await s.execute(select(m.RunRow).where(*recent))).scalars().all()
            stopped = [r for r in rows if r.decision in ("HOLD", "REJECT")]
            if plan.tool == "top_reasons":
                counts = Counter(c for r in stopped for c in (r.reasons or []))
                return [{"reason": c, "invoices": k} for c, k in counts.most_common(8)]
            if plan.tool == "vendor_issues":
                counts = Counter(r.vendor_name or "Unknown vendor" for r in stopped)
                return [{"vendor": v, "held_or_rejected": k} for v, k in counts.most_common(8)]
            decisions = Counter(r.decision for r in rows)
            stopped_value = sum((r.invoice_total or Decimal(0)) for r in stopped)
            return [{"processed": len(rows), "approved": decisions["APPROVE"], "held": decisions["HOLD"],
                     "rejected": decisions["REJECT"], "value_stopped_inr": f"{stopped_value:.2f}",
                     "days": plan.args.days}]  # fmt: skip
    return []


def template_answer(plan: Plan, rows: list[dict[str, Any]]) -> str:
    if plan.tool == "none":
        return 'I can answer questions about invoices, vendors and decisions, for example "Why was INV-087 held?".'
    if not rows:
        return "No invoices match that question."
    if plan.tool == "invoice_status":
        r = rows[0]
        return (
            r.get("explanation")
            or f"{r['invoice_number']}: {r['decision']} ({', '.join(r['reasons']) or 'no issues'})."
        )
    if plan.tool == "list_invoices":
        listed = ", ".join(f"{r['invoice_number'] or r['run_id'][:8]} ({r['decision']})" for r in rows[:8])
        return f"{len(rows)} invoice(s): {listed}{'…' if len(rows) > 8 else ''}."
    if plan.tool == "top_reasons":
        return "Most common reasons: " + ", ".join(f"{r['reason']} ({r['invoices']})" for r in rows[:5]) + "."
    if plan.tool == "vendor_issues":
        return "Vendors with most held or rejected invoices: " + ", ".join(
            f"{r['vendor']} ({r['held_or_rejected']})" for r in rows[:5]) + "."  # fmt: skip
    t = rows[0]
    return (f"In the last {t['days']} days: {t['processed']} processed, {t['approved']} approved, {t['held']} held, "
            f"{t['rejected']} rejected; ₹{Decimal(t['value_stopped_inr']):,.2f} stopped for review.")  # fmt: skip


def links(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {"run_id": r["run_id"], "label": r.get("invoice_number") or r["run_id"][:8]}
        for r in rows
        if r.get("run_id")
    ]


async def ask(question: str, llm: LLMProvider | None, meter: UsageMeter | None = None) -> Answer:
    question = question.strip()[:300]
    fallback = rule_plan(question)
    plan: Plan = fallback
    source: Literal["model", "rules"] = "rules"
    metered = MeteredLLM(llm, meter or UsageMeter(20_000)) if llm is not None else None
    if metered is not None:
        try:
            prompt = render("ask_plan", question=question, reason_codes=", ".join(c.value for c in ReasonCode),
                            fallback_plan=fallback.model_dump_json())  # fmt: skip
            plan, _ = await complete_structured(metered, prompt, Plan)
            source = "model"
        except (LLMError, ValidationError):
            plan, source = fallback, "rules"
    rows = await execute(plan)
    text = template_answer(plan, rows)
    if metered is not None and source == "model" and plan.tool != "none":
        try:
            prompt = render("ask_answer", question=question, tool=plan.tool, args=plan.args.model_dump_json(),
                            results=json.dumps(rows[:MAX_ROWS], default=str), fallback_answer=text)  # fmt: skip
            text = (await metered.complete(prompt)).text.strip() or text
        except LLMError:
            source = "rules"
    return Answer(answer=text, tool=plan.tool, links=links(rows), rows=rows[:MAX_ROWS], source=source)
