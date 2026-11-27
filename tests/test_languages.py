"""Six languages: the worker speaks and hears his own language; the contractor reads his."""
import sqlite3
import uuid

import pytest

from app import db, ledger
from app import messages as msg
from app.dialog import new_state, step
from app.numbers import parse_number, parse_phone
from app.parser import detect_yes_no, parse

from .conftest import TODAY, work

KNOWN = [{"id": 1, "name": "Sharma", "name_key": "sarma"}, {"id": 2, "name": "Verma", "name_key": "verma"}]


@pytest.mark.parametrize("lang,text", [
    ("en", "Today I worked 8 hours at Sharma's site, 500 agreed, 200 advance"),
    ("te", "ఈ రోజు శర్మ గారి సైట్‌లో 8 గంటలు పని చేశాను, 500 కూలి, 200 అడ్వాన్స్"),
    ("mr", "आज शर्मा जींच्या साईटवर 8 तास काम केलं, 500 ठरले, 200 ॲडव्हान्स मिळाला"),
    ("gu", "આજે શર્મા જીની સાઇટ પર 8 કલાક કામ કર્યું, 500 નક્કી, 200 એડવાન્સ મળ્યો"),
    ("bn", "আজ শর্মা বাবুর সাইটে 8 ঘণ্টা কাজ করেছি, 500 টাকা ঠিক, 200 অ্যাডভান্স"),
    ("hi", "आज शर्मा जी की साइट पे आठ घंटे काम किया पाँच सौ तय हुआ दो सौ एडवांस मिला"),
])
def test_full_sentence_in_every_language(lang, text):
    e = parse(text, KNOWN, TODAY)
    assert (e.intent, e.contractor, e.hours, e.wage, e.advance) == ("log_work", "Sharma", 8.0, 500, 200), lang


@pytest.mark.parametrize("text,day_part,wage", [
    ("నిన్న వర్మ గారి సైట్‌లో పూర్తి రోజు పని చేశాను ఐదు వందల కూలి", "full", 500),
    ("काल वर्मा जींच्या साईटवर पूर्ण दिवस काम केलं पाचशे ठरले", "full", 500),
    ("ગઈકાલે વર્મા જીની સાઇટ પર આખો દિવસ કામ કર્યું 600 નક્કી", "full", 600),
    ("গতকাল বর্মা বাবুর সাইটে সারা দিন কাজ করেছি পাঁচশো টাকা", "full", 500),
    ("Yesterday I worked a full day at Verma's site, 600 agreed", "full", 600),
])
def test_number_words_and_full_day_in_each_language(text, day_part, wage):
    e = parse(text, KNOWN, TODAY)
    assert (e.contractor, e.date, e.day_part, e.wage) == ("Verma", "2026-11-19", day_part, wage)


@pytest.mark.parametrize("text", ["శర్మ గారు 1500 ఇచ్చారు", "शर्मा जींनी 1500 दिले", "શર્મા જીએ 1500 આપ્યા",
                                  "শর্মা বাবু 1500 টাকা দিয়েছেন", "Sharma paid me 1500"])
def test_payment_in_each_language(text):
    e = parse(text, KNOWN, TODAY)
    assert (e.intent, e.contractor, e.amount) == ("payment", "Sharma", 1500)


@pytest.mark.parametrize("word,ans", [("అవును", "yes"), ("కాదు", "no"), ("हो", "yes"), ("नाही", "no"),
                                      ("હા", "yes"), ("ના", "no"), ("হ্যাঁ", "yes"), ("না", "no"), ("yes", "yes"),
                                      ("no", "no"), ("సరే", "yes")])
def test_yes_no_in_each_language(word, ans):
    assert detect_yes_no(word) == ans


def test_regional_numbers_and_phone_digits():
    assert parse_number("రెండు వేలు") == 2000
    assert parse_number("পাঁচশো") == 500
    assert parse_number("पाचशे") == 500
    assert parse_phone("tommidi enimidi edu aaru aidu nalugu moodu rendu okati sunna") == "9876543210"


def ctx(lang, usual=None):
    return {"today": TODAY, "contractors": KNOWN, "usual_wage": usual, "max_wage": 3000, "max_hours": 16,
            "lang": lang, "extract": lambda t: parse(t, KNOWN, TODAY)}


def test_dialog_replies_in_telugu():
    r = step("ఈ రోజు శర్మ గారి సైట్‌లో 8 గంటలు పని చేశాను, 500 కూలి, 200 అడ్వాన్స్", new_state(), ctx("te"))
    assert r["action"] == "confirm"
    assert r["say"] == "Sharma గారు, ఈ రోజు 8 గంటలు, 500 రూపాయలు కూలి, 200 అడ్వాన్స్. సరైనదేనా?"
    assert r["speak"] == r["say"]
    r2 = step("అవును", r["state"], ctx("te"))
    assert r2["action"] == "save" and r2["say"] == "రాసుకున్నాం."


def test_dialog_replies_in_english_and_asks_missing_piece():
    r = step("Today I worked a full day at Sharma's site", new_state(), ctx("en"))
    assert r["say"] == "How much was agreed for the work?"
    r = step("600", r["state"], ctx("en"))
    assert r["say"] == "Sharma, today: full day, 600 rupees agreed, no advance. Is that right?"
    r = step("no", r["state"], ctx("en"))
    assert r["say"].startswith("What's wrong")


@pytest.mark.parametrize("lang", msg.LANGS)
def test_every_message_exists_in_every_language(lang):
    for key in msg.M:
        assert lang in msg.M[key], f"{key} missing {lang}"
    # templates format without errors
    assert msg.say("suspicious_money", lang, amount="5,000")["say"]
    assert "5,000" in msg.say("suspicious_money", lang, amount="5,000")["speak"]


def test_hindi_keeps_roman_screen_and_devanagari_voice():
    s = msg.say("ask_wage", "hi")
    assert s == {"say": "Kitne rupaye tay hue the?", "speak": "कितने रुपये तय हुए थे?"}
    assert msg.say("ask_wage", "xx") == s  # unknown language falls back to Hindi


def test_voice_answers_in_english_and_bengali(conn, worker):
    work(conn, worker, wage=500, advance=200)
    a = ledger.answer_query(conn, worker, {"type": "query_balance", "contractor": "Sharma"}, TODAY, lang="en")
    assert a["say"] == "Sharma owes you 300. 1 day(s) awaiting reply."
    a = ledger.answer_query(conn, worker, {"type": "query_all"}, TODAY, lang="bn")
    assert a["say"] == "Sharma বাবু 300। মোট 300 বাকি।"


def test_whatsapp_goes_in_the_contractors_language(conn, worker):
    e, c = work(conn, worker, wage=500, advance=0)
    ledger.set_phone(conn, worker["id"], c["id"], "9876543210")
    c = ledger.set_contractor_lang(conn, worker["id"], c["id"], "te")
    text = ledger.whatsapp_text(conn, worker, c, ledger.view_entry(conn, e, c), "https://x.in", True)
    assert text.startswith("నమస్తే Sharma గారు") and "₹500 కూలి" in text and "అడ్వాన్స్ లేదు" in text
    c = ledger.set_contractor_lang(conn, worker["id"], c["id"], "gu")
    text = ledger.whatsapp_text(conn, worker, c, ledger.view_entry(conn, e, c), "https://x.in", False)
    assert "₹500 નક્કી" in text and "/payroll/" not in text


def test_old_database_is_upgraded_in_place(tmp_path):
    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.executescript("""
        CREATE TABLE workers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
                              created_at TEXT NOT NULL, last_ip_hash TEXT, last_ua_hash TEXT);
        CREATE TABLE contractors (id INTEGER PRIMARY KEY, worker_id INTEGER NOT NULL, name TEXT NOT NULL,
                                  name_key TEXT NOT NULL, phone TEXT, proof_token TEXT NOT NULL UNIQUE,
                                  created_at TEXT NOT NULL, UNIQUE (worker_id, name_key));
        INSERT INTO workers (name, token_hash, created_at) VALUES ('Old', 'h', '2026-11-01T00:00:00Z');
    """)
    raw.commit()
    raw.close()
    c = db.connect(path)
    db.init(c)
    cols = {r[1] for r in c.execute("PRAGMA table_info(workers)")}
    assert "lang" in cols and c.execute("SELECT name FROM workers").fetchone()["name"] == "Old"
    db.init(c)  # running twice is harmless


def test_api_language_end_to_end(client):
    r = client.post("/api/workers", json={"name": "Ravi", "lang": "te"})
    assert r.json()["worker"]["lang"] == "te"
    H = {"X-Worker-Token": r.json()["token"], "X-Lang": "te"}
    t = client.post("/api/turn", headers=H, json={"text": "ఈ రోజు శర్మ గారి సైట్‌లో పూర్తి రోజు పని చేశాను, 500 కూలి"}).json()
    assert t["action"] == "confirm" and "సరైనదేనా" in t["say"]
    t = client.post("/api/turn", headers=H, json={"text": "అవును", "state": t["state"]}).json()
    saved = client.post("/api/entries", headers=H, json={"client_id": uuid.uuid4().hex, "intent": t["intent"],
                                                          "draft": t["draft"]}).json()
    assert saved["say"] == "Sharma గారు, ఫోన్ నంబర్ చెప్పండి."
    # worker speaks Telugu, contractor reads Gujarati
    ph = client.post(f"/api/contractors/{saved['contractor']['id']}/phone", headers=H,
                     json={"phone": "9876543210", "lang": "gu"}).json()
    assert ph["contractor"]["lang"] == "gu" and "નમસ્તે" in ph["share"]["text"]
    token = ph["share"]["text"].split("/c/")[1].split()[0]
    assert client.get(f"/api/c/{token}").json()["lang"] == "gu"
    # server errors come back in the worker's language
    bad = client.post("/api/entries", headers=H, json={"client_id": uuid.uuid4().hex, "intent": "log_work",
                                                        "draft": {"contractor": "Sharma", "day_part": "full", "wage": 500,
                                                                  "date": "2099-01-01"}})
    assert bad.status_code == 400 and bad.json()["message"].startswith("ముందు తేదీకి")
    assert client.post("/api/me/lang", headers=H, json={"lang": "en"}).json()["lang"] == "en"
    assert client.get("/api/me", headers=H).json()["worker"]["lang"] == "en"
