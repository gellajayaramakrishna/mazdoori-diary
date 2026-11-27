import pytest

from app.money import fmt_rupees, indian_group, rupees_to_paise
from app.numbers import find_numbers, parse_number, parse_phone


@pytest.mark.parametrize("text,value", [
    ("500", 500), ("1,500", 1500), ("₹500", 500), ("500rs", 500), ("5k", 5000), ("2.5k", 2500),
    ("paanch sau", 500), ("panch sau", 500), ("dhai sau", 250), ("dedh hazaar", 1500), ("sawa sau", 125),
    ("saadhe teen sau", 350), ("paune do sau", 175), ("paune sau", 75), ("do hazaar paanch sau", 2500),
    ("pandrah sau", 1500), ("ek hazaar do sau pachas", 1250), ("paanch sau pachas", 550), ("sau rupaye", 100),
    ("pachpan", 55), ("chhattis", 36), ("nabbe", 90), ("dedh lakh", 150000),
    ("five hundred", 500), ("twenty five", 25), ("one thousand two hundred fifty", 1250),
    ("पाँच सौ", 500), ("ढाई सौ रुपये", 250), ("डेढ़ हज़ार", 1500), ("साढ़े तीन सौ", 350), ("८००", 800),
    ("aidu vandalu", 500),  # Telugu
])
def test_number_words(text, value):
    assert parse_number(text) == value


def test_separate_numbers_stay_separate():
    spans = find_numbers("8 ghante 500 tay 200 advance")
    assert [s.value for s in spans] == [8, 500, 200]


def test_ambiguous_words_not_numbers():
    # "do" = give, "saath" = with
    assert find_numbers("paise do") == []
    assert find_numbers("Sharma ji ke saath kaam kiya") == []
    assert parse_number("saath rupaye") == 60
    assert parse_number("do sau") == 200


def test_currency_flag():
    spans = find_numbers("500 rupaye tay")
    assert spans[0].has_currency


@pytest.mark.parametrize("text,phone", [
    ("9876543210", "9876543210"), ("+91 98765 43210", "9876543210"), ("098765 43210", "9876543210"),
    ("nau aath saat chhe paanch chaar teen do ek zero", "9876543210"),
    ("98 double 7 6 5 4 3 2 1", "9877654321"),
])
def test_phone(text, phone):
    assert parse_phone(text) == phone


@pytest.mark.parametrize("text", ["12345", "1234567890", "five five"])
def test_bad_phone(text):
    assert parse_phone(text) is None


def test_money_format():
    assert indian_group(1234567) == "12,34,567"
    assert fmt_rupees(230000) == "2,300"
    assert fmt_rupees(-30000) == "-300"
    assert fmt_rupees(12345) == "123.45"
    assert rupees_to_paise(500) == 50000
    assert rupees_to_paise("2.5") == 250
