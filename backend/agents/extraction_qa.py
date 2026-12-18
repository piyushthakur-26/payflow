"""Quality checks on an extraction, before any business rule sees it. Pure code, no model.

1. Snap identifiers to the text layer. A PDF with a text layer holds the exact characters that were printed; a
   vision model reading the rendered page can still swap an O for a 0. When an extracted ID is not in the text but
   exactly one close token is, the token wins. Only IDs are snapped: amounts are never "corrected".
2. List suspect fields worth a second, targeted look: missing critical fields, low confidence, IDs that are not in
   the text layer, and arithmetic that does not add up. A re-read either fixes a misread or confirms what is printed
   (a genuinely wrong total stays wrong, and the match rules flag it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from rapidfuzz.distance import Levenshtein

from backend.rules import gstin as gstin_rules
from backend.rules.config import PolicyConfig
from backend.rules.models import CRITICAL_FIELDS, ExtractedInvoice
from backend.rules.money import round2

ID_FIELDS = ("vendor_gstin", "buyer_gstin", "invoice_number", "po_number", "bank_account", "ifsc")
REQUIRED = ("vendor_gstin", "invoice_number", "invoice_date", "total")
TOTAL_FIELDS = ("subtotal", "cgst", "sgst", "igst", "round_off", "total")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9/\-]{3,}")


@dataclass
class QaResult:
    invoice: ExtractedInvoice
    snapped: dict[str, dict[str, str]] = field(default_factory=dict)  # field -> {"from": ..., "to": ...}
    suspects: dict[str, str] = field(default_factory=dict)  # field (or "lines" / "totals") -> why


def _norm(fieldname: str, value: str) -> str:
    if fieldname.endswith("gstin"):
        return gstin_rules.normalise(value)
    if fieldname == "bank_account":
        return re.sub(r"\D", "", value)
    return re.sub(r"\s+", "", value).upper()


def _candidates(fieldname: str, text: str) -> set[str]:
    if fieldname.endswith("gstin"):
        return {gstin_rules.normalise(m) for m in gstin_rules.GSTIN_IN_TEXT.findall(text.upper())}
    if fieldname == "bank_account":
        return set(re.findall(r"\d{9,18}", re.sub(r"(?<=\d) (?=\d)", "", text)))
    return {_norm(fieldname, t) for t in TOKEN.findall(text)}


def _in_text(fieldname: str, value: str, text: str) -> bool:
    return _norm(fieldname, value) in re.sub(r"\s+", "", text).upper()


def snap_identifiers(
    invoice: ExtractedInvoice, text: str
) -> tuple[ExtractedInvoice, dict[str, dict[str, str]]]:
    """Replace an extracted ID by the one close token in the text layer (edit distance <= 1 per 8 characters)."""
    if not text.strip():
        return invoice, {}
    updates: dict[str, str] = {}
    snapped: dict[str, dict[str, str]] = {}
    for name in ID_FIELDS:
        value = getattr(invoice, name)
        if not value or _in_text(name, value, text):
            continue
        norm = _norm(name, value)
        others = {_norm(o, v) for o in ID_FIELDS if o != name and (v := getattr(invoice, o))}
        limit = max(1, len(norm) // 8)
        close = [
            c for c in _candidates(name, text)
            if c not in others and abs(len(c) - len(norm)) <= limit and Levenshtein.distance(c, norm) <= limit
        ]  # fmt: skip
        if len(close) == 1:
            updates[name] = close[0]
            snapped[name] = {"from": value, "to": close[0]}
    return (invoice.model_copy(update=updates) if updates else invoice), snapped


def find_suspects(invoice: ExtractedInvoice, text: str, policy: PolicyConfig) -> dict[str, str]:
    """Fields a targeted re-read should look at again, with the reason for each."""
    out: dict[str, str] = {}
    for name in REQUIRED:
        if getattr(invoice, name) is None:
            out[name] = "missing"
    if not invoice.lines:
        out["lines"] = "no line items"
    threshold = policy.approval.min_extraction_confidence
    for name in CRITICAL_FIELDS:
        if invoice.confidence.get(name, 1.0) < threshold and name not in out:
            out[name] = f"low confidence ({invoice.confidence[name]:.2f})"
    if text.strip():
        for name in ID_FIELDS:
            value = getattr(invoice, name)
            if value and not _in_text(name, value, text):
                out.setdefault(name, "not found in the document's text layer")
    tol = policy.match.amount_tolerance_inr
    if any(abs(round2(ln.qty * ln.unit_price) - ln.amount) > tol for ln in invoice.lines):
        out.setdefault("lines", "a line's qty x price differs from its amount")
    if invoice.lines and invoice.subtotal is not None:
        lines_sum = sum((ln.amount for ln in invoice.lines), Decimal(0))
        if abs(lines_sum - invoice.subtotal) > tol:
            out.setdefault("lines", "line amounts do not add up to the taxable value")
    if (
        invoice.total is not None
        and invoice.subtotal is not None
        and abs(invoice.subtotal + invoice.tax_total + invoice.round_off - invoice.total) > tol
    ):
        out.setdefault("totals", "taxable value + tax + round-off differs from the total")
    return out


def check_extraction(invoice: ExtractedInvoice, text: str, policy: PolicyConfig) -> QaResult:
    snapped_invoice, snapped = snap_identifiers(invoice, text)
    # A critical ID printed verbatim in the text layer is confirmed, whatever confidence the model reported.
    confirmed = {
        name: 1.0
        for name in ID_FIELDS
        if name in CRITICAL_FIELDS and (v := getattr(snapped_invoice, name)) and _in_text(name, v, text)
    }
    if confirmed:
        snapped_invoice = snapped_invoice.model_copy(
            update={"confidence": {**snapped_invoice.confidence, **confirmed}}
        )
    return QaResult(snapped_invoice, snapped, find_suspects(snapped_invoice, text, policy))


def merge_reread(
    current: ExtractedInvoice, reread: ExtractedInvoice, fields: list[str], provided: set[str]
) -> ExtractedInvoice:
    """Take the re-read value of each requested field the model actually returned; keep the rest."""
    updates: dict[str, object] = {}
    confidence = dict(current.confidence)
    for name in fields:
        group = TOTAL_FIELDS if name == "totals" else (name,)
        for f in group:
            if f == "lines":
                if reread.lines:
                    updates["lines"] = reread.lines
            elif f in provided:
                updates[f] = getattr(reread, f)
        key = "total" if name == "totals" else name
        if key in CRITICAL_FIELDS and key in reread.confidence:
            confidence[key] = reread.confidence[key]
    return current.model_copy(update={**updates, "confidence": confidence})
