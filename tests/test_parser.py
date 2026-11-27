import pytest

from app.names import best_match, display_name, name_key
from app.parser import detect_yes_no, parse

from .conftest import TODAY

KNOWN = [{"id": 1, "name": "Sharma", "name_key": "sarma"}, {"id": 2, "name": "Verma", "name_key": "verma"}]


def p(text, known=KNOWN):
    return parse(text, known, TODAY)


def test_full_hinglish_sentence():
    e = p("Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua, 200 advance mila")
    assert (e.intent, e.contractor, e.date, e.hours, e.wage, e.advance) == \
        ("log_work", "Sharma", "2026-11-20", 8.0, 500, 200)


def test_devanagari_sentence():
    e = p("आज शर्मा जी की साइट पे आठ घंटे काम किया पाँच सौ तय हुआ दो सौ एडवांस मिला")
    assert (e.intent, e.contractor, e.hours, e.wage, e.advance) == ("log_work", "Sharma", 8.0, 500, 200)


def test_number_words_and_day_parts():
    e = p("kal verma sahab ke yahan pura din kaam kiya paanch sau tay")
    assert (e.contractor, e.date, e.day_part, e.wage) == ("Verma", "2026-11-19", "full", 500)
    e = p("parson Gupta ji ki Baner wali site pe aadha din, dhai sau")
    assert (e.contractor, e.site, e.date, e.day_part, e.wage) == ("Gupta", "Baner", "2026-11-18", "half", 250)


def test_order_of_words_does_not_matter():
    e = p("tay 500 hua advance 200")
    assert (e.wage, e.advance) == (500, 200)
    e = p("advance 300 mila aur 700 tay hua")
    assert (e.wage, e.advance) == (700, 300)


def test_payment():
    e = p("Sharma ji ne 1500 diye")
    assert (e.intent, e.contractor, e.amount) == ("payment", "Sharma", 1500)
    e = p("Sharma ji ne kal do hazaar diye")
    assert (e.amount, e.date) == (2000, "2026-11-19")


def test_queries():
    assert p("Sharma ji ka kitna baaki hai?").intent == "query_balance"
    assert p("Is hafte kitne din kaam kiya?").intent == "query_week"
    e = p("pichhle hafte kitne din kaam kiya")
    assert (e.intent, e.week_offset) == ("query_week", -1)
    assert p("Kaun kaun paisa dena baaki hai?").intent == "query_all"
    assert p("Hisaab bhejo").intent == "hisaab"


@pytest.mark.parametrize("text,missing", [
    ("Sharma ji ki site pe kaam kiya", {"hours", "wage"}),
    ("aaj 8 ghante kaam kiya 500 tay", {"contractor"}),
    ("Sharma ji ki site pe 8 ghante kaam kiya", {"wage"}),
])
def test_missing_fields_stay_empty(text, missing):
    e = p(text)
    have = {"contractor": e.contractor, "hours": e.hours or e.day_part, "wage": e.wage}
    assert {k for k, v in have.items() if v is None} == missing


def test_two_unlabelled_numbers_are_not_guessed():
    e = p("Sharma ji ki site pe pura din kaam kiya 500 300")
    assert e.wage is None and e.advance is None


def test_no_advance_said_explicitly():
    e = p("advance nahi mila, pura din, 600 tay, sharma ji")
    assert (e.advance, e.wage) == (0, 600)


def test_dates():
    assert p("3 din pehle Verma ji ke yahan 8 ghante 700").date == "2026-11-17"
    assert p("18 tarikh ko sharma ji ki site pe pura din 500").date == "2026-11-18"
    assert p("somvar ko sharma ji ki site pe kaam kiya").date == "2026-11-16"
    # 25th has not come yet this month -> last month
    assert p("25 tarikh ko kaam kiya").date == "2026-10-25"
    assert p("Sharma ji ki site pe kaam").date is None  # dialog defaults to today


def test_multi_day_is_flagged():
    assert p("Sharma ji ki site pe 3 din kaam kiya 500 roz").days_count == 3


def test_honorifics_and_fuzzy_names():
    for raw in ["Sharmaji", "Sharma sahab", "sharma seth", "शर्मा जी", "Sharma bhai"]:
        assert display_name(raw) == "Sharma"
        assert name_key(raw) == "sarma"
    m, _ = best_match("Varma ji", KNOWN)
    assert m["name"] == "Verma"
    m, _ = best_match("Khan", KNOWN)
    assert m is None


def test_known_contractor_without_honorific():
    e = p("verma ke yahan pura din kaam kiya 600")
    assert e.contractor == "Verma"


@pytest.mark.parametrize("text,ans", [
    ("haan", "yes"), ("ji haan", "yes"), ("haan sahi hai", "yes"), ("theek hai", "yes"), ("हाँ", "yes"),
    ("nahi", "no"), ("nahin galat hai", "no"), ("sahi nahi hai", "no"), ("नहीं", "no"), ("Sharma ji", None),
])
def test_yes_no(text, ans):
    assert detect_yes_no(text) == ans


def test_cancel():
    assert p("rehne do").intent == "cancel"
