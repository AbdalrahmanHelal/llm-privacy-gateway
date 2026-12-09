import pytest

from gateway.names import NameIndex, normalise_word

from conftest import NAMES

index = NameIndex(NAMES)


def found(text):
    return [text[h.start:h.end] for h in index.find(text)]


@pytest.mark.parametrize("text,expected", [
    ("call Omar Farouk Nasser today", ["Omar Farouk Nasser"]),
    ("call omar farouk now", ["omar farouk"]),                        # first two names
    ("Omar Nasser signed", ["Omar Nasser"]),                          # first and last
    ("أرسل إلى أحمد سامي الشريف", ["أحمد سامي الشريف"]),
    ("أرسل لأحمد سامي", ["أحمد سامي"]),                               # prefix stays outside
    ("مع إِحْمَدْ سامي الشريف", ["إِحْمَدْ سامي الشريف"]),               # diacritics and hamza forms
    ("ومنى عبد الحليم حاضرة", ["منى عبد الحليم"]),
    ("ref: Omar Farouk2025 (PDF text)", ["Omar Farouk"]),             # a name glued to digits is found
    ("Omar 123 Farouk", []),                                          # but digits inside break it
])
def test_names_in_mixed_text(text, expected):
    assert found(text) == expected


def test_a_single_given_name_is_never_coded():
    assert found("Omar said hello and Laila replied; أحمد وصل") == []


def test_names_do_not_cross_commas_or_newlines():
    assert found("Omar, Farouk") == [] and found("Omar\nFarouk") == []


def test_longest_form_wins():
    assert found("Laila Hassan Mostafa") == ["Laila Hassan Mostafa"]


def test_normalisation():
    assert normalise_word("الشَّريـف") == "شريف" and normalise_word("مكتبة") == "مكتبه"


def test_single_word_entries_are_not_indexed():
    single = NameIndex(["Omar", "منى"])
    assert single.count == 0 and single.find("Omar and منى") == []
