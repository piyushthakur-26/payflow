"""Read queries behind the API: invoice list and detail, the approval inbox, vendors and dashboard metrics.

Everything here only reads. Amounts leave as strings (Decimal → str) so no float ever touches a rupee.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql.elements import ColumnElement

from backend.db import models as m
from backend.db.engine import session
from backend.rules.models import ReasonCode

WAITING = ("awaiting_approval", "info_requested")
# Reasons that say nothing about the invoice itself: a hold for these alone did not "protect" any money.
PROCEDURAL = {
    ReasonCode.AMOUNT_ABOVE_AUTO_LIMIT, ReasonCode.EXTRACTION_FAILED, ReasonCode.EXTRACTION_LOW_CONFIDENCE,
    ReasonCode.INTERNAL_ERROR, ReasonCode.POLICY_SERVICE_UNAVAILABLE, ReasonCode.WEEKEND_INVOICE,
    ReasonCode.RECHECK_FAILED,
}  # fmt: skip
PROTECTING = {c.value for c in ReasonCode} - {c.value for c in PROCEDURAL}


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def summary(row: m.RunRow) -> dict[str, Any]:
    return {
        "run_id": row.run_id,
        "source": row.source,
        "sample_id": row.sample_id,
        "file_name": row.file_name,
        "status": row.status,
        "decision": row.decision,
        "reasons": row.reasons or [],
        "required_approvers": row.required_approvers,
        "vendor_id": row.vendor_id,
        "vendor_name": row.vendor_name,
        "invoice_number": row.invoice_number,
        "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
        "total": _money(row.invoice_total),
        "cost_inr": float(row.cost_inr or 0),
        "latency_ms": row.latency_ms,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def list_invoices(
    *, status: str | None = None, decision: str | None = None, vendor: str | None = None, reason: str | None = None,
    q: str | None = None, since: dt.date | None = None, until: dt.date | None = None, limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:  # fmt: skip
    where: list[ColumnElement[bool]] = []
    if status:
        where.append(m.RunRow.status.in_(status.split(",")))
    if decision:
        where.append(m.RunRow.decision == decision.upper())
    if vendor:
        where.append(or_(m.RunRow.vendor_id == vendor, m.RunRow.vendor_name.ilike(f"%{vendor}%")))
    if reason:
        where.append(cast(m.RunRow.reasons, JSONB).contains([reason.upper()]))
    if q:
        like = f"%{q.strip()}%"
        where.append(or_(m.RunRow.invoice_number.ilike(like), m.RunRow.vendor_name.ilike(like),
                         m.RunRow.file_name.ilike(like), cast(m.RunRow.run_id, Text).ilike(f"{q.strip()}%")))  # fmt: skip
    if since:
        where.append(m.RunRow.created_at >= dt.datetime.combine(since, dt.time(), tzinfo=dt.UTC))
    if until:
        where.append(
            m.RunRow.created_at < dt.datetime.combine(until + dt.timedelta(days=1), dt.time(), tzinfo=dt.UTC)
        )
    async with session() as s:
        total = (await s.execute(select(func.count()).select_from(m.RunRow).where(*where))).scalar_one()
        rows = (await s.execute(
            select(m.RunRow).where(*where).order_by(m.RunRow.created_at.desc()).limit(min(limit, 100)).offset(offset)
        )).scalars().all()  # fmt: skip
    return {"total": total, "items": [summary(r) for r in rows]}


async def invoice_detail(run_id: str) -> dict[str, Any] | None:
    async with session() as s:
        row = await s.get(m.RunRow, run_id)
        if row is None:
            return None
        steps = (await s.execute(
            select(m.RunStepRow).where(m.RunStepRow.run_id == run_id).order_by(m.RunStepRow.id)
        )).scalars().all()  # fmt: skip
        audit = (await s.execute(
            select(m.AuditLogRow).where(m.AuditLogRow.run_id == run_id).order_by(m.AuditLogRow.id)
        )).scalars().all()  # fmt: skip
        approvals = (await s.execute(
            select(m.ApprovalRow).where(m.ApprovalRow.run_id == run_id).order_by(m.ApprovalRow.id)
        )).scalars().all()  # fmt: skip
    result = row.result or {}
    round_ = result.get("approval_round", 0)
    approved_by = sorted({a.approver for a in approvals if a.action == "approve" and a.round == round_})
    return {
        **summary(row),
        "explanation": row.explanation,
        "extracted": result.get("extracted"),
        "extraction_qa": result.get("extraction_qa"),
        "vendor": result.get("vendor"),
        "po": result.get("po"),
        "match": result.get("match"),
        "gst": result.get("gst"),
        "policy": result.get("policy"),
        "scan": result.get("scan"),
        "findings": (result.get("decision") or {}).get("findings", []),
        "recheck": result.get("recheck"),
        "posting": result.get("posting"),
        "approval": {"round": round_, "required": row.required_approvers, "approved_by": approved_by},
        "steps": [
            {"node": st.node, "agent": st.agent, "status": st.status, "started_at": st.started_at.isoformat(),
             "duration_ms": st.duration_ms, "tokens_in": st.tokens_in, "tokens_out": st.tokens_out,
             "cost_inr": float(st.cost_inr), "detail": st.detail}
            for st in steps
        ],
        "audit": [
            {"at": a.created_at.isoformat(), "actor": a.actor, "event": a.event, "payload": a.payload}
            for a in audit
        ],
        "approvals": [
            {"at": a.created_at.isoformat(), "approver": a.approver, "role": a.role, "action": a.action,
             "comment": a.comment, "round": a.round}
            for a in approvals
        ],
    }  # fmt: skip


async def file_of(run_id: str) -> tuple[str, str, str] | None:
    """(uri, mime type, file name) of a run's document."""
    async with session() as s:
        row = (await s.execute(
            select(m.RunRow.file_uri, m.RunRow.mime_type, m.RunRow.file_name).where(m.RunRow.run_id == run_id)
        )).one_or_none()  # fmt: skip
    return (row[0], row[1], row[2]) if row else None


async def approval_inbox() -> list[dict[str, Any]]:
    async with session() as s:
        rows = (await s.execute(
            select(m.RunRow).where(m.RunRow.status.in_(WAITING)).order_by(m.RunRow.created_at)
        )).scalars().all()  # fmt: skip
        ids = [r.run_id for r in rows]
        approvals = (
            (await s.execute(select(m.ApprovalRow).where(m.ApprovalRow.run_id.in_(ids)))).scalars().all()
        )
    by_run: dict[str, list[m.ApprovalRow]] = defaultdict(list)
    for a in approvals:
        by_run[a.run_id].append(a)
    out = []
    for r in rows:
        round_ = (r.result or {}).get("approval_round", 0)
        approved = sorted(
            {a.approver for a in by_run[r.run_id] if a.action == "approve" and a.round == round_}
        )
        out.append({**summary(r), "explanation": r.explanation, "approved_by": approved,
                    "waiting_for": max(0, r.required_approvers - len(approved))})  # fmt: skip
    return out


async def vendors() -> list[dict[str, Any]]:
    async with session() as s:
        rows = (await s.execute(select(m.VendorRow).order_by(m.VendorRow.name))).scalars().all()
        counts = (await s.execute(
            select(m.RunRow.vendor_id, m.RunRow.decision, func.count()).group_by(m.RunRow.vendor_id, m.RunRow.decision)
        )).all()  # fmt: skip
    stats: dict[str, Counter[str]] = defaultdict(Counter)
    for vendor_id, decision, n in counts:
        if vendor_id:
            stats[vendor_id][decision or "PENDING"] += n
    return [
        {"vendor_id": v.vendor_id, "name": v.name, "gstin": v.gstin, "state_code": v.state_code, "msme": v.msme,
         "active": v.active, "payment_terms_days": v.payment_terms_days, "invoices": sum(stats[v.vendor_id].values()),
         "held": stats[v.vendor_id]["HOLD"], "rejected": stats[v.vendor_id]["REJECT"]}
        for v in rows
    ]  # fmt: skip


async def dashboard(days: int = 30, now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or dt.datetime.now(dt.UTC)
    since = now - dt.timedelta(days=days)
    async with session() as s:
        rows = (await s.execute(
            select(m.RunRow).where(m.RunRow.created_at >= since, m.RunRow.decision.is_not(None))
        )).scalars().all()  # fmt: skip
        approved_people = set((await s.execute(
            select(m.ApprovalRow.run_id).where(m.ApprovalRow.action == "approve")
        )).scalars().all())  # fmt: skip
    n = len(rows)
    decisions = Counter(r.decision for r in rows)
    auto = sum(r.decision == "APPROVE" and r.run_id not in approved_people for r in rows)
    protected = sum(
        (r.invoice_total or Decimal(0)) for r in rows
        if r.decision in ("HOLD", "REJECT") and PROTECTING & set(r.reasons or [])
    )  # fmt: skip
    latencies = [r.latency_ms for r in rows if r.latency_ms]
    trend: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        trend[r.created_at.date().isoformat()][r.decision or "PENDING"] += 1
    reasons = Counter(code for r in rows for code in (r.reasons or []))
    vendor_issues: Counter[str] = Counter(
        r.vendor_name or "Unknown vendor" for r in rows if r.decision in ("HOLD", "REJECT")
    )
    days_list = [(since + dt.timedelta(days=i + 1)).date().isoformat() for i in range(days)]
    return {
        "days": days,
        "processed": n,
        "auto_approved": auto,
        "auto_approved_rate": round(auto / n, 4) if n else None,
        "held": decisions["HOLD"],
        "rejected": decisions["REJECT"],
        "approved": decisions["APPROVE"],
        "waiting": sum(r.status in WAITING for r in rows),
        "protected_inr": _money(Decimal(protected)),
        "avg_processing_ms": round(sum(latencies) / len(latencies)) if latencies else None,
        "trend": [{"day": d, **{k: trend[d][k] for k in ("APPROVE", "HOLD", "REJECT")}} for d in days_list],
        "top_reasons": [{"code": c, "count": k} for c, k in reasons.most_common(8)],
        "vendors_with_issues": [{"vendor": v, "count": k} for v, k in vendor_issues.most_common(6)],
    }
