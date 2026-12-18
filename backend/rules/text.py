"""Normalisation of identifiers as printed on invoices."""

from __future__ import annotations

import re

_DIGITS = re.compile(r"\d+")


def normalise_invoice_number(number: str | None) -> str:
    """'INV-001' = 'INV001' = 'inv 1' -> 'INV1'; 'KB/26-27/0153' = 'KB-2627-153' -> 'KB2627153'.

    Separators and case are dropped and leading zeros are removed from each run of digits, because resubmitted
    duplicates usually differ only in formatting.
    """
    if not number:
        return ""
    # Strip leading zeros per run first, so '26-27/0153' and '2627-153' both give '2627153'.
    unpadded = _DIGITS.sub(lambda m: str(int(m.group())), number)
    return re.sub(r"[^0-9A-Za-z]", "", unpadded).upper()


def normalise_account(number: str | None) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", number or "").upper()


def mask_account(number: str | None) -> str:
    """Keep the last 4 characters: account numbers never appear in logs in full."""
    value = normalise_account(number)
    return f"XXXX{value[-4:]}" if len(value) > 4 else "XXXX"
