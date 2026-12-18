import datetime as dt
from decimal import Decimal

import pytest

from backend.rules.config import load_gst_rates, load_policy
from backend.rules.money import format_inr, to_decimal


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (Decimal("123456"), "1,23,456.00"),
        (Decimal("1234567.5"), "12,34,567.50"),
        (Decimal("999"), "999.00"),
        (Decimal("100000000"), "10,00,00,000.00"),
        (Decimal("-1500.256"), "-1,500.26"),
    ],
)
def test_indian_grouping(value: Decimal, text: str) -> None:
    assert format_inr(value) == text


def test_format_whole_rupees_with_symbol() -> None:
    assert format_inr(Decimal("100000"), decimals=0, symbol="₹") == "₹1,00,000"


@pytest.mark.parametrize(
    ("raw", "value"), [("1,23,456.50", "123456.50"), ("Rs. 500", "500"), ("₹ 1,000", "1000")]
)
def test_to_decimal(raw: str, value: str) -> None:
    assert to_decimal(raw) == Decimal(value)


def test_to_decimal_rejects_text() -> None:
    with pytest.raises(ValueError):
        to_decimal("twelve")


def test_policy_loads() -> None:
    policy = load_policy()
    assert policy.approval.auto_approve_limit_inr == Decimal(100000)
    assert policy.approval.dual_approval_limit_inr > policy.approval.auto_approve_limit_inr


def test_gst_rate_follows_effective_dates() -> None:
    table = load_gst_rates()
    before = table.lookup("40112010", dt.date(2025, 9, 21))
    after = table.lookup("40112010", dt.date(2025, 9, 22))
    assert before is not None and before.rate == 28
    assert after is not None and after.rate == 18


def test_gst_rate_unknown_hsn() -> None:
    assert load_gst_rates().lookup("0000", dt.date(2026, 1, 1)) is None
    assert load_gst_rates().lookup(None, dt.date(2026, 1, 1)) is None
