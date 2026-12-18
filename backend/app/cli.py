"""Command line for the service without the HTTP API: process a file, act on an approval, show a run.

    python -m backend.app.cli process invoice.pdf
    python -m backend.app.cli approve <run_id> --approver asha@example.com --action approve --comment "ok"
    python -m backend.app.cli show <run_id>

Each command is a separate process with its own wiring; the run's state is in Postgres, which is what lets one
process start a run and another approve it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from backend.app.logs import configure_logging
from backend.app.runs import RunService
from backend.app.settings import get_settings
from backend.app.wiring import services
from backend.db import runs as run_db
from backend.tracing import get_tracer


def _print(out: dict[str, Any]) -> None:
    decision = out.get("decision") or {}
    print(json.dumps({
        "run_id": out.get("run_id"), "status": out.get("status"), "decision": decision.get("decision"),
        "reasons": decision.get("reason_codes", []), "posting": out.get("posting"),
    }))  # fmt: skip


async def process(path: Path, hold_open: bool = False) -> None:
    async with services() as svc:
        _print(await RunService(svc).start(path.read_bytes(), path.name))
        if hold_open:
            # Keep the process (and its connections) alive until it is killed: used to show that a waiting run
            # does not depend on the process that started it shutting down cleanly.
            sys.stdout.flush()
            await asyncio.Event().wait()


async def approve(run_id: str, approver: str, action: str, role: str, comment: str | None) -> None:
    async with services() as svc:
        payload = {"action": action, "approver": approver, "role": role, "comment": comment}
        _print(await RunService(svc).act(run_id, payload))


async def show(run_id: str) -> None:
    row = await run_db.get_run(run_id)
    if row is None:
        sys.exit(f"no run {run_id}")
    print(json.dumps({"run_id": row.run_id, "status": row.status, "decision": row.decision,
                      "reasons": row.reasons, "invoice_number": row.invoice_number}))  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="payflow")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("process", help="run one invoice file through the agents")
    p.add_argument("file", type=Path)
    p.add_argument("--hold-open", action="store_true", help=argparse.SUPPRESS)
    a = sub.add_parser("approve", help="approve, reject or ask for information on a held invoice")
    a.add_argument("run_id")
    a.add_argument("--approver", required=True)
    a.add_argument("--action", choices=["approve", "reject", "request_info"], default="approve")
    a.add_argument("--role", default="approver")
    a.add_argument("--comment")
    s = sub.add_parser("show", help="print a run's status")
    s.add_argument("run_id")
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=False, stream=sys.stderr)  # stdout carries the result
    try:
        if args.cmd == "process":
            asyncio.run(process(args.file, args.hold_open))
        elif args.cmd == "approve":
            asyncio.run(approve(args.run_id, args.approver, args.action, args.role, args.comment))
        else:
            asyncio.run(show(args.run_id))
    finally:
        get_tracer().flush()


if __name__ == "__main__":
    main()
