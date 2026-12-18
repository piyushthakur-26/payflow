"""Structured JSON logs with request and run ids, and PII-light redaction.

Logs go to Cloud Logging and to anyone debugging a deployment, so they carry ids, codes, timings and counts, not
invoice contents. Code should not log document text or extracted fields at all; the redaction here is the safety net
for what slips through (an exception message quoting a GSTIN, an account number in an error).
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
from typing import Any, TextIO

request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
run_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("run_id", default=None)

_GSTIN = re.compile(r"\b(\d{2})[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z([0-9A-Z])\b")
_PAN = re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b")
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
# Bank accounts and phone numbers: long digit runs. Not inside ids (uuid parts, hashes), which touch - or letters.
_DIGITS = re.compile(r"(?<![\w-])(\d{5,14})(\d{4})(?![\w-])")

# LogRecord attributes that are not `extra` fields.
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


def redact(text: str) -> str:
    text = _GSTIN.sub(lambda m: f"{m[1]}{'*' * 12}{m[2]}", text)
    text = _PAN.sub("**********", text)
    text = _EMAIL.sub(lambda m: f"{m[1]}***@{m[2]}", text)
    return _DIGITS.sub(lambda m: "*" * len(m[1]) + m[2], text)


def redact_value(value: Any) -> Any:
    """`redact` applied to every string in a JSON-like value."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact_value(v) for v in value]
    if isinstance(value, int | float | bool) or value is None:
        return value
    return redact(str(value))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "severity": record.levelname,  # the key Cloud Logging reads the level from
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        for key in ("request_id", "run_id"):
            value = getattr(record, key, None) or (request_id if key == "request_id" else run_id).get()
            if value:
                entry[key] = value
        entry.update(
            {k: redact_value(v) for k, v in vars(record).items() if k not in _STANDARD and k not in entry}
        )
        if record.exc_info:
            entry["error"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, default=str, ensure_ascii=False)


class RedactingFormatter(logging.Formatter):
    """Plain text for a terminal, with the same redaction."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def configure_logging(level: str = "INFO", json_logs: bool = True, stream: TextIO | None = None) -> None:
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(
        JsonFormatter() if json_logs else RedactingFormatter("%(levelname)s %(name)s: %(message)s")
    )
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for noisy in ("httpx", "httpcore", "a2a", "mcp", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, root.level))
