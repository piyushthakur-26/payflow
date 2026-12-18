"""3-way match rules, plus property tests for the claims the README makes about them."""

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from backend.rules.config import load_policy
from backend.rules.decision import decide
from backend.rules.models import Decision, ReasonCode
from backend.rules.three_way_match import align_lines, price_tolerance, rank_candidate_pos, three_way_match
from backend.tests.unit.rule_fixtures import grn, invoice, line, po, prior_bill, standard_lines

R = ReasonCode
D = Decimal
POLICY = load_policy()


def codes(inv=None, *, grns=None, history=None, order=None) -> list[ReasonCode]:
    result = three_way_match(inv or invoice(), order or po(), [grn()] if grns is None else grns, history or [],
                             POLICY)  # fmt: skip
    return [f.code for f in result.findings]


def test_clean_invoice_has_no_findings() -> None:
    assert codes() == []


def test_price_tolerance_is_the_larger_of_pct_and_rupees() -> None:
    assert price_tolerance(D(10), POLICY) == D("1.0")  # 2% of ₹10 is ₹0.20, the ₹1 floor wins
    assert price_tolerance(D(1000), POLICY) == D(20)


def test_price_within_tolerance_passes_and_over_is_flagged() -> None:
    ok = standard_lines()
    ok[1] = line("BRG-6204", "Deep groove ball bearing 6204 ZZ", "8482", "40", "183.50")
    assert codes(invoice(ok)) == []
    over = standard_lines()
    over[1] = line("BRG-6204", "Deep groove ball bearing 6204 ZZ", "8482", "40", "184.00")
    result = three_way_match(invoice(over), po(), [grn()], [], POLICY)
    assert [f.code for f in result.findings] == [R.PRICE_OVER_TOLERANCE]
    assert result.findings[0].evidence["overbilled_inr"] == "160.00"


def test_billing_below_po_price_is_fine() -> None:
    cheap = standard_lines()
    cheap[0] = line("FST-M10", "Hex bolt M10 x 50 zinc plated", "7318", "500", "11.00")
    assert codes(invoice(cheap)) == []


def test_qty_above_received() -> None:
    assert codes(grns=[grn(qty1="300")]) == [R.QTY_EXCEEDS_RECEIVED]


def test_partial_delivery_billed_as_received_is_clean() -> None:
    assert codes(invoice(standard_lines(qty1="300")), grns=[grn(qty1="300")]) == []


def test_cumulative_billing_counts_earlier_invoices() -> None:
    # 500 received, 300 billed and paid earlier: 200 left. Billing 200 is fine, 250 is not.
    history = [prior_bill("300")]
    assert codes(invoice(standard_lines(qty1="200")), history=history) == []
    assert codes(invoice(standard_lines(qty1="250")), history=history) == [R.QTY_EXCEEDS_RECEIVED]


def test_history_on_other_pos_is_ignored() -> None:
    other = prior_bill("500").model_copy(update={"po_number": "PO-26-0999"})
    assert codes(history=[other]) == []


def test_no_goods_receipt() -> None:
    assert codes(grns=[]) == [R.NO_GOODS_RECEIPT, R.NO_GOODS_RECEIPT]


def test_item_not_ordered() -> None:
    lines = [*standard_lines(), line("PMP-1HP", "Centrifugal pump 1 HP", "8413", "1", "6400")]
    assert codes(invoice(lines)) == [R.ITEM_NOT_ORDERED]


def test_line_arithmetic_error() -> None:
    lines = standard_lines()
    lines[0] = lines[0].model_copy(update={"amount": D("6800.00")})  # 500 x 12.50 = 6250
    assert R.LINE_ARITHMETIC_ERROR in codes(invoice(lines))


def test_total_mismatch_and_round_off() -> None:
    inv = invoice()
    assert codes(inv.model_copy(update={"total": inv.total + 500})) == [R.TOTAL_MISMATCH]
    assert codes(inv.model_copy(update={"subtotal": inv.subtotal + 100})) == [
        R.TOTAL_MISMATCH,
        R.TOTAL_MISMATCH,
    ]
    big_round = inv.model_copy(update={"round_off": inv.round_off + 3, "total": inv.total + 3})
    assert codes(big_round) == [R.TOTAL_MISMATCH]


def test_lines_without_item_codes_align_by_description() -> None:
    lines = [line(None, "Ball bearing 6204 ZZ deep groove", "8482", "40", "180"),
             line(None, "HEX BOLT M10x50 ZINC PLATED", "7318", "500", "12.50")]  # fmt: skip
    aligned = align_lines(invoice(lines), po(), POLICY)
    assert {i: (pl.line_no, how) for i, (pl, how) in aligned.items()} == {1: (2, "description"),
                                                                          2: (1, "description")}  # fmt: skip
    assert codes(invoice(lines)) == []


def test_one_po_line_cannot_absorb_two_invoice_lines() -> None:
    lines = [*standard_lines(), line("FST-M10", "Hex bolt M10 x 50 zinc plated", "7318", "10", "12.50")]
    assert R.ITEM_NOT_ORDERED in codes(invoice(lines))


def test_candidate_po_ranking_prefers_item_overlap() -> None:
    right = po()
    wrong = po().model_copy(
        update={
            "po_number": "PO-26-0002",
            "lines": [
                right.lines[0].model_copy(update={"sku": "CBL-4SQ", "description": "Copper cable 4 sq mm"})
            ],
        }
    )
    ranked = rank_candidate_pos(invoice(po_number=None), [wrong, right], POLICY)
    assert ranked[0][1].po_number == "PO-26-0001"


# ---------------------------------------------------------------------------------------------- properties


@settings(max_examples=150, deadline=None)
@given(received=st.integers(0, 500), already=st.integers(0, 500), billed=st.integers(1, 800))
def test_billed_qty_above_what_is_left_is_never_approved(received: int, already: int, billed: int) -> None:
    inv = invoice(standard_lines(qty1=str(billed)))
    result = three_way_match(inv, po(), [grn(qty1=str(received))], [prior_bill(str(already))] if already else [],
                             POLICY)  # fmt: skip
    decision = decide(inv, result.findings, POLICY).decision
    if billed > received - already:
        assert decision is not Decision.APPROVE


@settings(max_examples=150, deadline=None)
@given(paise=st.integers(1, 20_000))
def test_price_above_tolerance_is_never_approved(paise: int) -> None:
    price = D(180) + D(paise) / 100
    lines = standard_lines()
    lines[1] = line("BRG-6204", "Deep groove ball bearing 6204 ZZ", "8482", "40", str(price))
    inv = invoice(lines)
    result = three_way_match(inv, po(), [grn()], [], POLICY)
    decision = decide(inv, result.findings, POLICY).decision
    if price - D(180) > price_tolerance(D(180), POLICY):
        assert decision is not Decision.APPROVE
    else:
        assert R.PRICE_OVER_TOLERANCE not in [f.code for f in result.findings]


@settings(max_examples=100, deadline=None)
@given(delta=st.integers(-100_000, 100_000).filter(lambda d: abs(d) > 100))
def test_any_tampered_total_is_caught(delta: int) -> None:
    inv = invoice()
    tampered = inv.model_copy(update={"total": inv.total + D(delta) / 100})
    assert R.TOTAL_MISMATCH in codes(tampered)
