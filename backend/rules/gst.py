"""GST checks on an extracted invoice. Pure code: the rate table and the GSTIN maths decide, never the model.

- Supplier GSTIN: format and check character. An invalid GSTIN rejects only when that exact string is in the PDF's
  text layer; if it came from reading an image, one misread character must not reject a genuine invoice, so it
  holds instead.
- Supplier GSTIN against the vendor master, and buyer GSTIN against our own.
- Tax type: same state as the place of supply -> CGST + SGST, otherwise IGST.
- Rate per line from the HSN/SAC table on the invoice date, and the tax amounts recomputed from the line values.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

from pydantic import BaseModel, Field

from backend.rules import gstin as gstin_rules
from backend.rules.config import GstRateTable, PolicyConfig
from backend.rules.models import Company, ExtractedInvoice, Finding, ReasonCode, Severity, Vendor
from backend.rules.money import round2

R = ReasonCode


class GstLine(BaseModel):
    line: int
    hsn: str | None
    printed_rate: Decimal | None
    expected_rate: Decimal | None
    rate_source: str | None = None  # the rate table row that applied


class GstResult(BaseModel):
    supplier_state: str | None = None
    place_of_supply: str | None = None
    expected_tax_type: str | None = None  # intra | inter
    printed_tax_type: str | None = None  # intra | inter | mixed | none
    expected_tax: Decimal | None = None
    printed_tax: Decimal
    lines: list[GstLine] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


def in_text_layer(value: str, text_layer: str) -> bool:
    """True if the value is printed in the PDF text, ignoring spaces and case (layouts split GSTINs oddly)."""
    if not value or not text_layer:
        return False
    flat = re.sub(r"\s+", "", text_layer).upper()
    return gstin_rules.normalise(value) in flat


def printed_tax_type(invoice: ExtractedInvoice) -> str:
    split = invoice.cgst > 0 or invoice.sgst > 0
    if split and invoice.igst > 0:
        return "mixed"
    if split:
        return "intra"
    if invoice.igst > 0:
        return "inter"
    return "none"


def supplier_gstin_findings(
    invoice: ExtractedInvoice, vendor: Vendor | None, company: Company, text_layer: str
) -> list[Finding]:
    out: list[Finding] = []
    printed = gstin_rules.normalise(invoice.vendor_gstin)
    check = gstin_rules.validate(printed)
    if not printed:
        out.append(
            Finding.of(R.GSTIN_INVALID, "No supplier GSTIN found on the invoice.", "gst").model_copy(
                update={"severity": Severity.HOLD}
            )
        )
    elif not check.valid:
        confirmed = in_text_layer(printed, text_layer)
        finding = Finding.of(
            R.GSTIN_INVALID,
            f"Supplier GSTIN {printed} is not valid: {'; '.join(check.problems)}.",
            "gst", gstin=printed, problems=list(check.problems), confirmed_in_text_layer=confirmed,
        )  # fmt: skip
        if not confirmed:
            finding = finding.model_copy(
                update={
                    "severity": Severity.HOLD,
                    "message": finding.message
                    + " It was read from an image, so it may be a misread: check it.",
                }
            )
        out.append(finding)
    if vendor is not None and printed and printed != vendor.gstin:
        out.append(
            Finding.of(R.GSTIN_VENDOR_MISMATCH, f"Invoice GSTIN {printed} is not the GSTIN on file for "
                       f"{vendor.name} ({vendor.gstin}).", "gst", printed=printed, on_file=vendor.gstin)
        )  # fmt: skip
    buyer = gstin_rules.normalise(invoice.buyer_gstin)
    if buyer != company.gstin:
        what = f"Buyer GSTIN {buyer}" if buyer else "No buyer GSTIN"
        out.append(
            Finding.of(R.BUYER_GSTIN_MISMATCH, f"{what} on the invoice; ours is {company.gstin}. Input tax credit "
                       "depends on it.", "gst", printed=buyer or None, ours=company.gstin)
        )  # fmt: skip
    return out


def line_rates(
    invoice: ExtractedInvoice, rates: GstRateTable, day: dt.date | None, hsn_hint: dict[int, str]
) -> list[GstLine]:
    """Expected rate per line. `hsn_hint` (line -> HSN of the matched PO line) covers invoices with no HSN column."""
    out = []
    for i, ln in enumerate(invoice.lines, start=1):
        hsn = ln.hsn or hsn_hint.get(i)
        row = None
        if day is not None:
            row = rates.lookup(hsn, day) if hsn else None
            if row is None and hsn_hint.get(i) and hsn_hint[i] != hsn:
                row = rates.lookup(hsn_hint[i], day)
        out.append(
            GstLine(
                line=i, hsn=hsn, printed_rate=ln.gst_rate, expected_rate=row.rate if row else None,
                rate_source=f"{row.code} from {row.effective_from}" if row else None,
            )
        )  # fmt: skip
    return out


def expected_tax(invoice: ExtractedInvoice, rates: list[GstLine], intra: bool) -> Decimal | None:
    """Tax recomputed from the printed line values, rounded per line the way billing software does it.

    Uses the printed rate where there is one: a wrong rate is its own finding, and the amount check should only
    catch arithmetic that does not follow from what is printed.
    """
    total = Decimal(0)
    for ln, gl in zip(invoice.lines, rates, strict=True):
        rate = gl.printed_rate if gl.printed_rate is not None else gl.expected_rate
        if rate is None:
            return None
        if intra:
            total += 2 * round2(ln.amount * rate / 200)
        else:
            total += round2(ln.amount * rate / 100)
    return total


def gst_checks(
    invoice: ExtractedInvoice,
    vendor: Vendor | None,
    company: Company,
    rates: GstRateTable,
    policy: PolicyConfig,
    text_layer: str = "",
    hsn_hint: dict[int, str] | None = None,
) -> GstResult:
    hint = hsn_hint or {}
    findings = supplier_gstin_findings(invoice, vendor, company, text_layer)
    supplier_state = vendor.state_code if vendor else gstin_rules.state_of(invoice.vendor_gstin)
    pos = gstin_rules.state_code_from_text(invoice.place_of_supply) or company.state_code
    printed_type = printed_tax_type(invoice)
    result = GstResult(
        supplier_state=supplier_state, place_of_supply=pos, printed_tax_type=printed_type,
        printed_tax=invoice.tax_total,
    )  # fmt: skip
    if supplier_state is not None:
        result.expected_tax_type = "intra" if supplier_state == pos else "inter"
        if printed_type in ("intra", "inter", "mixed") and printed_type != result.expected_tax_type:
            want = "CGST + SGST" if result.expected_tax_type == "intra" else "IGST"
            findings.append(
                Finding.of(R.TAX_TYPE_MISMATCH, f"Supplier in state {supplier_state}, place of supply {pos}: "
                           f"the invoice should charge {want}.", "gst", supplier_state=supplier_state,
                           place_of_supply=pos, printed=printed_type, expected=result.expected_tax_type)
            )  # fmt: skip

    result.lines = line_rates(invoice, rates, invoice.invoice_date, hint)
    for gl in result.lines:
        if invoice.invoice_date is None:
            break  # no date, no applicable rate; the missing date already holds the invoice
        if gl.expected_rate is None:
            findings.append(
                Finding.of(R.GST_RATE_MISMATCH, f"Line {gl.line}: no GST rate on file for HSN {gl.hsn or '(none)'}"
                           f" on {invoice.invoice_date}, so the rate cannot be verified.", "gst", line=gl.line,
                           hsn=gl.hsn)
            )  # fmt: skip
        elif gl.printed_rate is not None and gl.printed_rate != gl.expected_rate:
            findings.append(
                Finding.of(R.GST_RATE_MISMATCH, f"Line {gl.line}: GST charged at {gl.printed_rate:g}%, but HSN "
                           f"{gl.hsn} is {gl.expected_rate:g}% on {invoice.invoice_date}.", "gst", line=gl.line,
                           hsn=gl.hsn, printed=str(gl.printed_rate), expected=str(gl.expected_rate),
                           rule=gl.rate_source)
            )  # fmt: skip

    # Tax amounts follow the tax type actually printed: charging the wrong type is reported once, above.
    intra = (
        printed_type == "intra" if printed_type in ("intra", "inter") else result.expected_tax_type == "intra"
    )
    result.expected_tax = expected_tax(invoice, result.lines, intra)
    tol = max(policy.match.amount_tolerance_inr, Decimal("0.01") * len(invoice.lines))
    if result.expected_tax is not None and abs(result.expected_tax - invoice.tax_total) > tol:
        findings.append(
            Finding.of(R.TAX_AMOUNT_MISMATCH, f"Tax should be ₹{result.expected_tax} on these line values, the "
                       f"invoice charges ₹{invoice.tax_total}.", "gst", expected=str(result.expected_tax),
                       printed=str(invoice.tax_total))
        )  # fmt: skip
    elif printed_type == "intra" and abs(invoice.cgst - invoice.sgst) > policy.match.amount_tolerance_inr:
        findings.append(
            Finding.of(R.TAX_AMOUNT_MISMATCH, f"CGST ₹{invoice.cgst} and SGST ₹{invoice.sgst} should be equal.",
                       "gst", cgst=str(invoice.cgst), sgst=str(invoice.sgst))
        )  # fmt: skip
    result.findings = findings
    return result
