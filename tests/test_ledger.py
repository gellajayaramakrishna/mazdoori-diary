import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app import ledger

from .conftest import TODAY, cid, payment, work


def summary(conn, c):
    return ledger.contractor_detail(conn, c)["summary"]


def test_balance_is_wages_minus_advances_minus_payments(conn, worker):
    work(conn, worker, wage=500, advance=200, d="2026-11-17")
    work(conn, worker, wage=500, advance=0, d="2026-11-18")
    _, c = work(conn, worker, wage=600, advance=100, d="2026-11-19")
    payment(conn, worker, amount=400)
    s = summary(conn, c)
    assert s["wages_paise"] == 160000
    assert s["advances_paise"] == 30000
    assert s["payments_paise"] == 40000
    assert s["balance_paise"] == 90000
    assert s["days"] == 3


def test_half_day_counts_half(conn, worker):
    _, c = work(conn, worker, wage=250, hours=None, day_part="half")
    assert summary(conn, c)["days"] == 0.5


def test_overpaid_balance_goes_negative(conn, worker):
    _, c = work(conn, worker, wage=500)
    payment(conn, worker, amount=800)
    assert summary(conn, c)["balance_paise"] == -30000


def test_paise_precision(conn, worker):
    _, c = work(conn, worker, wage=333.33)
    work(conn, worker, wage=333.33, d="2026-11-19")
    work(conn, worker, wage=333.34, d="2026-11-18")
    assert summary(conn, c)["wages_paise"] == 100000


def test_entries_are_append_only_in_the_database(conn, worker):
    e, _ = work(conn, worker)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("UPDATE entries SET wage_paise = 1 WHERE id = ?", (e["id"],))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("DELETE FROM entries WHERE id = ?", (e["id"],))


def test_correction_keeps_old_entry_and_replaces_it_in_balance(conn, worker):
    e, c = work(conn, worker, wage=500)
    new = ledger.correct_entry(conn, worker["id"], e["id"], {"date": "2026-11-20", "hours": 8, "wage": 600}, cid(), TODAY)
    det = ledger.contractor_detail(conn, c)
    statuses = {v["id"]: v["status"] for v in det["entries"]}
    assert statuses[e["id"]] == "superseded"
    assert new["corrects_id"] == e["id"]
    assert det["summary"]["wages_paise"] == 60000
    # the old one can't be corrected again: you always fix the latest version
    with pytest.raises(ledger.LedgerError) as err:
        ledger.correct_entry(conn, worker["id"], e["id"], {"hours": 8, "wage": 700}, cid(), TODAY)
    assert err.value.code == "superseded"


def test_cancel_removes_from_balance_but_stays_visible(conn, worker):
    e, c = work(conn, worker, wage=500)
    ledger.cancel_entry(conn, worker["id"], e["id"], cid())
    det = ledger.contractor_detail(conn, c)
    assert det["summary"]["balance_paise"] == 0
    assert [v["status"] for v in det["entries"]] == ["superseded", "cancelled"]


def test_same_client_id_is_idempotent(conn, worker):
    c = ledger.get_or_create_contractor(conn, worker["id"], "Sharma")
    f = ledger.validate_fields("work", {"hours": 8, "wage": 500}, TODAY)
    a, created_a = ledger.add_entry(conn, worker["id"], c["id"], "work", f, client_id="offline-queue-1")
    b, created_b = ledger.add_entry(conn, worker["id"], c["id"], "work", f, client_id="offline-queue-1")
    assert created_a and not created_b and a["id"] == b["id"]


def test_hash_chain_detects_tampering(conn, worker):
    work(conn, worker, wage=500, d="2026-11-18")
    e2, _ = work(conn, worker, wage=500, d="2026-11-19")
    work(conn, worker, wage=500, d="2026-11-20")
    assert ledger.verify_chain(conn, worker["id"]) == (True, None)
    # someone bypasses the app and edits the file directly
    conn.execute("DROP TRIGGER entries_no_update")
    conn.execute("UPDATE entries SET wage_paise = 100 WHERE id = ?", (e2["id"],))
    assert ledger.verify_chain(conn, worker["id"]) == (False, e2["id"])


def test_statuses_and_48h_rule(conn, worker):
    e, c = work(conn, worker)
    assert ledger.view_entry(conn, e)["status"] == "not_sent"
    ledger.set_phone(conn, worker["id"], c["id"], "9876543210")
    ledger.add_share(conn, e["id"])
    assert ledger.view_entry(conn, e)["status"] == "sent"
    later = datetime.now(timezone.utc) + timedelta(hours=49)
    v = ledger.view_entry(conn, e, now=later)
    assert (v["status"], v["color"]) == ("no_reply", "yellow")
    ledger.add_response(conn, e, "confirm", None, None, via="link")
    v = ledger.view_entry(conn, e)
    assert (v["status"], v["color"]) == ("confirmed", "green")


def test_contractor_can_change_a_mistaken_click(conn, worker):
    e, c = work(conn, worker, wage=500)
    ledger.add_response(conn, e, "dispute", "galti", {"wage": 450}, via="link")
    assert ledger.view_entry(conn, e)["status"] == "disputed"
    ledger.add_response(conn, e, "confirm", None, None, via="link")
    v = ledger.view_entry(conn, e)
    assert v["status"] == "confirmed"
    assert [r["response"] for r in v["responses"]] == ["dispute", "confirm"]  # history is kept


def test_dispute_needs_a_version(conn, worker):
    e, _ = work(conn, worker)
    with pytest.raises(ledger.LedgerError) as err:
        ledger.add_response(conn, e, "dispute", None, {}, via="link")
    assert err.value.code == "dispute_empty"


def test_no_response_on_replaced_entry(conn, worker):
    e, _ = work(conn, worker)
    new = ledger.correct_entry(conn, worker["id"], e["id"], {"hours": 8, "wage": 600}, cid(), TODAY)
    with pytest.raises(ledger.LedgerError) as err:
        ledger.add_response(conn, e, "confirm", None, None, via="link")
    assert err.value.code == "superseded" and err.value.extra["new_token"] == new["token"]


def test_accepting_contractor_version(conn, worker):
    e, c = work(conn, worker, wage=500, advance=0)
    ledger.add_response(conn, e, "dispute", "400 tay tha", {"wage": 400, "advance": 0}, via="link")
    new = ledger.accept_dispute(conn, worker["id"], e["id"], cid(), TODAY)
    v = ledger.view_entry(conn, new)
    assert (v["wage"], v["status"], v["reason"]) == (400, "confirmed", "accepted_dispute")
    assert summary(conn, c)["balance_paise"] == 40000


def test_payroll_confirm_week_never_overrides_disputes(conn, worker):
    e1, c = work(conn, worker, d="2026-11-17")
    e2, _ = work(conn, worker, d="2026-11-18")
    ledger.set_phone(conn, worker["id"], c["id"], "9876543210")
    ledger.add_response(conn, e2, "dispute", "nahi aaya tha", {"wage": 0}, via="link")
    token = ledger.payroll_token(conn, "9876543210")
    assert ledger.confirm_week(conn, token, c["id"], TODAY) == 1
    assert ledger.view_entry(conn, e1)["status"] == "confirmed"
    assert ledger.view_entry(conn, e2)["status"] == "disputed"


def test_payroll_groups_workers_by_contractor_phone(conn, worker):
    _, c1 = work(conn, worker, wage=500)
    w2, _ = ledger.create_worker(conn, "Suresh")
    c2 = ledger.get_or_create_contractor(conn, w2["id"], "Sharma ji")
    f = ledger.validate_fields("work", {"day_part": "full", "wage": 600}, TODAY)
    ledger.add_entry(conn, w2["id"], c2["id"], "work", f, client_id=cid())
    ledger.set_phone(conn, worker["id"], c1["id"], "9876543210")
    ledger.set_phone(conn, w2["id"], c2["id"], "9876543210")
    data = ledger.payroll_data(conn, ledger.payroll_token(conn, "9876543210"), TODAY)
    assert {w["worker"]["name"] for w in data["workers"]} == {"Ramesh", "Suresh"}
    assert data["week_wages_paise"] == 110000


def test_phone_changes_are_logged(conn, worker):
    _, c = work(conn, worker)
    ledger.set_phone(conn, worker["id"], c["id"], "9876543210")
    ledger.set_phone(conn, worker["id"], c["id"], "9123456780")
    hist = ledger.phone_history(conn, c["id"])
    assert [(h["old_phone"], h["new_phone"]) for h in hist] == [(None, "9876543210"), ("9876543210", "9123456780")]


def test_validation_rejects_bad_input(conn, worker):
    for d, code in [({"hours": 8, "wage": 500, "date": "2026-11-25"}, "future_date"),
                    ({"hours": 8, "wage": 500, "date": "2025-01-01"}, "too_old"),
                    ({"hours": 30, "wage": 500}, "bad_hours"),
                    ({"wage": 500}, "hours_required"),
                    ({"hours": 8, "wage": 0}, "wage_required"),
                    ({"hours": 8, "wage": -5}, "bad_amount")]:
        with pytest.raises(ledger.LedgerError) as err:
            ledger.validate_fields("work", d, TODAY)
        assert err.value.code == code


def test_usual_wage(conn, worker):
    assert ledger.usual_wage(conn, worker["id"]) is None
    for i, w in enumerate([500, 520, 480, 500]):
        work(conn, worker, wage=w, d=f"2026-11-1{i}")
    assert ledger.usual_wage(conn, worker["id"]) == 500


def test_voice_answers(conn, worker):
    e1, c = work(conn, worker, wage=500, advance=200, d="2026-11-17")
    work(conn, worker, wage=500, d="2026-11-18")
    ledger.add_response(conn, e1, "confirm", None, None, via="link")
    work(conn, worker, name="Verma", wage=700, d="2026-11-19")
    a = ledger.answer_query(conn, worker, {"type": "query_balance", "contractor": "Sharmaji"}, TODAY)
    assert a["say"] == "Sharma ji ka 800 baaki hai. 1 din confirmed, 1 din ka jawab nahi aaya."
    a = ledger.answer_query(conn, worker, {"type": "query_week"}, TODAY)
    assert a["say"] == "Is hafte 3 din kaam kiya: Sharma ji 2, Verma ji 1."
    a = ledger.answer_query(conn, worker, {"type": "query_all"}, TODAY)
    assert a["say"] == "Sharma ji 800, Verma ji 700. Kul 1,500 baaki."
    a = ledger.answer_query(conn, worker, {"type": "query_balance", "contractor": "Khan"}, TODAY)
    assert a["say"].startswith("Khan naam ka koi hisaab")


def test_proof_sheet_hides_confirmation_tokens(conn, worker):
    e, c = work(conn, worker)
    data = ledger.proof_data(conn, c["proof_token"])
    assert data["chain_ok"] and "token" not in data["entries"][0]


def test_whatsapp_message(conn, worker):
    e, c = work(conn, worker, wage=500, advance=200)
    c = ledger.set_phone(conn, worker["id"], c["id"], "9876543210")
    text = ledger.whatsapp_text(conn, worker, c, ledger.view_entry(conn, e, c), "https://x.in", True)
    assert "Sharma जी" in text and "₹500 तय" in text and f"/c/{e['token']}" in text and "/payroll/" in text
    assert ledger.wa_link("9876543210", text).startswith("https://wa.me/919876543210?text=")
