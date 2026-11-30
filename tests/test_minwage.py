from datetime import timedelta

from app import ledger, minwage
from app import messages as msg
from app.config import settings
from app.dialog import new_state, step
from app.parser import parse

from .conftest import TODAY, cid, work

FLOOR = 51350  # Rs 513.50, Gujarat unskilled from 1 Oct 2026 (lowest zone)
KNOWN = [{"id": 1, "name": "Sharma", "name_key": "sarma"}]


def ctx(lang="hi", floor=FLOOR):
    return {"today": TODAY, "contractors": KNOWN, "usual_wage": None, "max_wage": 3000, "max_hours": 16,
            "max_backdate_days": 60, "min_wage_paise": floor, "lang": lang,
            "extract": lambda t: parse(t, KNOWN, TODAY)}


def talk(lines, c):
    st, out = new_state(), []
    for line in lines:
        r = step(line, st, c)
        st = r["state"]
        out.append(r)
    return out


def test_due_is_pro_rata_and_capped_at_one_day():
    assert minwage.due_paise(None, "full", FLOOR) == 51350
    assert minwage.due_paise(None, "half", FLOOR) == 25675
    assert minwage.due_paise(4, None, FLOOR) == 25675
    assert minwage.due_paise(8, None, FLOOR) == 51350
    assert minwage.due_paise(12, None, FLOOR) == 51350  # overtime is not guessed, so no false alarm
    assert minwage.due_paise(None, "full", 0) == 0


def test_shortfall_only_for_real_wages():
    assert minwage.shortfall_paise("work", None, "full", 45000, FLOOR) == 6350
    assert minwage.shortfall_paise("work", None, "full", 60000, FLOOR) == 0
    assert minwage.shortfall_paise("work", None, "full", 51350, FLOOR) == 0  # exactly the minimum is legal
    assert minwage.shortfall_paise("work", None, "half", 30000, FLOOR) == 0
    assert minwage.shortfall_paise("work", None, "full", 0, FLOOR) == 0  # "did not work" is not a wage
    assert minwage.shortfall_paise("payment", None, None, 10000, FLOOR) == 0
    assert minwage.shortfall_paise("work", None, "full", 30000, 0) == 0  # check turned off


def test_money_shows_paise_only_when_needed():
    assert msg.money(51350) == "513.50"
    assert msg.money(60000) == "600"
    assert msg.money(-6350) == "-63.50"


def test_low_wage_is_warned_once_for_a_new_contractor_and_can_still_be_saved():
    a, b = talk(["Aaj Khan bhai ki site pe pura din, 300 tay", "haan"], ctx())
    assert a["action"] == "confirm"
    assert a["say"].startswith("Dhyan dijiye: is kaam ki sarkari nyuntam mazdoori 513.50 rupaye hai. Yeh 213.50 rupaye kam hai.")
    assert "Khan ji" in a["say"] and a["say"].endswith("Sahi hai?")
    assert "न्यूनतम मज़दूरी" in a["speak"]
    assert b["action"] in ("save", "ask_phone") or b["draft"]["wage"] == 300


def test_known_contractor_is_not_warned_every_time():
    a = talk(["Aaj Sharma ji ki site pe pura din, 300 tay"], ctx())[0]
    assert a["action"] == "confirm" and "nyuntam" not in a["say"]


def test_fair_wage_has_no_warning():
    a = talk(["Aaj Khan bhai ki site pe pura din, 600 tay"], ctx())[0]
    assert a["action"] == "confirm" and "nyuntam" not in a["say"]
    half = talk(["Aaj Khan bhai ki site pe aadha din, 300 tay"], ctx())[0]
    assert "nyuntam" not in half["say"]


def test_warning_in_every_language():
    a = talk(["Today I worked full day at Khan's site, 300 agreed"], ctx("en"))[0]
    assert a["say"].startswith("Please note: the legal minimum wage for this work is 513.50 rupees. This is 213.50 rupees less.")
    for lang in msg.LANGS:
        s = msg.say("below_min", lang, min="513.50", short="213.50")
        assert "513.50" in s["say"] and "213.50" in s["speak"]


def test_ledger_flags_and_totals_shortfall(conn):
    w, _ = ledger.create_worker(conn, "Ramesh")
    floor = settings.min_daily_wage_paise
    assert floor > 0
    low, c = work(conn, w, name="Gupta", wage=450, hours=None, day_part="full", d=TODAY.isoformat())
    work(conn, w, name="Gupta", wage=600, hours=None, day_part="full", d=(TODAY - timedelta(days=1)).isoformat())
    det = ledger.contractor_detail(conn, c)
    by_id = {v["id"]: v for v in det["entries"]}
    assert by_id[low["id"]]["below_min"] is True
    assert by_id[low["id"]]["min_short"] == (floor - 45000) / 100
    assert by_id[low["id"]]["min_due"] == floor / 100
    assert det["summary"]["below_min"] == 1
    assert det["summary"]["min_short_paise"] == floor - 45000

    # correcting the low line to a fair wage clears it from the totals (the old line is kept, inactive)
    ledger.correct_entry(conn, w["id"], low["id"], {"date": TODAY.isoformat(), "day_part": "full", "wage": 550},
                         cid(), TODAY)
    s = ledger.contractor_detail(conn, c)["summary"]
    assert s["below_min"] == 0 and s["min_short_paise"] == 0


def test_proof_and_config_carry_the_rate(client):
    cfg = client.get("/api/config").json()
    assert cfg["min_wage"] == settings.min_daily_wage_paise / 100
