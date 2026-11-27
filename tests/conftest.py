import sys
import uuid
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, ledger  # noqa: E402
from app.security import limiter  # noqa: E402

TODAY = date(2026, 11, 20)  # a Friday


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    db.init(c)
    yield c
    c.close()


@pytest.fixture
def worker(conn):
    w, token = ledger.create_worker(conn, "Ramesh")
    w["token"] = token
    return w


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import dataclasses

    from app import llm
    from app import main as main_mod

    # tests never call real APIs, even if a developer's .env has keys
    monkeypatch.setattr(llm, "extract", lambda *a, **k: None)
    monkeypatch.setattr(main_mod, "settings", dataclasses.replace(main_mod.settings, stt_api_key="", llm_api_key=""))
    create_app = main_mod.create_app
    limiter.reset()
    app = create_app(str(tmp_path / "api.db"))
    with TestClient(app) as tc:
        yield tc


def cid() -> str:
    return uuid.uuid4().hex


def work(conn, worker, name="Sharma", wage=500, advance=0, d="2026-11-20", hours=8.0, day_part=None, **kw):
    c = ledger.get_or_create_contractor(conn, worker["id"], name)
    fields = ledger.validate_fields("work", {"date": d, "wage": wage, "advance": advance, "hours": hours,
                                             "day_part": day_part}, TODAY)
    e, _ = ledger.add_entry(conn, worker["id"], c["id"], "work", fields, client_id=cid(), **kw)
    return e, c


def payment(conn, worker, name="Sharma", amount=1000, d="2026-11-20"):
    c = ledger.get_or_create_contractor(conn, worker["id"], name)
    fields = ledger.validate_fields("payment", {"date": d, "amount": amount}, TODAY)
    e, _ = ledger.add_entry(conn, worker["id"], c["id"], "payment", fields, client_id=cid())
    return e, c
