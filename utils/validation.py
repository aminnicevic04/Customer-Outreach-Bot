"""Campaign-readiness checks: a record is messageable only if both its phone
and name pass. Noisy records stay in the database for auditing but are excluded
from the clean export.
"""

import re

from .text import _CITY_BLOCKLIST

_VALID_PHONE_RE = re.compile(r"^\+3816\d{6,8}$")

# Single-word place names that are not valid person names (the multi-word
# _CITY_BLOCKLIST handles the rest).
_CITY_TOKENS = {
    "beograd", "београд", "niš", "nis", "ниш", "kragujevac", "крагујевац",
    "subotica", "суботица", "čačak", "cacak", "чачак", "pančevo", "pancevo",
    "панчево", "kraljevo", "краљево", "leskovac", "лесковац", "zrenjanin",
    "зрењанин", "valjevo", "ваљево", "šabac", "sabac", "шабац", "užice",
    "uzice", "ужице", "vranje", "врање", "sombor", "сомбор", "požarevac",
    "pozarevac", "пожаревац", "smederevo", "смедерево", "loznica", "лозница",
    "pirot", "пирот", "zaječar", "zajecar", "зајечар", "kikinda", "кикинда",
    "vršac", "vrsac", "вршац", "jagodina", "јагодина", "kruševac", "krusevac",
    "крушевац", "palilula", "палилула", "zvezdara", "звездара", "vračar",
    "vracar", "врачар", "zemun", "земун",
}


def is_valid_phone(phone: str) -> bool:
    return bool(phone) and bool(_VALID_PHONE_RE.match(phone))


def is_valid_name(name: str) -> bool:
    if not name:
        return False
    cleaned = name.strip().strip(".,").lower()
    if cleaned in _CITY_BLOCKLIST:
        return False

    tokens = [t.strip(".,-") for t in cleaned.split()]
    if not (2 <= len(tokens) <= 4):
        return False
    if any(t in _CITY_TOKENS for t in tokens):
        return False
    return True


def is_valid_customer(name: str, phone: str) -> bool:
    return is_valid_name(name) and is_valid_phone(phone)
