import pytest
from hypothesis import given
from hypothesis import strategies as st

from backend.rules import gstin
from backend.rules.gstin import CHARSET, make_gstin, state_code_from_text, validate

# Synthetic GSTINs (fictional PANs) with check characters computed independently of this module.
KNOWN_VALID = ["27AACCA1234M1ZT", "29BKVPS4821Q2ZV", "33AAFFK7710D1ZR"]


@pytest.mark.parametrize("value", KNOWN_VALID)
def test_known_valid(value: str) -> None:
    assert validate(value).valid


def test_lowercase_and_spaces_are_normalised() -> None:
    assert validate(" 27aacca1234m1zt ").valid


@pytest.mark.parametrize(
    ("value", "problem"),
    [
        ("27AACCA1234M1ZU", "check character"),
        ("27AACCA1234M1Z", "length"),
        ("99AACCA1234M1ZT", "state code"),
        ("27AACXA1234M1ZT", "PAN"),
        ("27AACCA1234M1YT", "pattern"),
        ("", "length"),
    ],
)
def test_invalid(value: str, problem: str) -> None:
    result = validate(value)
    assert not result.valid
    assert any(problem in p for p in result.problems)


def test_none_is_invalid() -> None:
    assert not validate(None).valid


pans = st.builds(
    lambda a, t, b, d, e: f"{a}{t}{b}{d}{e}",
    st.text("ABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=3, max_size=3),
    st.sampled_from("ABCFGHLJPTK"),
    st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    st.text("0123456789", min_size=4, max_size=4),
    st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
)


@given(state=st.sampled_from(sorted(gstin.STATE_CODES)), pan=pans, entity=st.sampled_from("123456789ABC"))
def test_generated_gstins_validate(state: str, pan: str, entity: str) -> None:
    assert validate(make_gstin(state, pan, entity)).valid


@given(pan=pans, pos=st.integers(0, 13), replacement=st.sampled_from(CHARSET))
def test_any_single_character_change_breaks_the_check(pan: str, pos: int, replacement: str) -> None:
    value = make_gstin("27", pan)
    if value[pos] == replacement:
        return
    changed = value[:pos] + replacement + value[pos + 1 :]
    assert gstin.check_character(changed[:14]) != changed[14]


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("27", "27"),
        ("27-Maharashtra", "27"),
        ("Karnataka (29)", "29"),
        ("tamil nadu", "33"),
        ("Atlantis", None),
        (None, None),
    ],
)
def test_state_code_from_text(text: str | None, code: str | None) -> None:
    assert state_code_from_text(text) == code
