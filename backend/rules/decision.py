"""The decision engine: findings in, APPROVE / HOLD / REJECT out. Pure code, no model involved.

Safety properties (tested with Hypothesis):
- monotonic: adding a finding never makes the decision less strict;
- an APPROVE requires no hold/reject finding, full extraction confidence, and a total within the auto limit;
- REJECT only comes from reject-severity findings.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field

from backend.rules.config import PolicyConfig
from backend.rules.models import Decision, ExtractedInvoice, Finding, ReasonCode, Severity, stricter

R = ReasonCode


class DecisionResult(BaseModel):
    decision: Decision
    findings: list[Finding] = Field(default_factory=list)
    required_approvers: int = 1

    @property
    def reason_codes(self) -> list[ReasonCode]:
        """Codes that affect the decision (info findings excluded), in first-seen order."""
        seen: dict[ReasonCode, None] = {}
        for f in self.findings:
            if f.severity is not Severity.INFO:
                seen.setdefault(f.code, None)
        return list(seen)


def completeness_findings(invoice: ExtractedInvoice | None, policy: PolicyConfig) -> list[Finding]:
    """Findings about the extraction itself: missing document, missing fields, low confidence."""
    if invoice is None:
        return [Finding.of(R.EXTRACTION_FAILED, "The invoice could not be read.", "extraction")]
    out: list[Finding] = []
    if not invoice.invoice_number:
        out.append(Finding.of(R.MISSING_INVOICE_NUMBER, "No invoice number was found.", "extraction"))
    if invoice.invoice_date is None:
        out.append(Finding.of(R.MISSING_INVOICE_DATE, "No invoice date was found.", "extraction"))
    if invoice.total is None or not invoice.lines:
        out.append(
            Finding.of(R.EXTRACTION_FAILED, "The total or the line items could not be read.", "extraction")
        )
    confidence = invoice.min_critical_confidence()
    if confidence < policy.approval.min_extraction_confidence:
        out.append(
            Finding.of(
                R.EXTRACTION_LOW_CONFIDENCE,
                f"Key fields were read with low confidence ({confidence:.2f}).",
                "extraction",
                confidence=round(confidence, 2),
                threshold=policy.approval.min_extraction_confidence,
            )
        )
    return out


def decide(invoice: ExtractedInvoice | None, findings: list[Finding], policy: PolicyConfig) -> DecisionResult:
    """Combine all findings into the decision. Starts from APPROVE and can only move towards REJECT."""
    all_findings = [*completeness_findings(invoice, policy), *findings]
    total = invoice.total if invoice is not None and invoice.total is not None else None
    limit = policy.approval.auto_approve_limit_inr
    if total is not None and total > limit:
        all_findings.append(
            Finding.of(
                R.AMOUNT_ABOVE_AUTO_LIMIT,
                f"Total ₹{total:,.2f} is above the auto-approval limit of ₹{limit:,.0f}.",
                "decision",
                total=str(total),
                limit=str(limit),
            )
        )
    decision = Decision.APPROVE
    for f in all_findings:
        if f.severity is Severity.REJECT:
            decision = stricter(decision, Decision.REJECT)
        elif f.severity is Severity.HOLD:
            decision = stricter(decision, Decision.HOLD)
    dual = policy.approval.dual_approval_limit_inr
    approvers = 2 if total is not None and total > dual else 1
    return DecisionResult(decision=decision, findings=_dedupe(all_findings), required_approvers=approvers)


def downgrade_only(previous: Decision, proposed: Decision) -> Decision:
    """A later stage may make a decision stricter, never looser."""
    return stricter(previous, proposed)


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[ReasonCode, str]] = set()
    out = []
    for f in findings:
        key = (f.code, f.message)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def total_or_zero(invoice: ExtractedInvoice | None) -> Decimal:
    return invoice.total if invoice is not None and invoice.total is not None else Decimal(0)
