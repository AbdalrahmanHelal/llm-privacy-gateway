from datetime import date

import pytest

from gateway.detectors import cards, emails, ibans, luhn, national_ids, phones, valid_iban, valid_national_id


@pytest.mark.parametrize("nid,ok", [
    ("29001010123456", True),    # 1990-01-01, Cairo
    ("30502291234567", False),   # 2005-02-29 does not exist
    ("29013010123456", False),   # month 13
    ("29001019923456", False),   # governorate 99 does not exist
    ("33001010123456", False),   # born in 2030: in the future
])
def test_national_id_needs_a_real_date_and_governorate(nid, ok):
    assert valid_national_id(nid, today=date(2026, 12, 1)) is ok


def test_fourteen_digit_order_number_is_not_an_id():
    assert national_ids("order 20250101123456") == []


@pytest.mark.parametrize("text", ["01012345678", "+20 101 234 5678", "00201012345678", "010-1234-5678",
                                  "٠١٠١٢٣٤٥٦٧٨"])
def test_mobile_formats_are_one_number(text):
    (hit,) = phones(text)
    assert hit.normalised == "01012345678" and (hit.start, hit.end) == (0, len(text))


def test_landlines_and_accounting_codes_are_not_phones():
    assert phones("account 0223456789 and code 1012345678") == []


def test_iban_checksum_and_country_length():
    assert valid_iban("EG380019000500000000263180002")
    assert not valid_iban("EG380019000500000000263180003")
    assert not valid_iban("EG38001900050000000026318000")
    assert [h.normalised for h in ibans("to EG38 0019 0005 0000 0000 2631 8000 2.")] == ["EG380019000500000000263180002"]


def test_cards_need_luhn():
    assert luhn("4111111111111111") and not luhn("4111111111111112")
    assert [h.normalised for h in cards("card 4111 1111 1111 1111")] == ["4111111111111111"]
    assert cards("ref 4111 1111 1111 1112") == [] and cards("0000000000000000") == []


def test_emails_skip_no_reply_and_allowed_addresses():
    text = "mail a.b@example.com, noreply@example.com and bot@company.test"
    assert [h.normalised for h in emails(text, frozenset({"bot@company.test"}))] == ["a.b@example.com"]


def _with_check_digits(country: str, bban: str) -> str:
    """Build an IBAN whose mod-97 checksum is right, whatever its length."""
    number = int("".join(str(int(c, 36)) for c in bban + country + "00"))
    return f"{country}{98 - number % 97:02d}{bban}"


def test_iban_wrong_check_digits_are_rejected():
    assert not valid_iban("EG370019000500000000263180002")      # checksum lands on 0, not 1


def test_iban_with_valid_checksum_but_wrong_length_is_rejected():
    short = _with_check_digits("EG", "00190005000000002631")    # 24 characters; Egypt needs 29
    number = int("".join(str(int(c, 36)) for c in short[4:] + short[:4]))
    assert number % 97 == 1 and not valid_iban(short)


def test_luhn_doubling_over_nine():
    assert luhn("5555555555554444") and not luhn("5555555555554445")
    assert [h.normalised for h in cards("pay 5555 5555 5555 4444")] == ["5555555555554444"]
