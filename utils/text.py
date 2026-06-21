"""Text cleaning and name/noise heuristics for WhatsApp exports.

Keyword lists live here so the parser stays easy to extend: add a word to the
relevant set to teach the heuristics about a new product, address or place.
"""

import re

_INVISIBLE_RE = re.compile(r"[\u200E\u200F\u202A-\u202E﻿]")
_EDITED_MARKER_RE = re.compile(r"<Ova je poruka uređena>\s*$")
_NUMBERING_RE = re.compile(r"^\s*\d{1,3}\s*[.)]\s*")

# Field labels that prefix real data, e.g. "Ime: Petar Petrović". A line that is
# only a label collapses to "" and is rejected as a name.
_LABEL_RE = re.compile(
    r"^\s*("
    r"ime i prezime|ime|adresa|podaci za slanje|podaci|mobilni|mob|"
    r"telefon|tel|broj telefona|kontakt|mesto|grad|po[sš]tanski( broj)?|"
    r"подаци за слање|подаци|име и презиме|име|адреса|мобилни|моб|"
    r"телефон|тел|контакт|место|град|поштански( број)?"
    r")\s*[:.\-]?\s*",
    re.IGNORECASE,
)

_SYSTEM_MARKERS = (
    "izostavljen",
    "izbrisali ste ovu poruku",
    "ova poruka je izbrisana",
    "poruke i pozivi zaštićeni",
    "izradili ste grupu",
    "promijenili ste",
    "promenili ste",
    "šifriranjem",
    "this message was deleted",
)

_PRODUCT_WORDS = {
    "caj", "čaj", "kaps", "kapsule", "kapsula", "thin", "thini", "thinical",
    "trex", "paket", "kom", "kutija", "kutije", "cena", "rsd", "din", "a1",
}

_ADDRESS_WORDS = {
    "ulica", "ul", "put", "bulevar", "bul", "naselje", "nas", "trg", "bb",
    "broj", "br", "stan", "sprat", "ulaz", "lamela", "blok", "kej",
}

# Multi-word place names that would otherwise be mistaken for person names.
_CITY_BLOCKLIST = {
    "novi sad", "novi beograd", "novi pazar", "stari grad", "sremska mitrovica",
    "sremska kamenica", "gornji milanovac", "donji milanovac", "backa palanka",
    "bačka palanka", "backa topola", "bačka topola", "kosovska mitrovica",
    "sremski karlovci", "vrnjacka banja", "vrnjačka banja", "stara pazova",
    "bela crkva", "velika plana", "veliko gradiste", "mali zvornik",
}


def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def strip_invisibles(text: str) -> str:
    return _INVISIBLE_RE.sub("", text)


def clean_line(line: str) -> str:
    """Strip invisibles, the edited marker, leading numbering and field labels."""
    line = strip_invisibles(line)
    line = _EDITED_MARKER_RE.sub("", line)
    line = _NUMBERING_RE.sub("", line)
    line = _LABEL_RE.sub("", line)
    return line.strip()


def is_system_message(text: str) -> bool:
    lowered = strip_invisibles(text).lower()
    if not lowered.strip():
        return True
    return any(marker in lowered for marker in _SYSTEM_MARKERS)


def _is_product_line(words: list[str]) -> bool:
    return any(w.strip(".,").lower() in _PRODUCT_WORDS for w in words)


def _is_address_line(words: list[str]) -> bool:
    return any(w.strip(".,").lower() in _ADDRESS_WORDS for w in words)


def looks_like_name(line: str) -> bool:
    """A name is 2-4 capitalised, digit-free alphabetic words (Latin or Cyrillic)."""
    line = line.strip().strip(".,")
    if not line or not line[0].isupper():
        return False
    if any(ch.isdigit() for ch in line):
        return False
    if line.lower() in _CITY_BLOCKLIST:
        return False

    words = line.split()
    if not (2 <= len(words) <= 4):
        return False
    if _is_product_line(words) or _is_address_line(words):
        return False

    for word in words:
        core = word.replace("-", "").replace("'", "").replace(".", "")
        if len(core) < 2 or not core.isalpha():
            return False
    return True
