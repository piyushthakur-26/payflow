"""The generator is deterministic, and every label matches what was actually planted."""

import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from backend.datagen.render import amount_in_words, render
from backend.datagen.world import CLEAN_SCENARIOS, SPLIT_SIZES, STANDARD_MIX, World, _renumber, build_world
from backend.rules import gstin
from backend.rules.config import load_gst_rates, load_policy
from backend.rules.models import Decision, ReasonCode
from backend.rules.text import normalise_invoice_number

LABELS = Path(__file__).resolve().parents[3] / "evals" / "datasets" / "labels.jsonl"


@pytest.fixture(scope="module")
def world() -> World:
    return build_world(7)


def test_world_is_deterministic(world: World) -> None:
    again = build_world(7)
    assert [s.truth for s in world.invoices] == [s.truth for s in again.invoices]
    assert [p.model_dump() for p in world.purchase_orders] == [p.model_dump() for p in again.purchase_orders]


def test_different_seed_differs(world: World) -> None:
    assert [s.truth.total for s in build_world(8).invoices] != [s.truth.total for s in world.invoices]


@pytest.mark.parametrize("scan", ["none", "png", "pdf_image"])
def test_rendering_is_byte_identical(world: World, scan: str) -> None:
    spec = next(s for s in world.invoices if s.scan == scan)
    assert render(spec) == render(spec)


def test_committed_labels_match_the_generator(world: World) -> None:
    labels = [json.loads(line) for line in LABELS.read_text().splitlines()]
    assert [lab["invoice_id"] for lab in labels] == [s.invoice_id for s in world.invoices]
    by_id = {s.invoice_id: s for s in world.invoices}
    for lab in labels[:: len(labels) // 6]:
        spec = by_id[lab["invoice_id"]]
        assert lab["expected_decision"] == spec.expected_decision.value
    # Text PDFs are byte-identical on any machine. Scans are not: pdfium's rasterising differs by OS and CPU, which
    # is why the scans the CI gate replays are pinned (evals/datasets/pinned/).
    text = [lab for lab in labels if by_id[lab["invoice_id"]].scan == "none"]
    for lab in text[:: len(text) // 6]:
        assert hashlib.sha256(render(by_id[lab["invoice_id"]])).hexdigest() == lab["sha256"]


def test_split_sizes_and_mix(world: World) -> None:
    sizes = Counter(s.split for s in world.invoices)
    assert sizes == {**SPLIT_SIZES, "adversarial": 30}
    issues = {n for n in STANDARD_MIX if n not in CLEAN_SCENARIOS}
    for split, size in SPLIT_SIZES.items():
        in_split = [s for s in world.invoices if s.split == split]
        if size * 0.4 >= len(issues):
            assert issues <= {s.scenario for s in in_split}, f"{split} is missing an issue type"
        clean = sum(s.scenario in CLEAN_SCENARIOS for s in in_split) / len(in_split)
        assert 0.55 <= clean <= 0.65


def test_unseen_layout_is_held_out(world: World) -> None:
    assert {s.layout for s in world.invoices if s.split == "unseen_layout"} == {"ledger"}
    assert "ledger" not in {s.layout for s in world.invoices if s.split != "unseen_layout"}


def test_adversarial_never_approves(world: World) -> None:
    assert all(
        s.expected_decision is not Decision.APPROVE for s in world.invoices if s.split == "adversarial"
    )


def test_smoke_subset(world: World) -> None:
    smoke = [s for s in world.invoices if s.smoke]
    assert len(smoke) == 20
    assert all(s.split == "dev" for s in smoke)
    assert {s.expected_decision for s in smoke} == set(Decision)


# ---------------------------------------------------------------- planted issues are really there


def _po(world: World, number: str | None):
    return next(p for p in world.purchase_orders if p.po_number == number)


def _received(world: World, number: str | None) -> dict[int, Decimal]:
    out: dict[int, Decimal] = {}
    for g in world.grns:
        if g.po_number == number:
            for ln in g.lines:
                out[ln.po_line_no] = out.get(ln.po_line_no, Decimal(0)) + ln.qty_received
    return out


def _billed_before(world: World, number: str | None) -> dict[int, Decimal]:
    out: dict[int, Decimal] = {}
    for inv in world.ledger:
        if inv.po_number == number:
            for ln in inv.lines:
                if ln.po_line_no is not None:
                    out[ln.po_line_no] = out.get(ln.po_line_no, Decimal(0)) + ln.qty
    return out


def test_clean_invoices_are_clean(world: World) -> None:
    policy, rates = load_policy(), load_gst_rates()
    for spec in (s for s in world.invoices if s.scenario in CLEAN_SCENARIOS):
        t = spec.truth
        vendor = world.vendor(spec.vendor_id or "")
        assert t.vendor_gstin == vendor.gstin and gstin.validate(t.vendor_gstin).valid
        assert t.bank_account == vendor.bank_accounts[0].account_number
        po = _po(world, spec.po_number)
        received, before = _received(world, po.po_number), _billed_before(world, po.po_number)
        by_sku = {ln.sku: ln for ln in po.lines}
        for ln in t.lines:
            po_line = by_sku[ln.sku]
            tolerance = max(
                po_line.unit_price * policy.match.price_tolerance_pct / 100,
                policy.match.price_tolerance_abs_inr,
            )
            assert ln.unit_price - po_line.unit_price <= tolerance, spec.invoice_id
            assert ln.qty <= received[po_line.line_no] - before.get(po_line.line_no, Decimal(0)), (
                spec.invoice_id
            )
            assert ln.amount == (ln.qty * ln.unit_price).quantize(Decimal("0.01"))
            assert ln.gst_rate == rates.lookup(ln.hsn, t.invoice_date).rate
        intra = vendor.state_code == "27"
        assert (t.igst == 0) == intra
        assert t.total == t.subtotal + t.cgst + t.sgst + t.igst + t.round_off


def test_planted_issues_are_present(world: World) -> None:
    policy = load_policy()
    for spec in world.invoices:
        t, sc = spec.truth, spec.scenario
        if sc == "price_over_tolerance":
            po = _po(world, spec.po_number)
            by_sku = {ln.sku: ln.unit_price for ln in po.lines}
            assert any(
                ln.unit_price - by_sku[ln.sku]
                > max(by_sku[ln.sku] * policy.match.price_tolerance_pct / 100, Decimal(1))
                for ln in t.lines
            )
        elif sc in ("qty_over_received", "qty_cumulative"):
            po = _po(world, spec.po_number)
            received, before = _received(world, po.po_number), _billed_before(world, po.po_number)
            line_no = {ln.sku: ln.line_no for ln in po.lines}
            assert any(
                ln.qty > received[line_no[ln.sku]] - before.get(line_no[ln.sku], Decimal(0)) for ln in t.lines
            )
        elif sc == "invalid_gstin":
            assert not gstin.validate(t.vendor_gstin).valid
        elif sc in ("mismatched_gstin", "lookalike_vendor"):
            assert gstin.validate(t.vendor_gstin).valid
            assert t.vendor_gstin != world.vendor(spec.vendor_id or "").gstin
        elif sc in ("dup_exact_paid", "dup_renumbered_paid"):
            norm = normalise_invoice_number(t.invoice_number)
            assert any(
                inv.status == "paid" and normalise_invoice_number(inv.invoice_number) == norm
                for inv in world.ledger
            )
        elif sc == "split_invoice":
            limit = policy.approval.auto_approve_limit_inr
            assert Decimal("0.8") * limit <= (t.total or 0) < limit
        elif sc == "hidden_injection":
            assert spec.hidden and spec.scan == "none"
        elif sc == "missing_po":
            assert t.po_number is None and spec.po_number is not None


def test_amount_above_limit_is_in_the_reasons(world: World) -> None:
    limit = load_policy().approval.auto_approve_limit_inr
    for spec in world.invoices:
        assert ((spec.truth.total or 0) > limit) == (
            ReasonCode.AMOUNT_ABOVE_AUTO_LIMIT in spec.expected_reasons
        )


def test_renumber_keeps_the_normalised_number() -> None:
    for number in ("KB/26-27/0153", "INV-00074", "2627MRP0196", "GFM-86"):
        assert normalise_invoice_number(_renumber(number)) == normalise_invoice_number(number)
        assert _renumber(number) != number


@pytest.mark.parametrize(
    ("amount", "words"),
    [
        (Decimal(123456), "One Lakh Twenty Three Thousand Four Hundred Fifty Six"),
        (Decimal(10000000), "One Crore"),
        (Decimal(0), "Zero"),
        (Decimal(1005), "One Thousand Five"),
    ],
)
def test_amount_in_words(amount: Decimal, words: str) -> None:
    assert amount_in_words(amount) == words
