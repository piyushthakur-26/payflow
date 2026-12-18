"""Extraction QA: snapping IDs to the text layer, suspect fields, and merging a re-read."""

from decimal import Decimal

from backend.agents.extraction_qa import check_extraction, find_suspects, merge_reread, snap_identifiers
from backend.rules.config import load_policy
from backend.tests.unit.rule_fixtures import VENDOR, invoice

POLICY = load_policy()


def text_for(inv) -> str:
    return (
        f"TAX INVOICE\nGSTIN: {inv.vendor_gstin}\nInvoice No: {inv.invoice_number}  PO Ref: {inv.po_number}\n"
        f"Buyer GSTIN {inv.buyer_gstin}\nA/c No: 1234 5678 9012  IFSC: HDFC0123456\nTotal {inv.total}"
    )


def test_correct_ids_are_left_alone() -> None:
    inv = invoice()
    snapped, changes = snap_identifiers(inv, text_for(inv))
    assert changes == {} and snapped == inv


def test_one_misread_character_snaps_to_the_printed_gstin() -> None:
    inv = invoice()
    wrong = VENDOR.gstin[:6] + ("8" if VENDOR.gstin[6] != "8" else "3") + VENDOR.gstin[7:]
    snapped, changes = snap_identifiers(inv.model_copy(update={"vendor_gstin": wrong}), text_for(inv))
    assert snapped.vendor_gstin == VENDOR.gstin
    assert changes == {"vendor_gstin": {"from": wrong, "to": VENDOR.gstin}}


def test_vendor_gstin_never_snaps_to_the_buyer_gstin() -> None:
    inv = invoice()
    text = f"Buyer GSTIN {inv.buyer_gstin}"  # the vendor's GSTIN is not printed at all
    near_buyer = inv.buyer_gstin[:-1] + ("A" if inv.buyer_gstin[-1] != "A" else "B")
    snapped, changes = snap_identifiers(inv.model_copy(update={"vendor_gstin": near_buyer}), text)
    assert changes == {} and snapped.vendor_gstin == near_buyer


def test_far_off_values_are_not_snapped() -> None:
    inv = invoice()
    snapped, changes = snap_identifiers(inv.model_copy(update={"invoice_number": "ZZ-999"}), text_for(inv))
    assert changes == {} and snapped.invoice_number == "ZZ-999"


def test_bank_account_printed_in_groups_snaps() -> None:
    inv = invoice(bank_account="123456789013")
    snapped, _ = snap_identifiers(inv, text_for(inv))
    assert snapped.bank_account == "123456789012"


def test_no_text_layer_means_no_snapping_and_no_text_suspects() -> None:
    inv = invoice(invoice_number="SOMETHING-ELSE")
    assert snap_identifiers(inv, "") == (inv, {})
    assert find_suspects(inv, "", POLICY) == {}


def test_suspects() -> None:
    inv = invoice()
    text = text_for(inv)
    assert find_suspects(inv, text, POLICY) == {}
    assert find_suspects(inv.model_copy(update={"invoice_number": None}), text, POLICY) == {
        "invoice_number": "missing"}  # fmt: skip
    low = inv.model_copy(update={"confidence": {"total": 0.4}})
    assert "total" in find_suspects(low, text, POLICY)
    assert "totals" in find_suspects(inv.model_copy(update={"total": inv.total + 50}), text, POLICY)
    bad_line = inv.lines[0].model_copy(update={"amount": inv.lines[0].amount + 10})
    assert find_suspects(inv.model_copy(update={"lines": [bad_line, inv.lines[1]]}), text, POLICY)["lines"]


def test_ids_printed_in_the_text_layer_count_as_confirmed() -> None:
    inv = invoice().model_copy(update={"confidence": {"invoice_number": 0.5, "vendor_gstin": 0.6}})
    qa = check_extraction(inv, text_for(inv), POLICY)
    assert qa.invoice.confidence["invoice_number"] == qa.invoice.confidence["vendor_gstin"] == 1.0
    assert qa.suspects == {}


def test_merge_takes_only_requested_fields_the_model_returned() -> None:
    current = invoice(invoice_number=None)
    reread = invoice(invoice_number="GF-140", total=Decimal(1))
    merged = merge_reread(current, reread, ["invoice_number"], provided={"invoice_number", "total"})
    assert merged.invoice_number == "GF-140"
    assert merged.total == current.total
    kept = merge_reread(current, invoice(invoice_number=None), ["invoice_number"], provided=set())
    assert kept.invoice_number is None
