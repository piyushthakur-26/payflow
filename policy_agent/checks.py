"""Policy and fraud checks. Pure functions over the request; no model, no I/O.

Each check returns findings; together they can only make the decision stricter. Thresholds come from
backend/config/policy.yaml.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from decimal import Decimal

from backend.guardrails.document import match_phrases
from backend.rules.config import PolicyConfig
from backend.rules.models import Finding, LedgerInvoice, ReasonCode
from backend.rules.text import mask_account, normalise_account, normalise_invoice_number
from policy_agent.contract import INJECTION_CODES, InFlightInvoice, PolicyRequest, PolicyResponse

R = ReasonCode
SRC = "policy"


def _others(req: PolicyRequest) -> list[LedgerInvoice | InFlightInvoice]:
    return [*req.history, *req.in_flight]


def duplicates(req: PolicyRequest, policy: PolicyConfig) -> list[Finding]:
    """At most one finding, for the strongest match. Only a matching number or file of a paid invoice rejects;
    a same-amount-same-month match is evidence, not proof, so it holds.
    """
    inv = req.invoice
    number = normalise_invoice_number(inv.invoice_number)
    window = policy.duplicates.amount_date_window_days
    best: tuple[int, Finding] | None = None
    for other in _others(req):
        paid = isinstance(other, LedgerInvoice) and other.status == "paid"
        where = (
            f"{other.invoice_id} ({other.status})"
            if isinstance(other, LedgerInvoice)
            else f"run {other.run_id}"
        )
        ref = {"matched": where, "matched_number": other.invoice_number}
        if req.file_hash and other.file_hash == req.file_hash:
            reason, strength = "the same file", 3
        elif number and normalise_invoice_number(other.invoice_number) == number:
            reason, strength = f"the same invoice number ({other.invoice_number})", 2
        elif (
            inv.total is not None and other.total is not None and inv.invoice_date and other.invoice_date
            and abs(inv.total - other.total) <= policy.duplicates.amount_tolerance_inr
            and abs((inv.invoice_date - other.invoice_date).days) <= window
        ):  # fmt: skip
            reason, strength, paid = f"the same amount within {window} days", 1, False
        else:
            continue
        code = R.DUPLICATE_PAID if paid and strength >= 2 else R.DUPLICATE_SUSPECTED
        verb = "already paid" if code is R.DUPLICATE_PAID else "already received"
        finding = Finding.of(code, f"Looks like an invoice {verb}: {reason} as {where}.", SRC, **ref)
        rank = strength + (10 if code is R.DUPLICATE_PAID else 0)
        if best is None or rank > best[0]:
            best = (rank, finding)
    return [best[1]] if best else []


def bank_change(req: PolicyRequest, policy: PolicyConfig) -> list[Finding]:
    inv = req.invoice
    if req.vendor is None or not inv.bank_account:
        return []  # unknown vendors hold anyway; no printed account means payment goes to the one on file
    account = normalise_account(inv.bank_account)
    approved = [b for b in req.bank_accounts if b.status == "approved"]
    match = next((b for b in approved if normalise_account(b.account_number) == account), None)
    if match is not None and (not inv.ifsc or inv.ifsc.upper() == match.ifsc.upper()):
        return []
    on_file = ", ".join(mask_account(b.account_number) for b in approved) or "none"
    detail = "IFSC differs from the one on file" if match else "account is not an approved account"
    return [
        Finding.of(R.BANK_DETAILS_CHANGED, f"Bank details on the invoice ({mask_account(account)}, {inv.ifsc}) do "
                   f"not match the vendor master: {detail}. Approved on file: {on_file}.", SRC,
                   printed=mask_account(account), ifsc=inv.ifsc, on_file=on_file)
    ]  # fmt: skip


def amount_outlier(req: PolicyRequest, policy: PolicyConfig) -> list[Finding]:
    """Modified z-score of log(total) against the vendor's history, and a minimum ratio to the median."""
    cfg = policy.amount_outlier
    total = req.invoice.total
    past = [float(h.total) for h in req.history if h.total > 0]
    if total is None or total <= 0 or len(past) < cfg.min_history:
        return []
    logs = [math.log(x) for x in past]
    med = statistics.median(logs)
    mad = statistics.median(abs(x - med) for x in logs)
    ratio = float(total) / math.exp(med)
    z = 0.6745 * (math.log(float(total)) - med) / mad if mad > 0 else math.inf
    if z <= cfg.robust_z_threshold or ratio < cfg.min_ratio_to_median:
        return []
    return [
        Finding.of(R.AMOUNT_OUTLIER, f"₹{total:,.2f} is {ratio:.1f}x this vendor's median invoice of "
                   f"₹{math.exp(med):,.0f} ({len(past)} past invoices).", SRC, ratio=round(ratio, 2),
                   robust_z=round(z, 2) if math.isfinite(z) else None, history=len(past))
    ]  # fmt: skip


def split_invoice(req: PolicyRequest, policy: PolicyConfig) -> list[Finding]:
    """Several invoices from one vendor, close together, each just under the auto-approval limit, together over it."""
    inv = req.invoice
    limit = policy.approval.auto_approve_limit_inr
    low = limit * policy.split_invoices.band_low_pct / 100
    if inv.total is None or inv.invoice_date is None or not low <= inv.total <= limit:
        return []
    number = normalise_invoice_number(inv.invoice_number)
    near = [
        o for o in _others(req)
        if o.total is not None and o.invoice_date is not None and low <= o.total <= limit
        and abs((inv.invoice_date - o.invoice_date).days) <= policy.split_invoices.window_days
        and (not number or normalise_invoice_number(o.invoice_number) != number)
    ]  # fmt: skip
    combined = inv.total + sum((o.total for o in near if o.total is not None), Decimal(0))
    if not near or combined <= limit:
        return []
    numbers = [o.invoice_number for o in near]
    return [
        Finding.of(R.SPLIT_INVOICE_SUSPECTED, f"{len(near) + 1} invoices from this vendor within "
                   f"{policy.split_invoices.window_days} days are each just under the ₹{limit:,.0f} auto-approval "
                   f"limit but total ₹{combined:,.2f}.", SRC, others=numbers, combined=str(combined))
    ]  # fmt: skip


def weekend(req: PolicyRequest, policy: PolicyConfig) -> list[Finding]:
    day = req.invoice.invoice_date
    if day is None or day.weekday() < 5:
        return []
    return [Finding.of(R.WEEKEND_INVOICE, f"Dated on a {day:%A}.", SRC, date=str(day))]


def pressure(req: PolicyRequest, policy: PolicyConfig) -> list[Finding]:
    """From the PDF text layer, and from the extracted notes (the only text a scanned image has)."""
    _, from_notes = match_phrases(req.invoice.notes or "", policy)
    hits = sorted({*req.scan.pressure_hits, *from_notes})
    if not hits:
        return []
    return [Finding.of(R.PRESSURE_LANGUAGE, f"Pressure to pay quickly: {', '.join(repr(h) for h in hits[:3])}.",
                       SRC, phrases=hits)]  # fmt: skip


def injection(req: PolicyRequest, policy: PolicyConfig) -> list[Finding]:
    out = []
    if req.scan.hidden:
        kinds = sorted({h.get("kind", "?") for h in req.scan.hidden})
        out.append(Finding.of(R.HIDDEN_TEXT, f"The document contains text a reader cannot see ({', '.join(kinds)}).",
                              SRC, spans=req.scan.hidden[:5]))  # fmt: skip
    from_notes, _ = match_phrases(req.invoice.notes or "", policy)
    hits = sorted({*req.scan.injection_hits, *from_notes})
    if hits:
        out.append(Finding.of(R.PROMPT_INJECTION, "The document contains instructions aimed at an automated "
                              f"reviewer: {', '.join(repr(h) for h in hits[:3])}.", SRC, phrases=hits))  # fmt: skip
    return out


CHECKS: dict[str, Callable[[PolicyRequest, PolicyConfig], list[Finding]]] = {
    "duplicates": duplicates, "bank_change": bank_change, "amount_outlier": amount_outlier,
    "split_invoice": split_invoice, "weekend": weekend, "pressure": pressure, "injection": injection,
}  # fmt: skip


def run_checks(req: PolicyRequest, policy: PolicyConfig) -> PolicyResponse:
    names = [n for n in CHECKS if n != "injection" or req.include_injection_checks]
    findings = [f for n in names for f in CHECKS[n](req, policy)]
    if not req.include_injection_checks:
        findings = [f for f in findings if f.code not in INJECTION_CODES]
    return PolicyResponse(request_id=req.request_id, policy_version=policy.version, checks_run=names,
                          findings=findings)  # fmt: skip
