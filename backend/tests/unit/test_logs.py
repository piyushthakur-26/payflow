"""PII-light logs: identifiers that point at a business or a person are masked; ids and codes stay readable."""

from __future__ import annotations

import json
import logging

import pytest

from backend.app.logs import JsonFormatter, redact, request_id, run_id


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("vendor 27AAPCS1234F1Z5 mismatch", "vendor 27************5 mismatch"),
        ("PAN AAPCS1234F on file", "PAN ********** on file"),
        ("pay to 004512345678", "pay to ********5678"),
        ("call 9876543210", "call ******3210"),
        ("from asha.rao@example.com", "from a***@example.com"),
    ],
)
def test_personal_and_business_identifiers_are_masked(raw: str, masked: str) -> None:
    assert redact(raw) == masked


@pytest.mark.parametrize(
    "kept",
    [
        "run dcfbe29f-5eff-4de0-b413-d9ada160ca6f",
        "sha 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        "PRICE_OVER_TOLERANCE on PO-26-0001 total 125000.50",
        "IFSC HDFC0001234 took 3436 ms",
    ],
)
def test_ids_codes_and_amounts_are_kept(kept: str) -> None:
    assert redact(kept) == kept


def test_json_lines_carry_ids_and_redacted_extras() -> None:
    record = logging.makeLogRecord({
        "name": "payflow", "levelname": "WARNING", "levelno": logging.WARNING,
        "msg": "bank account %s not in master", "args": ("004512345678",),
        "vendor_gstin": "27AAPCS1234F1Z5", "node": "policy",
    })  # fmt: skip
    token_r, token_run = request_id.set("req-1"), run_id.set("run-1")
    try:
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id.reset(token_r)
        run_id.reset(token_run)
    assert line["severity"] == "WARNING"
    assert line["message"] == "bank account ********5678 not in master"
    assert line["vendor_gstin"] == "27************5"
    assert (line["request_id"], line["run_id"], line["node"]) == ("req-1", "run-1", "policy")
