"""Decimal helpers and Indian number formatting."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

PAISE = Decimal("0.01")


def to_decimal(value: object) -> Decimal:
    """Parse numbers as printed on Indian invoices: '1,23,456.50', 'Rs. 500', '₹ 1,000'."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float):
        return Decimal(str(value))
    text = str(value).replace(",", "").replace("₹", "").replace("Rs.", "").replace("INR", "").strip()
    try:
        return Decimal(text)
    except InvalidOperation as err:
        raise ValueError(f"not a number: {value!r}") from err


def round2(value: Decimal) -> Decimal:
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


def round_rupee(value: Decimal) -> Decimal:
    return value.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def format_inr(value: Decimal | int | float, *, decimals: int = 2, symbol: str = "") -> str:
    """Indian digit grouping: 1234567.5 -> '12,34,567.50' (lakh/crore grouping)."""
    amount = round2(to_decimal(value)) if decimals == 2 else round_rupee(to_decimal(value))
    sign = "-" if amount < 0 else ""
    whole, _, frac = f"{abs(amount):.{decimals}f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    text = f"{whole}.{frac}" if decimals else whole
    return f"{sign}{symbol}{text}"
