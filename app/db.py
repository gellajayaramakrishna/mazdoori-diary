"""SQLite storage.

The diary is evidence, so "append-only" is enforced by the database itself, not just
by the app code: triggers abort any UPDATE or DELETE on entries, contractor
responses, phone-number changes and share logs. A mistake is fixed by adding a new
entry that points at the old one (`corrects_id`); both stay visible forever.
"""
import secrets
import sqlite3
import threading
from pathlib import Path

from .config import settings

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS app_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workers (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,      -- only a hash of the device token is stored
    created_at   TEXT NOT NULL,
    last_ip_hash TEXT,
    last_ua_hash TEXT,
    lang         TEXT                       -- hi | en | te | mr | gu | bn
);

CREATE TABLE IF NOT EXISTS contractors (
    id          INTEGER PRIMARY KEY,
    worker_id   INTEGER NOT NULL REFERENCES workers(id),
    name        TEXT NOT NULL,              -- Roman script, no honorific
    name_key    TEXT NOT NULL,              -- folded spelling used for matching
    phone       TEXT,                       -- 10 digit Indian mobile
    proof_token TEXT NOT NULL UNIQUE,       -- read-only link to the proof sheet
    created_at  TEXT NOT NULL,
    lang        TEXT,                       -- language of his WhatsApp messages and pages
    UNIQUE (worker_id, name_key)
);

CREATE TABLE IF NOT EXISTS phone_changes (
    id            INTEGER PRIMARY KEY,
    contractor_id INTEGER NOT NULL REFERENCES contractors(id),
    old_phone     TEXT,
    new_phone     TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payroll_tokens (
    phone      TEXT PRIMARY KEY,
    token      TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
    id            INTEGER PRIMARY KEY,
    worker_id     INTEGER NOT NULL REFERENCES workers(id),
    contractor_id INTEGER NOT NULL REFERENCES contractors(id),
    kind          TEXT NOT NULL CHECK (kind IN ('work', 'payment', 'void')),
    work_date     TEXT NOT NULL,
    hours         REAL,
    day_part      TEXT CHECK (day_part IN ('full', 'half') OR day_part IS NULL),
    wage_paise    INTEGER NOT NULL DEFAULT 0 CHECK (wage_paise >= 0),
    advance_paise INTEGER NOT NULL DEFAULT 0 CHECK (advance_paise >= 0),
    amount_paise  INTEGER NOT NULL DEFAULT 0 CHECK (amount_paise >= 0),
    site          TEXT,
    transcript    TEXT,
    lat           REAL,
    lon           REAL,
    accuracy_m    REAL,
    recorded_at   TEXT NOT NULL,            -- when the worker spoke (may be earlier if queued offline)
    created_at    TEXT NOT NULL,            -- when the server stored it
    client_id     TEXT NOT NULL UNIQUE,     -- makes offline re-sends idempotent
    token         TEXT NOT NULL UNIQUE,     -- secret for the contractor's confirmation link
    corrects_id   INTEGER REFERENCES entries(id),
    reason        TEXT,                     -- worker_fix | accepted_dispute | cancel
    prev_hash     TEXT NOT NULL,
    hash          TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS ix_entries_contractor ON entries(contractor_id);
CREATE INDEX IF NOT EXISTS ix_entries_corrects ON entries(corrects_id);
CREATE INDEX IF NOT EXISTS ix_entries_worker ON entries(worker_id, id);

CREATE TABLE IF NOT EXISTS responses (
    id            INTEGER PRIMARY KEY,
    entry_id      INTEGER NOT NULL REFERENCES entries(id),
    response      TEXT NOT NULL CHECK (response IN ('confirm', 'dispute')),
    note          TEXT,
    proposed_json TEXT,                     -- contractor's version when he disputes
    via           TEXT NOT NULL,            -- link | payroll | accepted
    same_device   INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_responses_entry ON responses(entry_id, id);

CREATE TABLE IF NOT EXISTS shares (
    id         INTEGER PRIMARY KEY,
    entry_id   INTEGER NOT NULL REFERENCES entries(id),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_shares_entry ON shares(entry_id);
"""

APPEND_ONLY = ["entries", "responses", "phone_changes", "shares"]


def _triggers() -> str:
    out = []
    for t in APPEND_ONLY:
        out.append(f"""
CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t}
BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;
CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t}
BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;""")
    return "\n".join(out)


# One writer at a time keeps the per-worker hash chain consistent.
write_lock = threading.Lock()


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or settings.db_path
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL" if path != ":memory:" else "PRAGMA journal_mode = MEMORY")
    return conn


# columns added after the first release; older databases get them on startup
MIGRATIONS = [("workers", "lang", "TEXT"), ("contractors", "lang", "TEXT")]


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA + _triggers())
    for table, column, kind in MIGRATIONS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    row = conn.execute("SELECT value FROM app_meta WHERE key = 'salt'").fetchone()
    if not row:
        conn.execute("INSERT INTO app_meta (key, value) VALUES ('salt', ?)", (secrets.token_hex(16),))
    conn.commit()


def salt(conn: sqlite3.Connection) -> str:
    return conn.execute("SELECT value FROM app_meta WHERE key = 'salt'").fetchone()["value"]
