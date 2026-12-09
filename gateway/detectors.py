"""Pattern detectors with real validation, not just regex.

A 14-digit number is only a national ID if it holds a real birth date and a
real governorate code; an IBAN must pass mod-97 and its country's length; a
card number must pass Luhn. That is what keeps accounting codes, invoice
numbers and order ids from being coded as personal data.

Arabic-Indic digits are mapped to ASCII first (one character for one, so every
offset stays valid in the original text).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


@dataclass(frozen=True)
class Hit:
    start: int
    end: int
    category: str
    normalised: str          # what the code is computed from


def ascii_digits(text: str) -> str:
    return text.translate(_DIGITS)


# ---- email ------------------------------------------------------------------
_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
NEVER_CODE_EMAIL = re.compile(r"^(?:no-?reply|do-?not-?reply|mailer-daemon|postmaster)@", re.I)


def emails(text: str, allow: frozenset[str] = frozenset()) -> list[Hit]:
    out = []
    for m in _EMAIL.finditer(text):
        addr = m.group().lower()
        if addr in allow or NEVER_CODE_EMAIL.match(addr):
            continue
        out.append(Hit(m.start(), m.end(), "EMAIL", addr))
    return out


# ---- Egyptian mobile numbers ----------------------------------------------------
_MOBILE = re.compile(r"(?<![\d+])(?:(?:\+|00)20[\s-]?|0)1[0125](?:[\s-]?\d){8}(?!\d)")


def phones(text: str) -> list[Hit]:
    out = []
    for m in _MOBILE.finditer(ascii_digits(text)):
        digits = re.sub(r"\D", "", m.group())
        national = "0" + digits[-10:]                 # +20 10…, 0020 10… and 010… are one number
        out.append(Hit(m.start(), m.end(), "PHONE", national))
    return out


# ---- Egyptian national ID -------------------------------------------------------
_NID = re.compile(r"(?<!\d)[23]\d{13}(?!\d)")
_GOVERNORATES = {1, 2, 3, 4, *range(11, 20), *range(21, 30), 31, 32, 33, 34, 35, 88}


def valid_national_id(nid: str, today: date | None = None) -> bool:
    century = 1900 if nid[0] == "2" else 2000
    try:
        born = date(century + int(nid[1:3]), int(nid[3:5]), int(nid[5:7]))
    except ValueError:
        return False
    return born <= (today or date.today()) and int(nid[7:9]) in _GOVERNORATES


def national_ids(text: str) -> list[Hit]:
    return [Hit(m.start(), m.end(), "NID", m.group())
            for m in _NID.finditer(ascii_digits(text)) if valid_national_id(m.group())]


# ---- IBAN -------------------------------------------------------------------------
_IBAN = re.compile(r"(?<![A-Z0-9])[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}(?![A-Z0-9])")
IBAN_LENGTHS = {"EG": 29, "SA": 24, "AE": 23, "GB": 22, "DE": 22, "FR": 27, "IT": 27, "NL": 18, "KW": 30, "QA": 29}


def valid_iban(iban: str) -> bool:
    if IBAN_LENGTHS.get(iban[:2]) != len(iban):
        return False
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1


def ibans(text: str) -> list[Hit]:
    out = []
    for m in _IBAN.finditer(ascii_digits(text)):
        compact = m.group().replace(" ", "")
        if valid_iban(compact):
            out.append(Hit(m.start(), m.end(), "IBAN", compact))
    return out


# ---- payment cards ------------------------------------------------------------------
_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")


def luhn(number: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def cards(text: str) -> list[Hit]:
    out = []
    for m in _CARD.finditer(ascii_digits(text)):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and luhn(digits) and len(set(digits)) > 1:
            out.append(Hit(m.start(), m.end(), "CARD", digits))
    return out


# Order is priority when two detectors claim overlapping text.
DETECTORS = (emails, ibans, national_ids, phones, cards)
