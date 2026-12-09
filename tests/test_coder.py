import pytest

from gateway.codes import CODE_RE, Vault, hold_back
from gateway.coder import Coder, Session
from gateway.names import NameIndex

from conftest import KEY, NAMES

TEXT = "Omar Farouk (omar.farouk@example.com, 01012345678) IBAN EG380019000500000000263180002"


def test_same_value_same_code_across_sessions(coder):
    a, b = coder.code(TEXT, Session()), coder.code(TEXT, Session())
    assert a == b and len(CODE_RE.findall(a)) == 4


def test_different_key_different_codes():
    other = Coder(b"another-key-" + b"y" * 32, NameIndex(NAMES), Vault())
    assert other.code(TEXT, Session()) != Coder(KEY, NameIndex(NAMES), Vault()).code(TEXT, Session())


def test_short_key_refused():
    with pytest.raises(ValueError):
        Coder(b"short", NameIndex([]), Vault())


def test_round_trip_keeps_the_users_spelling(coder, session):
    text = "OMAR FAROUK and +20 101 234 5678"
    assert coder.restore(coder.code(text, session), session) == text


def test_vault_restores_codes_from_another_conversation(coder):
    coded = coder.code(TEXT, Session())
    assert coder.restore(coded, Session()) == TEXT


def test_invented_codes_are_left_alone_and_counted(coder, session):
    assert coder.restore("ask PERSON_0123456789 now", session) == "ask PERSON_0123456789 now"
    assert session.unknown == 1


def test_codes_are_never_coded_again(coder, session):
    once = coder.code(TEXT, session)
    assert coder.code(once, session) == once


def test_glued_ascii_is_coded_with_the_value(coder, session):
    coded = coder.code("ref 01012345678ABC done", session)
    assert "ABC" not in coded and coder.restore(coded, session) == "ref 01012345678ABC done"


def test_measure_session_keeps_nothing(coder):
    scratch = Session(record=False)
    coder.code(TEXT, scratch)
    assert scratch.coded["PERSON"] == 1 and not scratch.spellings and len(coder.vault) == 0


def test_vault_file_persists(tmp_path):
    path = tmp_path / "vault.jsonl"
    first = Coder(KEY, NameIndex(NAMES), Vault(path))
    coded = first.code(TEXT, Session())
    second = Coder(KEY, NameIndex(NAMES), Vault(path))
    assert second.restore(coded, Session()) == TEXT


@pytest.mark.parametrize("text,ready,held", [
    ("hello PERS", "hello ", "PERS"),
    ("to PERSON_0a1b", "to ", "PERSON_0a1b"),
    ("to PERSON_0a1b2c3d4e", "to ", "PERSON_0a1b2c3d4e"),
    ("SUPPERS", "SUPPERS", ""),                 # letters before it: not a code start
    ("plain text.", "plain text.", ""),
])
def test_hold_back(text, ready, held):
    assert hold_back(text) == (ready, held)


def test_a_code_followed_by_a_letter_is_not_a_code(coder, session):
    coded = coder.code("Omar Farouk", session)
    assert coder.restore(coded + "x", session) == coded + "x"
    assert coder.restore("X" + coded, session) == "X" + coded


def test_vault_keeps_the_first_spelling(tmp_path):
    vault = Vault(tmp_path / "v.jsonl")
    vault.put("PERSON_0123456789", "Omar Farouk")
    vault.put("PERSON_0123456789", "OMAR FAROUK")
    assert vault.get("PERSON_0123456789") == "Omar Farouk"
    assert len((tmp_path / "v.jsonl").read_text().splitlines()) == 1


def test_digits_inside_an_existing_code_are_never_recoded(coder, session):
    # The hex of this code plus the digits after it read as a Luhn-valid card number.
    text = "see PERSON_4111111111 111111 please"
    assert coder.code(text, session) == text
