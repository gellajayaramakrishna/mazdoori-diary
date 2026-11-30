from app.dialog import fix_field, new_state, step
from app.parser import parse
from app.understand import merge

from .conftest import TODAY

KNOWN = [{"id": 1, "name": "Sharma", "name_key": "sarma"}]


def ctx(usual=None, extract=None):
    return {"today": TODAY, "contractors": KNOWN, "usual_wage": usual, "max_wage": 3000, "max_hours": 16,
            "max_backdate_days": 60, "extract": extract or (lambda t: parse(t, KNOWN, TODAY))}


def talk(lines, c=None):
    c = c or ctx()
    st, out = new_state(), []
    for line in lines:
        r = step(line, st, c)
        st = r["state"]
        out.append(r)
    return out


def test_happy_path_reads_back_then_saves():
    a, b = talk(["Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua, 200 advance mila", "haan"])
    assert a["action"] == "confirm"
    assert a["say"] == "Sharma ji, aaj 8 ghante, 500 rupaye tay, 200 advance. Sahi hai?"
    assert "सही है" in a["speak"]
    assert b["action"] == "save"
    assert b["draft"]["contractor_id"] == 1 and b["draft"]["wage"] == 500 and b["draft"]["advance"] == 200


def test_asks_only_missing_pieces_in_order():
    r = talk(["Sharma ji ki site pe kaam kiya", "pura din", "600"])
    assert r[0]["say"].startswith("Kitne ghante")
    assert r[1]["say"] == "Kitne rupaye tay hue the?"
    assert r[2]["action"] == "confirm" and "600 rupaye tay" in r[2]["say"]


def test_missing_name_is_asked_never_guessed():
    r = talk(["aaj 8 ghante kaam kiya 500 tay", "Verma"])
    assert r[0]["say"] == "Kiski site pe kaam kiya?" and r[0]["expect"] == "name"
    assert r[1]["action"] == "confirm" and r[1]["draft"]["is_new"] and r[1]["say"].startswith("Naya naam.")


def test_nahi_fixes_only_that_field():
    r = talk(["Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua, 200 advance mila", "nahi", "paise", "550",
              "haan"])
    assert r[1]["say"].startswith("Kya galat hai, naam ya paise?")
    assert r[2]["say"] == "Kitne rupaye tay hue the?"
    d = r[4]["draft"]
    assert (d["wage"], d["advance"], d["hours"], d["contractor"]) == (550, 200, 8.0, "Sharma")


def test_direct_correction_in_one_breath():
    r = talk(["Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua", "nahi advance 100 tha", "haan"])
    assert "100 advance" in r[1]["say"]
    assert r[2]["draft"]["advance"] == 100


def test_wage_above_limit_confirmed_twice():
    r = talk(["Sharma ji ki site pe pura din kaam kiya 5000 tay", "haan", "haan"])
    assert r[0]["action"] == "check" and r[0]["say"] == "Aapne 5,000 rupaye bola, sahi hai?"
    assert r[1]["action"] == "confirm"
    assert r[2]["action"] == "save"


def test_suspicious_rejected_asks_again():
    r = talk(["Sharma ji ki site pe pura din kaam kiya 5000 tay", "nahi", "500", "haan"])
    assert r[1]["say"] == "Kitne rupaye tay hue the?"
    assert r[2]["action"] == "confirm"
    assert r[3]["draft"]["wage"] == 500


def test_more_than_twice_usual_wage():
    r = talk(["Sharma ji ki site pe pura din kaam kiya 1200 tay"], ctx(usual=500))
    assert r[0]["action"] == "check"
    r = talk(["Sharma ji ki site pe pura din kaam kiya 900 tay"], ctx(usual=500))
    assert r[0]["action"] == "confirm"


def test_hours_above_16():
    r = talk(["Sharma ji ki site pe 20 ghante kaam kiya 500 tay", "nahi", "10 ghante"])
    assert r[0]["say"] == "Aapne 20 ghante bola, sahi hai?"
    assert r[2]["action"] == "confirm" and r[2]["draft"]["hours"] == 10.0


def test_unclear_intent():
    r = talk(["Sharma ji 500", "paisa mila", "haan"])
    assert r[0]["say"] == "Kaam likhna hai ya paisa mila?"
    assert r[1]["action"] == "confirm" and "500 rupaye diye" in r[1]["say"]
    assert r[2]["action"] == "save" and r[2]["intent"] == "payment"


def test_empty_transcript():
    r = talk([""])
    assert r[0]["action"] == "unclear" and r[0]["say"].startswith("Awaaz saaf nahi aayi")


def test_cancel_midway():
    r = talk(["Sharma ji ki site pe pura din", "rehne do"])
    assert r[1]["action"] == "done" and r[1]["state"]["mode"] == "idle"


def test_multi_day_not_logged_as_one():
    r = talk(["Sharma ji ki site pe 3 din kaam kiya 500 roz"])
    assert r[0]["say"].startswith("Har din ka alag")


def test_query_passes_through():
    r = talk(["Sharma ji ka kitna baaki hai?"])
    assert r[0]["action"] == "query" and r[0]["query"]["contractor"] == "Sharma"


def test_repeated_failures_suggest_typing():
    r = talk(["Sharma ji ki site pe pura din", "hmm", "uff"])
    assert r[2]["say"].startswith("Samajh nahi aaya. Neeche likh")


def test_tapping_field_on_card():
    r = talk(["Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua"])
    f = fix_field(r[0]["state"], "contractor")
    assert f["awaiting"] == "contractor" and f["draft"]["contractor"] is None and f["draft"]["wage"] == 500


def test_tampered_state_is_sanitized():
    st = {"mode": "confirm", "intent": "log_work", "draft": {"wage": "9999999999", "contractor": 5, "hours": -3}}
    r = step("haan", st, ctx())
    # nothing usable survived, so it asks instead of saving garbage
    assert r["action"] == "ask"


def test_unverified_model_amount_is_double_checked():
    def fake_extract(text):
        rules = parse(text, KNOWN, TODAY)
        # the model "heard" 800 although the worker never said it
        return merge(rules, {"intent": "log_work", "contractor": "Sharma", "wage": 800, "day_part": "full"},
                     text, KNOWN, TODAY)

    r = talk(["Sharma ji ki site pe pura din kaam kiya"], ctx(extract=fake_extract))
    assert r[0]["action"] == "check" and "800" in r[0]["say"]


def test_model_invented_name_is_dropped():
    rules = parse("aaj pura din kaam kiya 500 tay", KNOWN, TODAY)
    ex = merge(rules, {"intent": "log_work", "contractor": "Agarwal", "wage": 500}, "aaj pura din kaam kiya 500 tay",
               KNOWN, TODAY)
    assert ex.contractor is None and ex.wage == 500 and "wage" not in ex.unverified


def test_model_failure_falls_back_to_rules():
    rules = parse("Sharma ji ne 1500 diye", KNOWN, TODAY)
    assert merge(rules, None, "Sharma ji ne 1500 diye", KNOWN, TODAY) is rules


def test_same_day_twice_is_questioned():
    c = ctx()
    c["work_dates"] = {1: {"2026-11-20"}}
    r = talk(["Aaj Sharma ji ki site pe pura din kaam kiya 500 tay", "haan", "haan"], c)
    assert r[0]["action"] == "check" and "pehle se likha hai" in r[0]["say"]
    assert r[1]["action"] == "confirm" and r[2]["action"] == "save"
    r = talk(["Aaj Sharma ji ki site pe pura din kaam kiya 500 tay", "nahi"], c)
    assert r[1]["action"] == "done"


def test_named_balance_question_wins_over_a_model_saying_query_all():
    from datetime import date as _d
    from app.parser import parse
    from app.understand import merge
    known = [{"id": 1, "name": "Sharma", "name_key": "sarma"}, {"id": 2, "name": "Verma", "name_key": "barma"}]
    today = _d(2026, 11, 30)
    for text, who in [("Sharma ji ka kitna baaki hai?", "Sharma"), ("शर्मा जी का कितना बाकी है?", "Sharma"),
                      ("How much does Verma owe me?", "Verma")]:
        rules = parse(text, known, today)
        for data in ({"intent": "query_all", "contractor": None}, {"intent": "query_all", "contractor": who},
                     {"intent": "query_balance", "contractor": None}, {"intent": "query_balance", "contractor": who}):
            ex = merge(rules, data, text, known, today)
            assert ex.intent == "query_balance" and ex.contractor == who, (text, data, ex.intent, ex.contractor)
    # with no name said, "everyone" stays everyone
    text = "kis kis ka kitna baaki hai?"
    ex = merge(parse(text, known, today), {"intent": "query_all", "contractor": None}, text, known, today)
    assert ex.intent == "query_all" and ex.contractor is None
