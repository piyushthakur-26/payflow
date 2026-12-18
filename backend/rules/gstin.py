"""GSTIN structure and check-digit validation.

A GSTIN is 15 characters: 2-digit state code, the holder's 10-character PAN, an entity number (1-9, A-Z), the letter
`Z` (reserved) and a check character. The check character is a mod-36 weighted sum over the first 14 characters with
weights alternating 1, 2 (digits 0-9 then letters A-Z have values 0-35); each product contributes its base-36 digits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# State and UT codes used in GSTINs (CBIC state code list). 25 (Daman and Diu) merged into 26 in 2020 but GSTINs
# issued earlier remain valid; 97 is "Other Territory".
STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "25": "Daman and Diu", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "28": "Andhra Pradesh (old)", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}  # fmt: skip

_STATE_BY_NAME = {name.lower(): code for code, name in STATE_CODES.items()}

PAN_RE = re.compile(r"^[A-Z]{3}[ABCFGHLJPTK][A-Z][0-9]{4}[A-Z]$")
_GSTIN_SHAPE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
# For finding GSTIN-shaped strings in free text (e.g. a PDF text layer).
GSTIN_IN_TEXT = re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")


def check_character(first14: str) -> str:
    """The check character for the first 14 characters of a GSTIN."""
    total = 0
    for i, char in enumerate(first14):
        product = CHARSET.index(char) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return CHARSET[(36 - total % 36) % 36]


def make_gstin(state_code: str, pan: str, entity: str = "1") -> str:
    """Build a structurally valid GSTIN (used by the synthetic data generator and tests)."""
    first14 = f"{state_code}{pan}{entity}Z"
    return first14 + check_character(first14)


@dataclass(frozen=True)
class GstinCheck:
    valid: bool
    problems: tuple[str, ...] = ()


def normalise(gstin: str | None) -> str:
    return re.sub(r"[\s-]", "", gstin or "").upper()


def validate(gstin: str | None) -> GstinCheck:
    """Check length, character classes, state code, embedded PAN and the check character."""
    value = normalise(gstin)
    problems: list[str] = []
    if len(value) != 15:
        return GstinCheck(False, (f"length is {len(value)}, expected 15",))
    if not _GSTIN_SHAPE.match(value):
        problems.append("does not match the GSTIN pattern (SS + PAN + entity + Z + check)")
    if value[:2] not in STATE_CODES:
        problems.append(f"unknown state code {value[:2]}")
    if not PAN_RE.match(value[2:12]):
        problems.append(f"embedded PAN {value[2:12]} is not a valid PAN pattern")
    if all(c in CHARSET for c in value[:14]) and check_character(value[:14]) != value[14]:
        problems.append(f"check character is {value[14]}, expected {check_character(value[:14])}")
    return GstinCheck(not problems, tuple(problems))


def state_of(gstin: str | None) -> str | None:
    value = normalise(gstin)
    return value[:2] if len(value) >= 2 and value[:2] in STATE_CODES else None


def state_code_from_text(value: str | None) -> str | None:
    """'27', '27-Maharashtra', 'Maharashtra (27)' or 'Maharashtra' -> '27'."""
    if not value:
        return None
    digits = re.search(r"\b(\d{2})\b", value)
    if digits and digits.group(1) in STATE_CODES:
        return digits.group(1)
    cleaned = re.sub(r"[^a-z ]", " ", value.lower())
    cleaned = " ".join(cleaned.split())
    return _STATE_BY_NAME.get(cleaned)
