"""Serbian mobile number recognition and normalisation."""

import re

# Loosely matches anything that could be a Serbian mobile number; normalize_phone
# decides whether a candidate is actually valid.
_CANDIDATE_RE = re.compile(r"(?:\+?381|0)\s*6(?:[\s/.\-]*\d){7,9}")

_MOBILE_CODES = {"60", "61", "62", "63", "64", "65", "66", "68", "69"}


def normalize_phone(raw: str) -> str | None:
    """Normalise a raw phone string to canonical +381XXXXXXXX form, or None."""
    if not raw:
        return None

    digits = re.sub(r"\D", "", raw)
    if digits.startswith("381"):
        national = digits[3:]
    elif digits.startswith("0"):
        national = digits[1:]
    else:
        national = digits

    if not (8 <= len(national) <= 9):
        return None
    if national[:2] not in _MOBILE_CODES:
        return None
    return "+381" + national


def find_phone(text: str) -> str | None:
    """Return the first valid Serbian mobile number found in *text*, or None."""
    for match in _CANDIDATE_RE.finditer(text):
        normalized = normalize_phone(match.group(0))
        if normalized:
            return normalized
    return None
