"""GST rules: GSTINs, tax type, rate by HSN and date, and tax amounts."""

import datetime as dt
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from backend.rules.config import load_gst_rates, load_policy
from backend.rules.decision import decide
from backend.rules.gst import gst_checks, in_text_layer
from backend.rules.gstin import CHARSET, make_gstin
from backend.rules.models import Decision, ReasonCode, Severity
from backend.tests.unit.rule_fixtures import COMPANY, VENDOR, VENDOR_KA, invoice, line, standard_lines

R = ReasonCode
D = Decimal
POLICY = load_policy()
RATES = load_gst_rates()


def check(inv, vendor=VENDOR, text: str = "", hint=None):
    return gst_checks(inv, vendor, COMPANY, RATES, POLICY, text, hint)


def codes(inv, vendor=VENDOR, text: str = "", hint=None) -> list[ReasonCode]:
    return [f.code for f in check(inv, vendor, text, hint).findings]


def test_clean_intra_and_inter_state() -> None:
    assert codes(invoice()) == []
    result = check(invoice(vendor=VENDOR_KA), VENDOR_KA)
    assert result.findings == []
    assert result.expected_tax_type == result.printed_tax_type == "inter"


def test_wrong_tax_type_both_ways() -> None:
    assert codes(invoice(intra=False)) == [R.TAX_TYPE_MISMATCH]
    assert codes(invoice(vendor=VENDOR_KA, intra=True), VENDOR_KA) == [R.TAX_TYPE_MISMATCH]


def test_mixed_tax_type_is_flagged() -> None:
    inv = invoice()
    assert R.TAX_TYPE_MISMATCH in codes(inv.model_copy(update={"igst": D(10)}))


def test_wrong_rate_is_reported_once() -> None:
    lines = standard_lines()
    lines[0] = line("FST-M10", "Hex bolt M10 x 50 zinc plated", "7318", "500", "12.50", rate="12")
    # The tax was computed at the printed 12%, so only the rate itself is wrong, not the arithmetic.
    assert codes(invoice(lines)) == [R.GST_RATE_MISMATCH]


def test_rate_depends_on_invoice_date() -> None:
    # Tyres (4011) moved from 28% to 18% on 22 Sep 2025.
    tyre = [line(None, "Truck tyre 10.00-20", "4011", "4", "21000", rate="28")]
    assert codes(invoice(tyre, invoice_date=dt.date(2025, 9, 1))) == []
    assert codes(invoice(tyre, invoice_date=dt.date(2025, 10, 1))) == [R.GST_RATE_MISMATCH]


def test_unknown_hsn_cannot_be_verified() -> None:
    assert codes(invoice([line(None, "Mystery item", "0101", "1", "100")])) == [R.GST_RATE_MISMATCH]


def test_missing_hsn_uses_the_po_line_hint() -> None:
    lines = [line("FST-M10", "Hex bolt", None, "500", "12.50")]
    assert codes(invoice(lines), hint={1: "7318"}) == []


def test_tax_amount_mismatch() -> None:
    inv = invoice()
    padded = inv.model_copy(update={"cgst": inv.cgst + 50, "sgst": inv.sgst + 50, "total": inv.total + 100})
    assert codes(padded) == [R.TAX_AMOUNT_MISMATCH]


def test_unequal_cgst_and_sgst() -> None:
    inv = invoice()
    skewed = inv.model_copy(update={"cgst": inv.cgst + 40, "sgst": inv.sgst - 40})
    assert codes(skewed) == [R.TAX_AMOUNT_MISMATCH]


def test_vendor_and_buyer_gstin_mismatch() -> None:
    other_entity = make_gstin("27", VENDOR.pan, entity="2")
    assert codes(invoice(vendor_gstin=other_entity)) == [R.GSTIN_VENDOR_MISMATCH]
    assert codes(invoice(buyer_gstin=make_gstin("27", "AAACZ9999Z"))) == [R.BUYER_GSTIN_MISMATCH]
    assert codes(invoice(buyer_gstin=None)) == [R.BUYER_GSTIN_MISMATCH]


def test_invalid_gstin_rejects_only_when_confirmed_in_text() -> None:
    bad = VENDOR.gstin[:-1] + ("A" if VENDOR.gstin[-1] != "A" else "B")
    inv = invoice(vendor_gstin=bad)
    confirmed = check(inv, text=f"GSTIN: {bad[:7]} {bad[7:]}\nTax Invoice").findings
    assert [(f.code, f.severity) for f in confirmed] == [(R.GSTIN_INVALID, Severity.REJECT),
                                                         (R.GSTIN_VENDOR_MISMATCH, Severity.HOLD)]  # fmt: skip
    from_image = check(inv, text="").findings
    assert from_image[0].severity is Severity.HOLD
    assert decide(inv, from_image, POLICY).decision is Decision.HOLD


def test_missing_supplier_gstin_holds() -> None:
    found = check(invoice(vendor_gstin=None)).findings
    assert [(f.code, f.severity) for f in found] == [(R.GSTIN_INVALID, Severity.HOLD)]


def test_unknown_vendor_uses_the_gstin_state() -> None:
    assert check(invoice(vendor=VENDOR_KA), vendor=None).expected_tax_type == "inter"


def test_text_layer_match_ignores_spacing_and_case() -> None:
    assert in_text_layer("27AACCA1234M1ZT", "gstin 27aacca1234 m1zt")
    assert not in_text_layer("27AACCA1234M1ZT", "27AACCA1234M1ZU")


# ---------------------------------------------------------------------------------------------- properties


@settings(max_examples=200, deadline=None)
@given(pos=st.integers(0, 14), ch=st.sampled_from(CHARSET))
def test_any_single_character_change_to_a_printed_gstin_is_never_approved(pos: int, ch: str) -> None:
    gstin = VENDOR.gstin
    changed = gstin[:pos] + ch + gstin[pos + 1 :]
    if changed == gstin:
        return
    inv = invoice(vendor_gstin=changed)
    findings = check(inv, text=changed).findings
    assert decide(inv, findings, POLICY).decision is not Decision.APPROVE


@settings(max_examples=100, deadline=None)
@given(intra=st.booleans(), inter_vendor=st.booleans())
def test_tax_type_is_flagged_exactly_when_it_is_wrong(intra: bool, inter_vendor: bool) -> None:
    vendor = VENDOR_KA if inter_vendor else VENDOR
    flagged = R.TAX_TYPE_MISMATCH in codes(invoice(vendor=vendor, intra=intra), vendor)
    assert flagged == (intra == inter_vendor)
