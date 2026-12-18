"""Durable approval across processes: a run that waits for a person survives its process being killed, and a new
process with fresh wiring approves it, posts the invoice and schedules the payment.

The processes run the real CLI against Postgres (checkpointer, run records, ledger) with the oracle model and the
policy checks in-process, so the test needs no network and no API keys.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from backend.datagen.render import render
from backend.tests.helpers import ROOT, spec

pytestmark = pytest.mark.integration

ENV = {**os.environ, "LLM_PROVIDER": "fake", "POLICY_AGENT_URL": "", "PYTHONUNBUFFERED": "1"}


def cli(*args: str, upload_dir: Path) -> dict[str, Any]:
    out = subprocess.run(
        [sys.executable, "-m", "backend.app.cli", *args], cwd=ROOT, capture_output=True, text=True, timeout=120,
        env={**ENV, "UPLOAD_DIR": str(upload_dir)}, check=False,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr[-2000:]
    result: dict[str, Any] = json.loads(out.stdout.strip().splitlines()[-1])
    return result


def rows(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.connect() as conn:
        return list(conn.execute(text(sql), params))


def test_killed_while_waiting_then_approved_by_a_new_process(clean_db: Engine, tmp_path: Path) -> None:
    s = spec("price_over_tolerance")
    pdf = tmp_path / s.file_name
    pdf.write_bytes(render(s))

    # Process 1 runs the invoice to the approval step and stays up; then it is killed without any shutdown.
    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.app.cli", "process", str(pdf), "--hold-open"], cwd=ROOT,
        env={**ENV, "UPLOAD_DIR": str(tmp_path / "uploads")}, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True,
    )  # fmt: skip
    try:
        assert proc.stdout is not None
        first = json.loads(proc.stdout.readline())
    finally:
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=10)
    assert proc.returncode == -signal.SIGKILL
    run_id = first["run_id"]
    assert first["status"] == "awaiting_approval"
    assert "PRICE_OVER_TOLERANCE" in first["reasons"]
    assert rows(clean_db, "SELECT status FROM runs WHERE run_id = :r", r=run_id) == [("awaiting_approval",)]
    assert rows(clean_db, "SELECT count(*) FROM ap_invoices WHERE run_id = :r", r=run_id) == [(0,)]

    # Process 2 knows only the run id; the state comes from the checkpoint.
    done = cli("approve", run_id, "--approver", "asha@example.com", "--role", "ap_manager",
               "--comment", "price confirmed with the vendor", upload_dir=tmp_path / "uploads")  # fmt: skip
    assert done["status"] == "scheduled"
    assert rows(clean_db, "SELECT status FROM runs WHERE run_id = :r", r=run_id) == [("scheduled",)]
    [(invoice_id, total)] = rows(
        clean_db, "SELECT invoice_id, total FROM ap_invoices WHERE run_id = :r", r=run_id
    )
    assert done["posting"]["invoice_id"] == invoice_id
    [(amount, status)] = rows(
        clean_db, "SELECT amount, status FROM payments WHERE invoice_id = :i", i=invoice_id
    )
    assert (amount, status) == (total, "scheduled")
    assert rows(clean_db, "SELECT approver, action, round FROM approvals WHERE run_id = :r", r=run_id) == [
        ("asha@example.com", "approve", 0)
    ]
    events = [
        e for (e,) in rows(clean_db, "SELECT event FROM audit_log WHERE run_id = :r ORDER BY id", r=run_id)
    ]
    assert events == ["decision", "awaiting_approval", "approval.approve", "scheduled"]
    nodes = [
        n for (n,) in rows(clean_db, "SELECT node FROM run_steps WHERE run_id = :r ORDER BY id", r=run_id)
    ]
    assert nodes[-3:] == ["approval", "recheck", "schedule"]

    # A finished run cannot be acted on again.
    again = subprocess.run(
        [sys.executable, "-m", "backend.app.cli", "approve", run_id, "--approver", "ravi@example.com"], cwd=ROOT,
        env=ENV, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert again.returncode != 0 and "NotAwaitingApproval" in again.stderr


def test_an_approved_bank_change_is_not_flagged_again(clean_db: Engine, tmp_path: Path) -> None:
    s = spec("bank_change")
    pdf = tmp_path / s.file_name
    pdf.write_bytes(render(s))
    uploads = tmp_path / "uploads"
    first = cli("process", str(pdf), upload_dir=uploads)
    assert "BANK_DETAILS_CHANGED" in first["reasons"]
    done = cli("approve", first["run_id"], "--approver", "asha@example.com", "--comment", "confirmed by phone",
               upload_dir=uploads)  # fmt: skip
    assert done["status"] == "scheduled"
    [(status, approved_by)] = rows(
        clean_db,
        "SELECT b.status, b.approved_by FROM vendor_bank_accounts b JOIN ap_invoices i "
        "ON i.vendor_id = b.vendor_id AND i.bank_account = b.account_number WHERE i.run_id = :r",
        r=first["run_id"],
    )
    assert (status, approved_by) == ("approved", "asha@example.com")

    # The same document again: now a duplicate of the posted invoice, but the account is no longer "changed".
    second = cli("process", str(pdf), upload_dir=uploads)
    assert "BANK_DETAILS_CHANGED" not in second["reasons"]
    assert {"DUPLICATE_PAID", "DUPLICATE_SUSPECTED"} & set(second["reasons"])
