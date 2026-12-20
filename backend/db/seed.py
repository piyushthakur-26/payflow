"""Load the mock ERP into Postgres: `python -m backend.db.seed [--reset] [--seed 7]`.

Same seed as `backend.datagen`, so the purchase orders, receipts and ledger match the generated invoices.
`--reset` empties every table first (used by the daily demo reset).
"""

from __future__ import annotations

import argparse

from sqlalchemy import Engine, insert, text

from backend.datagen.world import World, build_world
from backend.db import models as m
from backend.db.engine import sync_engine
from backend.rules.text import normalise_invoice_number

ALL_TABLES = (
    "payments", "ap_invoice_lines", "ap_invoices", "grn_lines", "grns", "po_lines", "purchase_orders",
    "vendor_bank_accounts", "items", "vendors", "company", "approvals", "run_steps", "runs", "audit_log", "llm_usage",
    "stored_files",
)  # fmt: skip


def reset(engine: Engine) -> None:
    with engine.begin() as conn:
        # TRUNCATE does not fire the audit log's row trigger; only the demo reset uses it.
        conn.execute(text(f"TRUNCATE {', '.join(ALL_TABLES)} RESTART IDENTITY CASCADE"))
        # LangGraph's checkpoint tables exist once the API has started at least once.
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            if conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": table}).scalar():
                conn.execute(text(f"DELETE FROM {table}"))


def load(engine: Engine, world: World) -> dict[str, int]:
    c = world.company
    rows: dict[str, list[dict[str, object]]] = {
        "company": [
            {"id": 1, "name": c.name, "gstin": c.gstin, "state_code": c.state_code, "address": c.address}
        ],
        "vendors": [v.model_dump(exclude={"bank_accounts"}) for v in world.vendors],
        "vendor_bank_accounts": [
            {"vendor_id": v.vendor_id, **b.model_dump()} for v in world.vendors for b in v.bank_accounts
        ],
        "items": [i.model_dump() for i in world.items],
        "purchase_orders": [po.model_dump(exclude={"lines"}) for po in world.purchase_orders],
        "po_lines": [
            {"po_number": po.po_number, **ln.model_dump()} for po in world.purchase_orders for ln in po.lines
        ],
        "grns": [g.model_dump(exclude={"lines"}) for g in world.grns],
        "grn_lines": [{"grn_number": g.grn_number, **ln.model_dump()} for g in world.grns for ln in g.lines],
        "ap_invoices": [
            {
                **inv.model_dump(exclude={"lines"}),
                "invoice_number_norm": normalise_invoice_number(inv.invoice_number),
            }
            for inv in world.ledger
        ],
        "ap_invoice_lines": [
            {"invoice_id": inv.invoice_id, **ln.model_dump()} for inv in world.ledger for ln in inv.lines
        ],
    }
    tables = {t.name: t for t in m.Base.metadata.sorted_tables}
    with engine.begin() as conn:
        for name, data in rows.items():
            if data:
                conn.execute(insert(tables[name]), data)
    return {name: len(data) for name, data in rows.items()}


def is_empty(engine: Engine) -> bool:
    with engine.connect() as conn:
        return conn.execute(text("select not exists (select 1 from vendors)")).scalar_one() is True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--reset", action="store_true")
    parser.add_argument(
        "--if-empty",
        action="store_true",
        help="do nothing if vendors exist (container start-up, keeps demo data)",
    )
    args = parser.parse_args()
    engine = sync_engine()
    if args.if_empty and not is_empty(engine):
        print("seed skipped: the ERP tables already have data")
        return
    if args.reset:
        reset(engine)
    counts = load(engine, build_world(args.seed))
    print("seeded: " + ", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
