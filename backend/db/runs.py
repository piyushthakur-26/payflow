"""Run records in Postgres: the timeline, the append-only audit log, approvals and each run's latest result.

`runs` holds a summary row per document for the queue and the dashboard; the full state stays in the LangGraph
checkpoint. Every write is its own short transaction, so a crash loses at most the step that was running.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, update

from backend.db import models as m
from backend.db.engine import session
from backend.rules.text import normalise_invoice_number

# Large or derived keys that are not worth copying into runs.result (the checkpoint has them).
_NOT_IN_RESULT = ("text_layer", "steps", "node_visits", "history", "grns", "bank_master", "in_flight")


def _date(value: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _money(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except ArithmeticError:
        return None


def summary(state: dict[str, Any]) -> dict[str, Any]:
    """The `runs` columns for a state."""
    decision = state.get("decision") or {}
    invoice = state.get("extracted") or {}
    vendor = state.get("vendor") or {}
    steps = state.get("steps", [])
    return {
        "status": state.get("status", "processing"),
        "decision": decision.get("decision"),
        "reasons": decision.get("reason_codes", []),
        "required_approvers": decision.get("required_approvers", 1),
        "vendor_id": vendor.get("vendor_id"),
        "vendor_name": vendor.get("name") or invoice.get("vendor_name"),
        "invoice_number": invoice.get("invoice_number"),
        "invoice_number_norm": normalise_invoice_number(invoice.get("invoice_number")) or None,
        "invoice_date": _date(invoice.get("invoice_date")),
        "invoice_total": _money(invoice.get("total")),
        "explanation": state.get("explanation"),
        "cost_inr": Decimal(str(round(sum(s.get("cost_inr", 0) for s in steps), 4))),
        "latency_ms": sum(s.get("duration_ms", 0) for s in steps if s.get("agent") != "human") or None,
        "result": {k: v for k, v in state.items() if k not in _NOT_IN_RESULT and not k.startswith("__")},
    }


class SqlSink:
    async def step(self, run_id: str, step: dict[str, Any]) -> None:
        async with session() as s:
            s.add(m.RunStepRow(
                run_id=run_id, node=step["node"], agent=step["agent"], status=step["status"],
                started_at=dt.datetime.fromisoformat(step["started_at"]), duration_ms=step["duration_ms"],
                tokens_in=step["tokens_in"], tokens_out=step["tokens_out"],
                cost_inr=Decimal(str(step["cost_inr"])), detail=step.get("detail", {}),
            ))  # fmt: skip
            await s.commit()

    async def audit(self, run_id: str, actor: str, event: str, payload: dict[str, Any]) -> None:
        async with session() as s:
            s.add(m.AuditLogRow(run_id=run_id, actor=actor, event=event, payload=payload))
            await s.commit()

    async def approval(self, run_id: str, entry: dict[str, Any]) -> None:
        async with session() as s:
            s.add(m.ApprovalRow(
                run_id=run_id, approver=entry["approver"], role=entry.get("role", "approver"),
                action=entry["action"], comment=entry.get("comment"), round=entry.get("round", 0),
            ))  # fmt: skip
            await s.commit()

    async def save_result(self, run_id: str, state: dict[str, Any]) -> None:
        async with session() as s:
            await s.execute(update(m.RunRow).where(m.RunRow.run_id == run_id).values(**summary(state)))
            await s.commit()


class SqlInFlight:
    """Runs not yet posted (being processed or waiting for a person), from the `runs` summary rows."""

    ACTIVE = ("processing", "awaiting_approval", "info_requested", "approved")

    async def find(self, run_id: str, vendor_id: str | None, file_hash: str | None) -> list[dict[str, Any]]:
        same = [m.RunRow.file_hash == file_hash] if file_hash else []
        if vendor_id:
            same.append(m.RunRow.vendor_id == vendor_id)
        if not same:
            return []
        q = select(m.RunRow).where(
            m.RunRow.run_id != run_id,
            m.RunRow.status.in_(self.ACTIVE),
            m.RunRow.source != "sample",
            or_(*same),
        )
        async with session() as s:
            rows = (await s.execute(q.order_by(m.RunRow.created_at.desc()).limit(200))).scalars().all()
        return [
            {"run_id": r.run_id, "vendor_id": r.vendor_id, "invoice_number": r.invoice_number,
             "invoice_date": r.invoice_date.isoformat() if r.invoice_date else None,
             "total": str(r.invoice_total) if r.invoice_total is not None else None, "file_hash": r.file_hash}
            for r in rows
        ]  # fmt: skip


async def create_run(
    run_id: str, *, source: str, file_name: str, file_hash: str, file_uri: str, mime_type: str,
    sample_id: str | None = None,
) -> None:  # fmt: skip
    async with session() as s:
        s.add(m.RunRow(
            run_id=run_id, source=source, sample_id=sample_id, file_name=file_name, file_hash=file_hash,
            file_uri=file_uri, mime_type=mime_type, status="processing", reasons=[], result={},
        ))  # fmt: skip
        await s.commit()


async def get_run(run_id: str) -> m.RunRow | None:
    async with session() as s:
        return await s.get(m.RunRow, run_id)


async def set_status(run_id: str, status: str) -> None:
    async with session() as s:
        await s.execute(update(m.RunRow).where(m.RunRow.run_id == run_id).values(status=status))
        await s.commit()


async def approvals_for(run_id: str) -> list[m.ApprovalRow]:
    async with session() as s:
        q = select(m.ApprovalRow).where(m.ApprovalRow.run_id == run_id).order_by(m.ApprovalRow.id)
        return list((await s.execute(q)).scalars())


async def stale_processing(older_than_s: float) -> list[m.RunRow]:
    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=older_than_s)
    async with session() as s:
        q = select(m.RunRow).where(m.RunRow.status == "processing", m.RunRow.updated_at < cutoff)
        return list((await s.execute(q.order_by(m.RunRow.created_at))).scalars())


async def count_waiting() -> int:
    async with session() as s:
        q = (
            select(func.count())
            .select_from(m.RunRow)
            .where(m.RunRow.status.in_(("awaiting_approval", "info_requested")))
        )
        return int((await s.execute(q)).scalar_one())
