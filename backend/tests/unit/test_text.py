import pytest

from backend.rules.text import mask_account, normalise_invoice_number


@pytest.mark.parametrize(
    ("a", "b"),
    [("INV-001", "INV001"), ("inv 1", "INV-0001"), ("KB/26-27/0153", "KB-2627-153"), ("A/B/C", "abc")],
)
def test_equivalent_numbers(a: str, b: str) -> None:
    assert normalise_invoice_number(a) == normalise_invoice_number(b)


def test_different_numbers() -> None:
    assert normalise_invoice_number("INV-0042") != normalise_invoice_number("INV-0042-R")
    assert normalise_invoice_number(None) == ""


def test_mask_account() -> None:
    assert mask_account("1234 5678 9012") == "XXXX9012"
    assert mask_account("12") == "XXXX"
