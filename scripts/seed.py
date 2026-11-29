"""Fill the database with two weeks of realistic demo data.

    python -m scripts.seed            # add demo data (if the database is empty)
    python -m scripts.seed --reset    # delete the database file first

Creates worker "Ramesh Kumar" with 3 contractors (Sharma, Verma, Gupta) and a second
worker "Suresh" who also works for Sharma, so the contractor payroll page shows two
workers. Statuses are mixed: confirmed, disputed, no reply after 48h, sent, a
correction and a cancelled entry.
"""
import argparse
import os
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, ledger  # noqa: E402
from app.config import settings  # noqa: E402
from app.security import sha256  # noqa: E402
from app.timeutil import IST, today_ist  # noqa: E402

DEMO_TOKEN = os.getenv("DEMO_TOKEN", "demo-ramesh-2026")
SITES = {"Sharma": (18.5590, 73.7868, "Baner"), "Verma": (18.5975, 73.7898, "Wakad"),
         "Gupta": (18.5913, 73.7389, "Hinjewadi")}


def _at(day, hour, minute=0):
    """A moment on a given IST day, as an aware UTC datetime."""
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST).astimezone(timezone.utc)


def _worker(conn, name, token):
    with db.write_lock:
        cur = conn.execute("INSERT INTO workers (name, token_hash, created_at) VALUES (?, ?, ?)",
                           (name, sha256(token), ledger.iso_utc()))
        conn.commit()
    return dict(conn.execute("SELECT * FROM workers WHERE id = ?", (cur.lastrowid,)).fetchone())


def _entry(conn, worker, contractor, kind, day, today, rnd, transcript, **draft):
    lat, lon, site = SITES.get(contractor["name"], (18.52, 73.85, None))
    draft.setdefault("site", site if kind == "work" else None)
    draft["date"] = day.isoformat()
    fields = ledger.validate_fields(kind, draft, today)
    spoke = _at(day, 18, rnd.randint(5, 55))
    e, _ = ledger.add_entry(conn, worker["id"], contractor["id"], kind, fields, client_id=f"seed-{rnd.getrandbits(64):016x}",
                            transcript=transcript, lat=lat + rnd.uniform(-0.0008, 0.0008), lon=lon + rnd.uniform(-0.0008, 0.0008),
                            accuracy=rnd.choice([8, 12, 15, 25]), recorded_at=ledger.iso_utc(spoke), now=spoke)
    return e


def seed(conn, today=None, token=DEMO_TOKEN):
    today = today or today_ist()
    rnd = random.Random(42)
    ramesh = _worker(conn, "Ramesh Kumar", token)
    suresh = _worker(conn, "Suresh", "demo-suresh-2026")

    sharma = ledger.get_or_create_contractor(conn, ramesh["id"], "Sharma ji")
    verma = ledger.get_or_create_contractor(conn, ramesh["id"], "Verma sahab")
    gupta = ledger.get_or_create_contractor(conn, ramesh["id"], "Gupta ji")
    sharma = ledger.set_phone(conn, ramesh["id"], sharma["id"], "9876543210")
    verma = ledger.set_phone(conn, ramesh["id"], verma["id"], "9123456780")
    gupta = ledger.set_phone(conn, ramesh["id"], gupta["id"], "9988776655")
    sharma_s = ledger.get_or_create_contractor(conn, suresh["id"], "Sharma seth")
    sharma_s = ledger.set_phone(conn, suresh["id"], sharma_s["id"], "9876543210")

    def days(start, end):
        for off in range(start, end + 1):
            d = today + timedelta(days=off)
            if d.weekday() != 6:  # Sunday off
                yield d

    # Ramesh @ Sharma, two weeks ago to a week ago: mostly confirmed, one dispute, one payment
    for i, d in enumerate(days(-13, -6)):
        hours = 8.0 if i % 3 else None
        adv = 200 if i in (1, 4) else 0
        said = (f"Sharma ji ki site pe {int(hours)} ghante kaam kiya, 600 tay" if hours else "Sharma ji ke yahan pura din, 600 tay")
        if adv:
            said += ", 200 advance mila"
        wage = 700 if i == 3 else 600
        if i == 3:
            said = "Sharma ji ki site pe 10 ghante kaam kiya 700 tay hua"
            hours = 10.0
        e = _entry(conn, ramesh, sharma, "work", d, today, rnd, said, hours=hours, day_part=None if hours else "full",
                   wage=wage, advance=adv)
        ledger.add_share(conn, e["id"], at=_at(d, 19, 10))
        if i == 3:
            ledger.add_response(conn, e, "dispute", "8 ghante hi kaam hua tha", {"hours": 8, "wage": 600, "advance": 0},
                                via="link", at=_at(d + timedelta(days=1), 10, 30))
        else:
            ledger.add_response(conn, e, "confirm", None, None, via="link", at=_at(d + timedelta(days=1), 10, 30))
    pay_day = today - timedelta(days=7)
    p = _entry(conn, ramesh, sharma, "payment", pay_day, today, rnd, "Sharma ji ne 2000 diye", amount=2000)
    ledger.add_share(conn, p["id"], at=_at(pay_day, 19, 0))
    ledger.add_response(conn, p, "confirm", None, None, via="link", at=_at(pay_day, 20, 0))

    # Ramesh @ Verma, this week: sent, no reply for more than 48h (yellow), latest one just sent
    vdays = list(days(-5, -1))
    for d in vdays:
        e = _entry(conn, ramesh, verma, "work", d, today, rnd, "Verma sahab ke yahan pura din, 650 tay hua",
                   day_part="full", wage=650, advance=100 if d == vdays[0] else 0)
        share_at = _at(d, 19, 30) if d == vdays[-1] else _at(vdays[0] + timedelta(days=1), 9, 0)
        ledger.add_share(conn, e["id"], at=min(share_at, datetime.now(timezone.utc)))

    # Ramesh @ Gupta: a correction (old line stays struck through) and a cancelled mistake
    g1 = _entry(conn, ramesh, gupta, "work", today - timedelta(days=4), today, rnd,
                "Gupta ji ki site pe 8 ghante, 500 tay", hours=8, wage=500)
    ledger.add_share(conn, g1["id"], at=_at(today - timedelta(days=4), 19, 0))
    g1b = ledger.correct_entry(conn, ramesh["id"], g1["id"], {"date": g1["work_date"], "hours": 9, "wage": 550,
                               "site": "Hinjewadi"}, f"seed-fix-{rnd.getrandbits(32):08x}", today)
    ledger.add_share(conn, g1b["id"], at=_at(today - timedelta(days=4), 19, 20))
    ledger.add_response(conn, g1b, "confirm", None, None, via="link", at=_at(today - timedelta(days=3), 9, 0))
    # a full day agreed at 450: below the legal minimum wage, so the app flags it
    g2 = _entry(conn, ramesh, gupta, "work", today - timedelta(days=2), today, rnd,
                "Gupta ji ki site pe pura din, 450 tay", day_part="full", wage=450)
    ledger.add_share(conn, g2["id"], at=_at(today - timedelta(days=2), 19, 0))
    g3 = _entry(conn, ramesh, gupta, "work", today - timedelta(days=2), today, rnd,
                "Gupta ji ki site pe pura din, 450 tay", day_part="full", wage=450)
    ledger.cancel_entry(conn, ramesh["id"], g3["id"], f"seed-cancel-{rnd.getrandbits(32):08x}")

    # Suresh @ Sharma (same contractor phone -> shows up on Sharma's payroll page)
    for i, d in enumerate(days(-6, -1)):
        e = _entry(conn, suresh, sharma_s, "work", d, today, rnd, "Sharma seth ki site pe pura din, 550", day_part="full",
                   wage=550, advance=0)
        ledger.add_share(conn, e["id"], at=_at(d, 19, 0))
        if i < 3:
            ledger.add_response(conn, e, "confirm", None, None, via="payroll", at=_at(d + timedelta(days=1), 9, 0))

    return {"worker_token": token, "sharma_payroll": ledger.payroll_token(conn, "9876543210"),
            "sharma_proof": sharma["proof_token"]}


def main():
    ap = argparse.ArgumentParser(description="Load demo data")
    ap.add_argument("--reset", action="store_true", help="delete the database file first")
    ap.add_argument("--base", default="http://localhost:8000", help="base URL to print links for")
    args = ap.parse_args()
    path = Path(settings.db_path)
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            Path(str(path) + suffix).unlink(missing_ok=True)
    conn = db.connect(str(path))
    db.init(conn)
    if conn.execute("SELECT 1 FROM workers LIMIT 1").fetchone():
        print("Database already has data. Use --reset to start fresh.")
        return
    out = seed(conn)
    pending = conn.execute(
        """SELECT e.token FROM entries e JOIN contractors c ON c.id = e.contractor_id
           WHERE c.name = 'Verma' AND NOT EXISTS (SELECT 1 FROM responses r WHERE r.entry_id = e.id)
           ORDER BY e.id DESC LIMIT 1""").fetchone()["token"]
    b = args.base.rstrip("/")
    print("Demo data loaded.\n")
    print(f"  Worker app (Ramesh):        {b}/?restore={out['worker_token']}")
    print(f"  Contractor link (Verma):    {b}/c/{pending}")
    print(f"  Sharma's weekly payroll:    {b}/payroll/{out['sharma_payroll']}")
    print(f"  Proof sheet (Sharma):       {b}/p/{out['sharma_proof']}")


if __name__ == "__main__":
    main()
