"""The ledger: entries, corrections, contractor responses, statuses and balances.

Balance per contractor = agreed wages - advances - payments, over *active* entries.
An entry stops being active when a later entry corrects or cancels it; it is still
shown (struck through) so nothing ever silently disappears.

Every entry is chained to the previous one of the same worker with SHA-256
(`prev_hash` -> `hash`). If anyone edits the SQLite file by hand, `verify_chain`
shows exactly where the chain breaks.
"""
import json
from datetime import date, datetime, timedelta, timezone
from statistics import median

from . import messages as msg
from . import minwage
from .config import settings
from .db import write_lock
from .money import fmt_rupees, rupees_to_paise
from .names import best_match, display_name, name_key
from .security import new_token, sha256
from .timeutil import iso_utc, now_utc, parse_iso, short_date, week_bounds

GENESIS = "0" * 64
MAX_RESPONSES_PER_ENTRY = 20
MAX_AMOUNT_RUPEES = 10_00_000  # 10 lakh: hard ceiling, anything above is a typo


class LedgerError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.code, self.message, self.status, self.extra = code, message, status, extra


# ---------------------------------------------------------------- workers

def create_worker(conn, name: str, lang: str | None = None) -> tuple[dict, str]:
    name = " ".join((name or "").split())[:60]
    if not name:
        raise LedgerError("name_required", "Naam boliye ya likhiye.")
    token = new_token(24)
    with write_lock:
        cur = conn.execute("INSERT INTO workers (name, token_hash, created_at, lang) VALUES (?, ?, ?, ?)",
                           (display_name(name) or name, sha256(token), iso_utc(), msg.norm_lang(lang)))
        conn.commit()
    return dict(conn.execute("SELECT * FROM workers WHERE id = ?", (cur.lastrowid,)).fetchone()), token


def worker_by_token(conn, token: str | None):
    if not token or len(token) > 100:
        return None
    row = conn.execute("SELECT * FROM workers WHERE token_hash = ?", (sha256(token),)).fetchone()
    return dict(row) if row else None


def touch_worker(conn, worker_id: int, ip_hash: str | None, ua_hash: str | None):
    with write_lock:
        conn.execute("UPDATE workers SET last_ip_hash = ?, last_ua_hash = ? WHERE id = ?", (ip_hash, ua_hash, worker_id))
        conn.commit()


def set_worker_lang(conn, worker_id: int, lang: str) -> str:
    lang = msg.norm_lang(lang)
    with write_lock:
        conn.execute("UPDATE workers SET lang = ? WHERE id = ?", (lang, worker_id))
        conn.commit()
    return lang


# ---------------------------------------------------------------- contractors


def set_contractor_lang(conn, worker_id: int, contractor_id: int, lang: str) -> dict:
    get_contractor(conn, worker_id, contractor_id)
    with write_lock:
        conn.execute("UPDATE contractors SET lang = ? WHERE id = ?", (msg.norm_lang(lang), contractor_id))
        conn.commit()
    return get_contractor(conn, worker_id, contractor_id)

def list_contractors(conn, worker_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM contractors WHERE worker_id = ? ORDER BY id", (worker_id,)).fetchall()
    return [dict(r) for r in rows]


def get_contractor(conn, worker_id: int, contractor_id: int):
    row = conn.execute("SELECT * FROM contractors WHERE id = ? AND worker_id = ?", (contractor_id, worker_id)).fetchone()
    if not row:
        raise LedgerError("not_found", "Ye thekedar nahi mila.", 404)
    return dict(row)


def find_contractor(conn, worker_id: int, name: str):
    known = list_contractors(conn, worker_id)
    m, _ = best_match(name, known, threshold=0.8)
    return m


def get_or_create_contractor(conn, worker_id: int, name: str, contractor_id: int | None = None) -> dict:
    if contractor_id:
        try:
            return get_contractor(conn, worker_id, contractor_id)
        except LedgerError:
            pass
    clean = display_name(name or "")
    key = name_key(clean)
    if not key:
        raise LedgerError("contractor_required", "Kiski site pe kaam kiya?")
    found = find_contractor(conn, worker_id, clean)
    if found:
        return found
    with write_lock:
        existing = conn.execute("SELECT * FROM contractors WHERE worker_id = ? AND name_key = ?", (worker_id, key)).fetchone()
        if existing:
            return dict(existing)
        cur = conn.execute(
            "INSERT INTO contractors (worker_id, name, name_key, phone, proof_token, created_at) VALUES (?, ?, ?, NULL, ?, ?)",
            (worker_id, clean[:60], key, new_token(), iso_utc()))
        conn.commit()
    return dict(conn.execute("SELECT * FROM contractors WHERE id = ?", (cur.lastrowid,)).fetchone())


def payroll_token(conn, phone: str) -> str:
    row = conn.execute("SELECT token FROM payroll_tokens WHERE phone = ?", (phone,)).fetchone()
    if row:
        return row["token"]
    with write_lock:
        conn.execute("INSERT OR IGNORE INTO payroll_tokens (phone, token, created_at) VALUES (?, ?, ?)",
                     (phone, new_token(), iso_utc()))
        conn.commit()
    return conn.execute("SELECT token FROM payroll_tokens WHERE phone = ?", (phone,)).fetchone()["token"]


def set_phone(conn, worker_id: int, contractor_id: int, phone: str) -> dict:
    c = get_contractor(conn, worker_id, contractor_id)
    if not (isinstance(phone, str) and len(phone) == 10 and phone.isdigit() and phone[0] in "6789"):
        raise LedgerError("bad_phone", msg.text("bad_phone"))
    if c["phone"] == phone:
        return c
    with write_lock:
        conn.execute("INSERT INTO phone_changes (contractor_id, old_phone, new_phone, created_at) VALUES (?, ?, ?, ?)",
                     (contractor_id, c["phone"], phone, iso_utc()))
        conn.execute("UPDATE contractors SET phone = ? WHERE id = ?", (phone, contractor_id))
        conn.commit()
    payroll_token(conn, phone)
    return get_contractor(conn, worker_id, contractor_id)


def phone_history(conn, contractor_id: int) -> list[dict]:
    rows = conn.execute("SELECT old_phone, new_phone, created_at FROM phone_changes WHERE contractor_id = ? ORDER BY id",
                        (contractor_id,)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- entries

HASH_FIELDS = ["worker_id", "contractor_id", "kind", "work_date", "hours", "day_part", "wage_paise", "advance_paise",
               "amount_paise", "site", "transcript", "lat", "lon", "accuracy_m", "recorded_at", "created_at",
               "client_id", "token", "corrects_id", "reason", "prev_hash"]


def entry_hash(fields: dict) -> str:
    data = {k: fields.get(k) for k in HASH_FIELDS}
    for k in ("hours", "lat", "lon", "accuracy_m"):  # REAL columns come back as float; hash them the same way
        if data[k] is not None:
            data[k] = float(data[k])
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(payload)


def _clean_money(v, field_name: str) -> int:
    if v is None or v == "":
        return 0
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise LedgerError("bad_amount", f"{field_name} samajh nahi aaya.")
    if f < 0 or f > MAX_AMOUNT_RUPEES:
        raise LedgerError("bad_amount", f"{field_name} galat lag raha hai.")
    return rupees_to_paise(f)


def validate_fields(kind: str, d: dict, today: date) -> dict:
    """Server-side re-check of everything the phone sends. Never trust the client."""
    if kind not in ("work", "payment"):
        raise LedgerError("bad_kind", "Galat entry.")
    iso = d.get("date") or today.isoformat()
    try:
        wd = date.fromisoformat(str(iso))
    except ValueError:
        raise LedgerError("bad_date", msg.text("ask_date"))
    if wd > today:
        raise LedgerError("future_date", msg.text("future_date"))
    if wd < today - timedelta(days=settings.max_backdate_days):
        raise LedgerError("too_old", msg.text("too_old"))
    out = {"work_date": wd.isoformat(), "hours": None, "day_part": None, "wage_paise": 0, "advance_paise": 0,
           "amount_paise": 0}
    site = d.get("site")
    out["site"] = " ".join(str(site).split())[:60] if site else None
    if kind == "work":
        hours = d.get("hours")
        if hours not in (None, ""):
            try:
                hours = float(hours)
            except (TypeError, ValueError):
                raise LedgerError("bad_hours", msg.text("ask_hours"))
            if not 0 < hours <= 24:
                raise LedgerError("bad_hours", msg.text("ask_hours"))
            out["hours"] = round(hours, 2)
        elif d.get("day_part") in ("full", "half"):
            out["day_part"] = d["day_part"]
        else:
            raise LedgerError("hours_required", msg.text("ask_hours"))
        out["wage_paise"] = _clean_money(d.get("wage"), "Mazdoori")
        if out["wage_paise"] <= 0:
            raise LedgerError("wage_required", msg.text("ask_wage"))
        out["advance_paise"] = _clean_money(d.get("advance"), "Advance")
    else:
        out["amount_paise"] = _clean_money(d.get("amount"), "Rakam")
        if out["amount_paise"] <= 0:
            raise LedgerError("amount_required", msg.text("ask_amount"))
    return out


def _clean_location(lat, lon, acc):
    try:
        lat, lon = float(lat), float(lon)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None, None, None
        acc = float(acc) if acc is not None else None
        return round(lat, 6), round(lon, 6), (round(acc, 1) if acc is not None and acc >= 0 else None)
    except (TypeError, ValueError):
        return None, None, None


def _clean_recorded_at(value, now: datetime) -> str:
    """When the worker spoke. Offline entries arrive late, so we keep the phone's time,
    but never accept a time in the future or more than the backdate limit in the past."""
    if isinstance(value, str):
        try:
            t = parse_iso(value)
            if now - timedelta(days=settings.max_backdate_days) <= t <= now + timedelta(minutes=5):
                return iso_utc(min(t, now))
        except ValueError:
            pass
    return iso_utc(now)


def _entry_row(conn, entry_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())


def add_entry(conn, worker_id: int, contractor_id: int, kind: str, fields: dict, *, client_id: str,
              transcript: str | None = None, lat=None, lon=None, accuracy=None, recorded_at=None,
              corrects_id: int | None = None, reason: str | None = None, now: datetime | None = None) -> tuple[dict, bool]:
    """Append one entry. Returns (entry, created). Same client_id twice -> the first entry, created=False."""
    if not isinstance(client_id, str) or not 8 <= len(client_id) <= 64:
        raise LedgerError("bad_client_id", "client_id missing")
    now = now or now_utc()
    with write_lock:
        existing = conn.execute("SELECT * FROM entries WHERE client_id = ?", (client_id,)).fetchone()
        if existing:
            if existing["worker_id"] != worker_id:
                raise LedgerError("conflict", "client_id already used", 409)
            return dict(existing), False
        last = conn.execute("SELECT hash FROM entries WHERE worker_id = ? ORDER BY id DESC LIMIT 1", (worker_id,)).fetchone()
        la, lo, acc = _clean_location(lat, lon, accuracy)
        row = {
            "worker_id": worker_id, "contractor_id": contractor_id, "kind": kind,
            "work_date": fields["work_date"], "hours": fields.get("hours"), "day_part": fields.get("day_part"),
            "wage_paise": fields.get("wage_paise", 0), "advance_paise": fields.get("advance_paise", 0),
            "amount_paise": fields.get("amount_paise", 0), "site": fields.get("site"),
            "transcript": (transcript or "")[:2000] or None, "lat": la, "lon": lo, "accuracy_m": acc,
            "recorded_at": _clean_recorded_at(recorded_at, now), "created_at": iso_utc(now),
            "client_id": client_id, "token": new_token(), "corrects_id": corrects_id, "reason": reason,
            "prev_hash": last["hash"] if last else GENESIS,
        }
        row["hash"] = entry_hash(row)
        cols = ", ".join(row)
        cur = conn.execute(f"INSERT INTO entries ({cols}) VALUES ({', '.join('?' for _ in row)})", list(row.values()))
        conn.commit()
    return _entry_row(conn, cur.lastrowid), True


def entry_for_worker(conn, worker_id: int, entry_id: int) -> dict:
    row = conn.execute("SELECT * FROM entries WHERE id = ? AND worker_id = ?", (entry_id, worker_id)).fetchone()
    if not row:
        raise LedgerError("not_found", "Entry nahi mili.", 404)
    return dict(row)


def entry_by_token(conn, token: str):
    if not token or len(token) > 64:
        return None
    row = conn.execute("SELECT * FROM entries WHERE token = ?", (token,)).fetchone()
    return dict(row) if row else None


def successor(conn, entry_id: int):
    row = conn.execute("SELECT * FROM entries WHERE corrects_id = ? ORDER BY id DESC LIMIT 1", (entry_id,)).fetchone()
    return dict(row) if row else None


def _require_active(conn, entry: dict):
    if entry["kind"] == "void":
        raise LedgerError("is_cancel", "Ye entry pehle hi hata di gayi hai.")
    nxt = successor(conn, entry["id"])
    if nxt:
        raise LedgerError("superseded", "Ye entry pehle hi badli ja chuki hai.", 409, new_token=nxt["token"],
                          new_id=nxt["id"])


def correct_entry(conn, worker_id: int, entry_id: int, draft: dict, client_id: str, today: date,
                  reason: str = "worker_fix", transcript: str | None = None) -> dict:
    old = entry_for_worker(conn, worker_id, entry_id)
    _require_active(conn, old)
    fields = validate_fields(old["kind"], draft, today)
    new, _ = add_entry(conn, worker_id, old["contractor_id"], old["kind"], fields, client_id=client_id,
                       transcript=transcript or old["transcript"], lat=old["lat"], lon=old["lon"],
                       accuracy=old["accuracy_m"], corrects_id=old["id"], reason=reason)
    return new


def cancel_entry(conn, worker_id: int, entry_id: int, client_id: str) -> dict:
    old = entry_for_worker(conn, worker_id, entry_id)
    _require_active(conn, old)
    fields = {"work_date": old["work_date"], "site": old["site"]}
    new, _ = add_entry(conn, worker_id, old["contractor_id"], "void", fields, client_id=client_id,
                       transcript=None, corrects_id=old["id"], reason="cancel")
    return new


def accept_dispute(conn, worker_id: int, entry_id: int, client_id: str, today: date) -> dict:
    """Worker agrees with the contractor's version: a correction with his numbers, already confirmed."""
    old = entry_for_worker(conn, worker_id, entry_id)
    _require_active(conn, old)
    resp = latest_response(conn, entry_id)
    if not resp or resp["response"] != "dispute" or not resp.get("proposed"):
        raise LedgerError("no_dispute", "Thekedar ka koi alag jawab nahi hai.")
    p = resp["proposed"]
    if old["kind"] == "work" and p.get("wage") == 0:
        # contractor says no work was done that day: cancel it, but any advance he gave still counts as money paid
        void = cancel_entry(conn, worker_id, entry_id, client_id)
        adv = p.get("advance") if p.get("advance") is not None else old["advance_paise"] // 100
        if adv and adv > 0:
            fields = {"work_date": old["work_date"], "site": old["site"], "amount_paise": rupees_to_paise(adv)}
            pay, _ = add_entry(conn, worker_id, old["contractor_id"], "payment", fields, client_id=client_id + "-adv",
                               transcript="Advance (thekedar ke jawab se)", reason="accepted_dispute")
            add_response(conn, pay, "confirm", note="Thekedar ne khud bataya", proposed=None, via="accepted")
            return pay
        return void
    draft = {"date": old["work_date"], "site": old["site"], "hours": p.get("hours"), "day_part": p.get("day_part"),
             "wage": p.get("wage"), "advance": p.get("advance"), "amount": p.get("amount")}
    if old["kind"] == "work" and draft["hours"] is None and draft["day_part"] is None:
        draft["hours"], draft["day_part"] = old["hours"], old["day_part"]
    new = correct_entry(conn, worker_id, entry_id, draft, client_id, today, reason="accepted_dispute")
    if not latest_response(conn, new["id"]):
        add_response(conn, new, "confirm", note="Mazdoor ne thekedar ki baat maani", proposed=None, via="accepted")
    return new


# ---------------------------------------------------------------- responses & shares

def responses(conn, entry_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM responses WHERE entry_id = ? ORDER BY id", (entry_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["proposed"] = json.loads(d.pop("proposed_json")) if d.get("proposed_json") else None
        out.append(d)
    return out


def latest_response(conn, entry_id: int):
    rs = responses(conn, entry_id)
    return rs[-1] if rs else None


def clean_proposal(kind: str, p) -> dict | None:
    if not isinstance(p, dict):
        return None
    out = {}
    if kind == "work":
        h = p.get("hours")
        if h not in (None, ""):
            try:
                h = float(h)
                if 0 < h <= 24:
                    out["hours"] = round(h, 2)
            except (TypeError, ValueError):
                pass
        if "hours" not in out and p.get("day_part") in ("full", "half"):
            out["day_part"] = p["day_part"]
        for f in ("wage", "advance"):
            v = p.get(f)
            if v not in (None, ""):
                try:
                    v = int(round(float(v)))
                    if 0 <= v <= MAX_AMOUNT_RUPEES:
                        out[f] = v
                except (TypeError, ValueError):
                    pass
    else:
        v = p.get("amount")
        if v not in (None, ""):
            try:
                v = int(round(float(v)))
                if 0 <= v <= MAX_AMOUNT_RUPEES:
                    out["amount"] = v
            except (TypeError, ValueError):
                pass
    return out or None


def add_response(conn, entry: dict, response: str, note: str | None, proposed, via: str,
                 same_device: bool = False, at: datetime | None = None) -> dict:
    if response not in ("confirm", "dispute"):
        raise LedgerError("bad_response", "Galat jawab.")
    if entry["kind"] == "void":
        raise LedgerError("is_cancel", "Ye entry hata di gayi hai.")
    nxt = successor(conn, entry["id"])
    if nxt:
        raise LedgerError("superseded", "Ye entry badal di gayi hai. Nayi entry dekhiye.", 409, new_token=nxt["token"])
    count = conn.execute("SELECT COUNT(*) AS n FROM responses WHERE entry_id = ?", (entry["id"],)).fetchone()["n"]
    if count >= MAX_RESPONSES_PER_ENTRY:
        raise LedgerError("too_many", "Bahut baar jawab badla gaya. Mazdoor se baat kijiye.", 429)
    note = " ".join(str(note).split())[:500] if note else None
    prop = clean_proposal(entry["kind"], proposed) if response == "dispute" else None
    if response == "dispute" and not prop and not note:
        raise LedgerError("dispute_empty", "Sahi kya hai, wo likhiye.")
    with write_lock:
        conn.execute(
            "INSERT INTO responses (entry_id, response, note, proposed_json, via, same_device, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (entry["id"], response, note, json.dumps(prop) if prop else None, via, 1 if same_device else 0, iso_utc(at)))
        conn.commit()
    return latest_response(conn, entry["id"])


def add_share(conn, entry_id: int, at: datetime | None = None):
    with write_lock:
        conn.execute("INSERT INTO shares (entry_id, created_at) VALUES (?, ?)", (entry_id, iso_utc(at)))
        conn.commit()


def first_share(conn, entry_id: int):
    row = conn.execute("SELECT MIN(created_at) AS t FROM shares WHERE entry_id = ?", (entry_id,)).fetchone()
    return row["t"] if row and row["t"] else None


# ---------------------------------------------------------------- status & views

def status_of(entry: dict, latest: dict | None, has_phone: bool, shared_at: str | None, superseded: bool,
              now: datetime | None = None) -> str:
    """green confirmed | red disputed | yellow no_reply (48h) | grey sent | grey not_sent | cancelled | superseded"""
    if entry["kind"] == "void":
        return "cancelled"
    if superseded:
        return "superseded"
    if latest:
        return "confirmed" if latest["response"] == "confirm" else "disputed"
    if not has_phone or not shared_at:
        return "not_sent"
    now = now or now_utc()
    if now - parse_iso(shared_at) >= timedelta(hours=settings.no_reply_hours):
        return "no_reply"
    return "sent"


STATUS_COLOR = {"confirmed": "green", "disputed": "red", "no_reply": "yellow", "sent": "grey", "not_sent": "grey",
                "cancelled": "none", "superseded": "none"}
STATUS_LABEL = {
    "confirmed": ("Haan bola", "हाँ बोला"), "disputed": ("Galat bola", "ग़लत बोला"),
    "no_reply": ("Jawab nahi aaya", "जवाब नहीं आया"), "sent": ("Bheja, intezaar", "भेजा, इंतज़ार"),
    "not_sent": ("Abhi bheja nahi", "अभी भेजा नहीं"), "cancelled": ("Hataya", "हटाया"),
    "superseded": ("Badla gaya", "बदला गया"),
}


def day_units(e: dict) -> float:
    if e["kind"] != "work":
        return 0.0
    return 0.5 if e["day_part"] == "half" else 1.0


def view_entry(conn, e: dict, contractor: dict | None = None, now: datetime | None = None, with_history=True) -> dict:
    contractor = contractor or dict(conn.execute("SELECT * FROM contractors WHERE id = ?", (e["contractor_id"],)).fetchone())
    rs = responses(conn, e["id"]) if with_history else []
    latest = rs[-1] if rs else (latest_response(conn, e["id"]) if not with_history else None)
    nxt = successor(conn, e["id"])
    shared = first_share(conn, e["id"])
    st = status_of(e, latest, bool(contractor["phone"]), shared, bool(nxt), now)
    floor = settings.min_daily_wage_paise
    short = minwage.shortfall_paise(e["kind"], e["hours"], e["day_part"], e["wage_paise"], floor)
    return {
        "id": e["id"], "kind": e["kind"], "date": e["work_date"], "date_label": short_date(e["work_date"]),
        "hours": e["hours"], "day_part": e["day_part"], "day_units": day_units(e),
        "wage": e["wage_paise"] / 100, "advance": e["advance_paise"] / 100, "amount": e["amount_paise"] / 100,
        "site": e["site"], "transcript": e["transcript"], "lat": e["lat"], "lon": e["lon"],
        "accuracy_m": e["accuracy_m"], "recorded_at": e["recorded_at"], "created_at": e["created_at"],
        "token": e["token"], "corrects_id": e["corrects_id"], "reason": e["reason"],
        "superseded_by": nxt["id"] if nxt else None, "status": st, "color": STATUS_COLOR[st],
        "status_label": STATUS_LABEL[st][0], "status_label_hi": STATUS_LABEL[st][1], "shared_at": shared,
        "responses": [{"response": r["response"], "note": r["note"], "proposed": r["proposed"], "via": r["via"],
                       "same_device": bool(r["same_device"]), "at": r["created_at"]} for r in rs],
        "hash": e["hash"][:12], "contractor_id": e["contractor_id"], "contractor": contractor["name"],
        "below_min": short > 0, "min_short": short / 100,
        "min_due": minwage.due_paise(e["hours"], e["day_part"], floor) / 100 if short else None,
    }


def _entries(conn, contractor_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM entries WHERE contractor_id = ? ORDER BY work_date, id",
                                          (contractor_id,)).fetchall()]


def summarize(views: list[dict]) -> dict:
    """Totals over active entries only (not cancelled, not replaced by a correction)."""
    active = [v for v in views if v["status"] not in ("cancelled", "superseded")]
    work = [v for v in active if v["kind"] == "work"]
    pays = [v for v in active if v["kind"] == "payment"]
    wages = sum(round(v["wage"] * 100) for v in work)
    adv = sum(round(v["advance"] * 100) for v in work)
    paid = sum(round(v["amount"] * 100) for v in pays)
    def units(pred):
        return sum(v["day_units"] for v in work if pred(v))
    return {
        "wages_paise": wages, "advances_paise": adv, "payments_paise": paid, "balance_paise": wages - adv - paid,
        "days": units(lambda v: True),
        "days_confirmed": units(lambda v: v["status"] == "confirmed"),
        "days_waiting": units(lambda v: v["status"] in ("sent", "no_reply", "not_sent")),
        "days_no_reply": units(lambda v: v["status"] == "no_reply"),
        "days_disputed": units(lambda v: v["status"] == "disputed"),
        "disputed": sum(1 for v in active if v["status"] == "disputed"),
        "waiting": sum(1 for v in active if v["status"] in ("sent", "no_reply", "not_sent")),
        "not_sent": sum(1 for v in active if v["status"] == "not_sent"),
        "no_reply": sum(1 for v in active if v["status"] == "no_reply"),
        "confirmed": sum(1 for v in active if v["status"] == "confirmed"),
        "dots": [v["color"] for v in active][-14:],
        # agreed below the legal minimum wage (active work entries only)
        "below_min": sum(1 for v in work if v.get("below_min")),
        "min_short_paise": sum(round(v.get("min_short", 0) * 100) for v in work),
    }


def contractor_detail(conn, contractor: dict, now: datetime | None = None) -> dict:
    views = [view_entry(conn, e, contractor, now) for e in _entries(conn, contractor["id"])]
    return {"contractor": public_contractor(conn, contractor), "entries": views, "summary": summarize(views)}


def public_contractor(conn, c: dict) -> dict:
    return {"id": c["id"], "name": c["name"], "phone": c["phone"], "proof_token": c["proof_token"], "lang": c.get("lang"),
            "payroll_token": payroll_token(conn, c["phone"]) if c["phone"] else None}


def worker_home(conn, worker: dict, now: datetime | None = None) -> dict:
    cards = []
    for c in list_contractors(conn, worker["id"]):
        det = contractor_detail(conn, c, now)
        last = max((v["date"] for v in det["entries"]), default="")
        cards.append({**det["contractor"], "summary": det["summary"], "last_date": last})
    cards.sort(key=lambda x: x["last_date"], reverse=True)
    return {"worker": {"id": worker["id"], "name": worker["name"], "lang": msg.norm_lang(worker.get("lang"))},
            "contractors": cards}


def work_dates(conn, worker_id: int) -> dict[int, set[str]]:
    """Days that already have an active work entry, per contractor (for the 'said twice?' check)."""
    rows = conn.execute(
        """SELECT e.contractor_id, e.work_date FROM entries e
           WHERE e.worker_id = ? AND e.kind = 'work'
             AND NOT EXISTS (SELECT 1 FROM entries n WHERE n.corrects_id = e.id)""", (worker_id,)).fetchall()
    out: dict[int, set[str]] = {}
    for r in rows:
        out.setdefault(r["contractor_id"], set()).add(r["work_date"])
    return out


def usual_wage(conn, worker_id: int) -> int | None:
    """Median full-day wage of this worker's recent active work entries (needs 3+ to be meaningful)."""
    rows = conn.execute(
        """SELECT e.wage_paise FROM entries e
           WHERE e.worker_id = ? AND e.kind = 'work' AND (e.day_part IS NULL OR e.day_part = 'full')
             AND NOT EXISTS (SELECT 1 FROM entries n WHERE n.corrects_id = e.id)
           ORDER BY e.id DESC LIMIT 20""", (worker_id,)).fetchall()
    wages = [r["wage_paise"] for r in rows if r["wage_paise"] > 0]
    if len(wages) < 3:
        return None
    return int(median(wages) // 100)


# ---------------------------------------------------------------- WhatsApp text

def contractor_lang(contractor: dict, worker: dict | None = None) -> str:
    """The contractor reads his messages in his own language; default is the worker's language."""
    return msg.norm_lang(contractor.get("lang") or (worker or {}).get("lang"))


def _wa_line(v: dict, lang: str) -> str:
    if v["kind"] == "payment":
        return msg.text("wa_paid", lang, date=v["date_label"], amount=fmt_rupees(round(v["amount"] * 100)))
    _, work = msg.work_words(v["hours"], v["day_part"], lang)  # the script form, not Roman
    line = msg.text("wa_work", lang, date=v["date_label"], work=work, wage=fmt_rupees(round(v["wage"] * 100)))
    adv = round(v["advance"] * 100)
    line += msg.text("wa_adv", lang, amount=fmt_rupees(adv)) if adv else msg.text("wa_noadv", lang)
    if v["site"]:
        line += msg.text("wa_site", lang, site=v["site"])
    return line


def whatsapp_text(conn, worker: dict, contractor: dict, entry_view: dict, base_url: str, first_time: bool) -> str:
    lang = contractor_lang(contractor, worker)
    link = f"{base_url}/c/{entry_view['token']}"
    name = msg.name_with_honorific(contractor["name"], lang)[1]
    head = msg.text("wa_fix", lang) if entry_view.get("corrects_id") else ""
    text = (msg.text("wa_head", lang, name=name, worker=worker["name"]) + "\n" + head + _wa_line(entry_view, lang)
            + "\n\n" + msg.text("wa_cta", lang) + "\n" + link)
    if first_time and contractor["phone"]:
        text += "\n\n" + msg.text("wa_payroll", lang) + f"\n{base_url}/payroll/{payroll_token(conn, contractor['phone'])}"
    return text


def reminder_text(conn, worker: dict, contractor: dict, base_url: str, now=None) -> str | None:
    det = contractor_detail(conn, contractor, now)
    pending = [v for v in det["entries"] if v["status"] in ("sent", "no_reply", "not_sent")]
    if not pending or not contractor["phone"]:
        return None
    lang = contractor_lang(contractor, worker)
    name = msg.name_with_honorific(contractor["name"], lang)[1]
    lines = "\n".join("• " + _wa_line(v, lang) for v in pending[-10:])
    return (msg.text("rem_head", lang, name=name, worker=worker["name"], n=len(pending)) + "\n" + lines + "\n\n"
            + msg.text("rem_cta", lang) + f"\n{base_url}/payroll/{payroll_token(conn, contractor['phone'])}")


def wa_link(phone: str | None, text: str) -> str:
    from urllib.parse import quote

    return f"https://wa.me/91{phone}?text={quote(text)}" if phone else f"https://wa.me/?text={quote(text)}"


# ---------------------------------------------------------------- voice questions

def _days_text(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def answer_query(conn, worker: dict, q: dict, today: date, now=None, lang: str = msg.DEFAULT_LANG) -> dict:
    lang = msg.norm_lang(lang)
    end_d, end_s = msg.sentence_end(lang)
    t = q.get("type")
    contractors = list_contractors(conn, worker["id"])
    if not contractors:
        return msg.say("no_entries", lang)

    def nm(name):
        return msg.name_with_honorific(name, lang)

    def joined(parts):  # list of {"say","speak"} -> "a, b, c"
        return (", ".join(p["say"] for p in parts), ", ".join(p["speak"] for p in parts))

    if t == "query_balance" and q.get("contractor"):
        c = find_contractor(conn, worker["id"], q["contractor"])
        if not c:
            return msg.say("not_found", lang, name=display_name(q["contractor"]) or q["contractor"])
        s = contractor_detail(conn, c, now)["summary"]
        bal = s["balance_paise"]
        if bal > 0:
            head = msg.say("bal_due", lang, name=nm(c["name"]), amount=fmt_rupees(bal))
        elif bal < 0:
            head = msg.say("bal_over", lang, name=nm(c["name"]), amount=fmt_rupees(-bal))
        else:
            head = msg.say("bal_even", lang, name=nm(c["name"]))
        parts = []
        if s["days_confirmed"]:
            parts.append(msg.say("p_confirmed", lang, n=_days_text(s["days_confirmed"])))
        if s["days_waiting"]:
            parts.append(msg.say("p_waiting", lang, n=_days_text(s["days_waiting"])))
        if s["disputed"]:
            parts.append(msg.say("p_disputed", lang, n=s["disputed"]))
        out = dict(head)
        if parts:
            d, sp = joined(parts)
            out = {"say": f"{head['say']} {d}{end_d}", "speak": f"{head['speak']} {sp}{end_s}"}
        out["contractor_id"] = c["id"]
        return out

    if t == "query_week":
        start, end = week_bounds(today)
        offset = q.get("week_offset") or 0
        if offset:
            start, end = start + timedelta(days=7 * offset), end + timedelta(days=7 * offset)
        per = []
        total = 0.0
        for c in contractors:
            views = [view_entry(conn, e, c, now, with_history=False) for e in _entries(conn, c["id"])]
            d = sum(v["day_units"] for v in views if v["kind"] == "work" and v["status"] not in ("cancelled", "superseded")
                    and start.isoformat() <= v["date"] <= end.isoformat())
            if d:
                per.append((c["name"], d))
                total += d
        label = msg.say("last_week" if offset else "this_week", lang)
        label = (label["say"], label["speak"])
        if not total:
            return msg.say("week_none", lang, label=label)
        per.sort(key=lambda x: -x[1])
        items = [(f"{nm(n)[0]} {_days_text(d)}", f"{nm(n)[1]} {_days_text(d)}") for n, d in per]
        lst = (", ".join(i[0] for i in items), ", ".join(i[1] for i in items))
        return msg.say("week_total", lang, label=label, n=_days_text(total), list=lst)

    # query_all (and query_balance without a name)
    dues = []
    for c in contractors:
        bal = contractor_detail(conn, c, now)["summary"]["balance_paise"]
        if bal > 0:
            dues.append((c["name"], bal))
    if not dues:
        return msg.say("no_dues", lang)
    dues.sort(key=lambda x: -x[1])
    total = sum(b for _, b in dues)
    lst = (", ".join(f"{nm(n)[0]} {fmt_rupees(b)}" for n, b in dues), ", ".join(f"{nm(n)[1]} {fmt_rupees(b)}" for n, b in dues))
    return msg.say("dues_total", lang, list=lst, total=fmt_rupees(total))


def hisaab_targets(conn, worker: dict, contractor_name: str | None) -> list[dict]:
    if contractor_name:
        c = find_contractor(conn, worker["id"], contractor_name)
        if c:
            return [{"id": c["id"], "name": c["name"], "proof_token": c["proof_token"]}]
    return [{"id": c["id"], "name": c["name"], "proof_token": c["proof_token"]} for c in list_contractors(conn, worker["id"])]


# ---------------------------------------------------------------- proof sheet & payroll

def proof_data(conn, proof_token: str, now=None) -> dict:
    if not proof_token or len(proof_token) > 64:
        raise LedgerError("not_found", "Hisaab nahi mila.", 404)
    row = conn.execute("SELECT * FROM contractors WHERE proof_token = ?", (proof_token,)).fetchone()
    if not row:
        raise LedgerError("not_found", "Hisaab nahi mila.", 404)
    c = dict(row)
    worker = dict(conn.execute("SELECT id, name, lang FROM workers WHERE id = ?", (c["worker_id"],)).fetchone())
    det = contractor_detail(conn, c, now)
    for v in det["entries"]:
        v.pop("token", None)  # the proof sheet is shareable; confirmation secrets stay private
    chain_ok, _ = verify_chain(conn, c["worker_id"])
    return {"worker": worker, "contractor": {"name": c["name"], "phone": c["phone"]},
            "phone_history": phone_history(conn, c["id"]), "entries": det["entries"], "summary": det["summary"],
            "chain_ok": chain_ok, "prepared_at": iso_utc(now), "lang": msg.norm_lang(worker.get("lang")),
            "min_wage": settings.min_daily_wage_paise / 100, "min_wage_note": settings.min_wage_note}


def payroll_data(conn, token: str, week_start: date, now=None) -> dict:
    row = conn.execute("SELECT phone FROM payroll_tokens WHERE token = ?", (token,)).fetchone() if token and len(token) <= 64 else None
    if not row:
        raise LedgerError("not_found", "Link galat hai.", 404)
    phone = row["phone"]
    start, end = week_bounds(week_start)
    workers = []
    rows = [dict(r) for r in conn.execute("SELECT * FROM contractors WHERE phone = ? ORDER BY id", (phone,)).fetchall()]
    langs = [r["lang"] for r in rows if r.get("lang")]
    for c in rows:
        w = dict(conn.execute("SELECT id, name FROM workers WHERE id = ?", (c["worker_id"],)).fetchone())
        det = contractor_detail(conn, c, now)
        week = [v for v in det["entries"] if start.isoformat() <= v["date"] <= end.isoformat()]
        if not week and det["summary"]["balance_paise"] == 0:
            continue
        ws = summarize(week)
        workers.append({
            "worker": w, "contractor_name": c["name"], "contractor_id": c["id"], "week": ws, "overall": det["summary"],
            "entries": [{k: v[k] for k in ("id", "kind", "date", "date_label", "hours", "day_part", "wage", "advance",
                                           "amount", "site", "status", "color", "status_label_hi", "token", "responses")}
                        for v in week],
        })
    total_due = sum(max(w["overall"]["balance_paise"], 0) for w in workers)
    return {"phone_last4": phone[-4:], "week_start": start.isoformat(), "week_end": end.isoformat(),
            "workers": workers, "week_wages_paise": sum(w["week"]["wages_paise"] for w in workers),
            "total_due_paise": total_due, "contractor_name": workers[0]["contractor_name"] if workers else None,
            "lang": langs[0] if langs else msg.DEFAULT_LANG}


def confirm_week(conn, token: str, contractor_id: int, week_start: date, same_device_fn=None) -> int:
    row = conn.execute("SELECT phone FROM payroll_tokens WHERE token = ?", (token,)).fetchone() if token and len(token) <= 64 else None
    if not row:
        raise LedgerError("not_found", "Link galat hai.", 404)
    c = conn.execute("SELECT * FROM contractors WHERE id = ? AND phone = ?", (contractor_id, row["phone"])).fetchone()
    if not c:
        raise LedgerError("not_found", "Mazdoor nahi mila.", 404)
    c = dict(c)
    start, end = week_bounds(week_start)
    done = 0
    for e in _entries(conn, c["id"]):
        if not (start.isoformat() <= e["work_date"] <= end.isoformat()) or e["kind"] == "void":
            continue
        if successor(conn, e["id"]) or latest_response(conn, e["id"]):
            continue  # only answer what is still waiting; never overwrite a dispute in bulk
        same = same_device_fn(c["worker_id"]) if same_device_fn else False
        add_response(conn, e, "confirm", note=None, proposed=None, via="payroll", same_device=same)
        done += 1
    return done


# ---------------------------------------------------------------- integrity

def verify_chain(conn, worker_id: int) -> tuple[bool, int | None]:
    prev = GENESIS
    for r in conn.execute("SELECT * FROM entries WHERE worker_id = ? ORDER BY id", (worker_id,)).fetchall():
        e = dict(r)
        if e["prev_hash"] != prev or entry_hash(e) != e["hash"]:
            return False, e["id"]
        prev = e["hash"]
    return True, None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
