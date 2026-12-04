"""HTTP layer: worker API (device token), contractor API (secret link tokens), pages."""
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import date

from fastapi.concurrency import run_in_threadpool
from fastapi import Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, dialog, ledger, llm, understand
from . import messages as msg
from .config import BASE_DIR, settings
from .numbers import parse_phone
from .security import limiter, salted
from .timeutil import IST, parse_iso, today_ist

log = logging.getLogger("mazdoori")
STATIC = BASE_DIR / "static"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_AUDIO_BYTES = 8 * 1024 * 1024


# ---------------------------------------------------------------- request models

class NewWorker(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    lang: str | None = Field(default=None, max_length=5)


class LangIn(BaseModel):
    lang: str = Field(max_length=5)


class Turn(BaseModel):
    text: str = Field(default="", max_length=1000)
    state: dict | None = None
    recorded_at: str | None = None  # set when replaying a voice note recorded offline


class FixField(BaseModel):
    state: dict | None = None
    field: str = Field(max_length=20)


class NewEntry(BaseModel):
    client_id: str = Field(min_length=8, max_length=64)
    intent: str
    draft: dict
    transcripts: list[str] = Field(default_factory=list, max_length=20)
    lat: float | None = None
    lon: float | None = None
    accuracy: float | None = None
    recorded_at: str | None = None


class Correction(BaseModel):
    client_id: str = Field(min_length=8, max_length=64)
    draft: dict | None = None


class PhoneIn(BaseModel):
    phone: str = Field(max_length=200)
    lang: str | None = Field(default=None, max_length=5)  # language for this contractor's messages


class ContractorReply(BaseModel):
    response: str
    note: str | None = Field(default=None, max_length=500)
    proposed: dict | None = None


class WeekConfirm(BaseModel):
    contractor_id: int
    week: str | None = None


# ---------------------------------------------------------------- app

def spoken_day(recorded_at: str | None) -> date:
    """'Aaj' means the day the worker spoke. For a voice note queued offline that can be
    an earlier day; never later than today and never beyond the backdate limit."""
    today = today_ist()
    if not recorded_at:
        return today
    try:
        d = parse_iso(recorded_at).astimezone(IST).date()
    except ValueError:
        return today
    if d > today or (today - d).days > settings.max_backdate_days:
        return today
    return d


def create_app(db_path: str | None = None) -> FastAPI:
    path = db_path or settings.db_path

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = db.connect(path)
        db.init(conn)
        if settings.seed_on_start and not conn.execute("SELECT 1 FROM workers LIMIT 1").fetchone():
            from scripts.seed import seed

            seed(conn)
            log.info("demo data loaded")
        conn.close()
        yield

    app = FastAPI(title="Mazdoori Diary", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.db_path = path

    def get_conn():
        conn = db.connect(app.state.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def client_ip(request: Request) -> str:
        # the right-most X-Forwarded-For value is the one added by our own proxy (Render);
        # values further left are whatever the client chose to send, so they can't be trusted
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[-1].strip()
        return request.client.host if request.client else "unknown"

    def device_hashes(request: Request, conn) -> tuple[str | None, str | None]:
        s = db.salt(conn)
        return salted(client_ip(request), s), salted(request.headers.get("user-agent", ""), s)

    def base_url(request: Request) -> str:
        public = os.getenv("PUBLIC_BASE_URL")
        if public:
            return public.rstrip("/")
        proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
        return f"{proto}://{host}"

    def req_lang(request: Request) -> str:
        return msg.norm_lang(request.headers.get("x-lang") or request.query_params.get("lang"))

    def limit(bucket: str, key: str, n: int, window: int):
        if not limiter.allow(bucket, key, n, window):
            raise ledger.LedgerError("rate_limited", "Thoda ruk kar dobara koshish kijiye.", 429)

    def current_worker(request: Request, x_worker_token: str | None = Header(default=None), conn=Depends(get_conn)):
        w = ledger.worker_by_token(conn, x_worker_token)
        if not w:
            raise ledger.LedgerError("auth", "Pehle apna naam boliye.", 401)
        ip_h, ua_h = device_hashes(request, conn)
        if (ip_h, ua_h) != (w.get("last_ip_hash"), w.get("last_ua_hash")):
            ledger.touch_worker(conn, w["id"], ip_h, ua_h)
        return w

    def same_device(request: Request, conn, worker_id: int) -> bool:
        """Flags a 'contractor' reply that came from the worker's own phone and network."""
        w = conn.execute("SELECT last_ip_hash, last_ua_hash FROM workers WHERE id = ?", (worker_id,)).fetchone()
        ip_h, ua_h = device_hashes(request, conn)
        return bool(w and w["last_ip_hash"] and w["last_ip_hash"] == ip_h and w["last_ua_hash"] == ua_h)

    @app.exception_handler(ledger.LedgerError)
    async def ledger_error(request: Request, exc: ledger.LedgerError):
        message = exc.message
        key = msg.ERROR_KEYS.get(exc.code)
        if key:
            message = msg.text(key, req_lang(request))
        return JSONResponse({"code": exc.code, "message": message, **exc.extra}, status_code=exc.status)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        h = resp.headers
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"  # link tokens must never leak through the Referer header
        h["Permissions-Policy"] = "microphone=(self), geolocation=(self), camera=()"
        h["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if request.url.path.startswith("/api/"):
            h["Cache-Control"] = "no-store"
        return resp

    # ------------------------------------------------------------ worker API

    @app.get("/api/config")
    def config(conn=Depends(get_conn)):
        # "demo" tells the first screen it can offer a one-tap login into the demo worker
        demo_token = os.getenv("DEMO_TOKEN", "demo-ramesh-2026")
        demo = bool(ledger.worker_by_token(conn, demo_token)) if settings.seed_on_start or os.getenv("SHOW_DEMO") == "1" else False
        return {"stt": settings.stt_enabled, "llm": settings.llm_enabled, "max_wage": settings.max_daily_wage_rupees,
                "min_wage": settings.min_daily_wage_paise / 100, "demo_token": demo_token if demo else None}

    @app.post("/api/workers")
    def new_worker(body: NewWorker, request: Request, conn=Depends(get_conn)):
        limit("new_worker", client_ip(request), 10, 3600)
        w, token = ledger.create_worker(conn, body.name, body.lang or req_lang(request))
        return {"token": token, "worker": {"id": w["id"], "name": w["name"], "lang": w["lang"]}}

    @app.post("/api/me/lang")
    def my_lang(body: LangIn, worker=Depends(current_worker), conn=Depends(get_conn)):
        return {"lang": ledger.set_worker_lang(conn, worker["id"], body.lang)}

    @app.get("/api/me")
    def me(worker=Depends(current_worker), conn=Depends(get_conn)):
        return ledger.worker_home(conn, worker)

    @app.post("/api/transcribe")
    async def transcribe(request: Request, audio: UploadFile = File(...), duration_ms: int = Form(0),
                         voiced_ratio: float = Form(1.0), lang: str = Form(""), worker=Depends(current_worker),
                         conn=Depends(get_conn)):
        lang = msg.norm_lang(lang or req_lang(request))
        limit("stt", str(worker["id"]), 60, 60)
        data = await audio.read(MAX_AUDIO_BYTES + 1)
        def unclear(reason):
            return {"text": "", "unclear": True, "reason": reason, **msg.say("unclear_audio", lang)}
        # push-to-talk guards: too short, or an empty recording. Loudness is judged on the phone,
        # which knows its own mic; the server only rejects clips that are clearly silence.
        if duration_ms < 500:
            return unclear("too short")
        if voiced_ratio < 0.02 or len(data) < 1500:
            return unclear("too quiet")
        if len(data) > MAX_AUDIO_BYTES:
            raise ledger.LedgerError("too_long", "Chhota bolkar dobara koshish kijiye.", 413)
        if not settings.stt_enabled:
            raise ledger.LedgerError("stt_off", msg.text("stt_off", lang), 503)
        # the worker's own contractors go to speech-to-text as spelling hints (most recent first)
        names = [c["name"] for c in ledger.list_contractors(conn, worker["id"])]
        # the network call runs off the event loop, so one slow transcription never stalls other requests
        text = await run_in_threadpool(llm.transcribe, data, audio.filename or "audio.webm",
                                       audio.content_type or "audio/webm", lang, names)
        if text is None:
            raise ledger.LedgerError("stt_failed", "Awaaz samajhne wala server nahi mila. Dobara boliye ya likhiye.", 502)
        if not text:
            return unclear("no words")
        return {"text": text, "unclear": False}

    def _ctx(conn, worker, recorded_at: str | None = None, lang: str = msg.DEFAULT_LANG):
        known = [{"id": c["id"], "name": c["name"], "name_key": c["name_key"]} for c in ledger.list_contractors(conn, worker["id"])]
        today = spoken_day(recorded_at)
        return {"today": today, "contractors": known, "usual_wage": ledger.usual_wage(conn, worker["id"]),
                "work_dates": ledger.work_dates(conn, worker["id"]),
                "max_wage": settings.max_daily_wage_rupees, "max_hours": settings.max_hours,
                "min_wage_paise": settings.min_daily_wage_paise, "max_backdate_days": settings.max_backdate_days, "lang": lang,
                "extract": lambda t: understand.extract(t, known, today, use_llm=settings.llm_enabled)}

    def _finish_turn(conn, worker, reply, lang):
        if reply["action"] == "query":
            reply.update(ledger.answer_query(conn, worker, reply["query"], today_ist(), lang=lang))
        elif reply["action"] == "hisaab":
            targets = ledger.hisaab_targets(conn, worker, reply["query"].get("contractor"))
            reply["targets"] = targets
            if not targets:
                reply.update(msg.say("no_entries", lang))
            elif len(targets) == 1:
                reply.update(msg.say("hisaab_one", lang, name=msg.name_with_honorific(targets[0]["name"], lang)))
            else:
                reply.update(msg.say("hisaab_pick", lang))
        return reply

    @app.post("/api/turn")
    def turn(body: Turn, request: Request, worker=Depends(current_worker), conn=Depends(get_conn)):
        limit("turn", str(worker["id"]), 120, 60)
        lang = req_lang(request)
        reply = dialog.step(llm.clean_transcript(body.text), body.state, _ctx(conn, worker, body.recorded_at, lang))
        return _finish_turn(conn, worker, reply, lang)

    @app.post("/api/turn/fix")
    def turn_fix(body: FixField, request: Request, worker=Depends(current_worker)):
        return dialog.fix_field(body.state, body.field, req_lang(request))

    def _share(conn, request, worker, contractor, entry_view, first_time=None):
        if first_time is None:
            first_time = not conn.execute(
                "SELECT 1 FROM shares s JOIN entries e ON e.id = s.entry_id WHERE e.contractor_id = ? LIMIT 1",
                (contractor["id"],)).fetchone()
        text = ledger.whatsapp_text(conn, worker, contractor, entry_view, base_url(request), first_time)
        return {"text": text, "wa": ledger.wa_link(contractor["phone"], text), "entry_id": entry_view["id"]}

    @app.post("/api/entries")
    def create_entry(body: NewEntry, request: Request, worker=Depends(current_worker), conn=Depends(get_conn)):
        kind = {"log_work": "work", "payment": "payment"}.get(body.intent)
        if not kind:
            raise ledger.LedgerError("bad_kind", "Kaam likhna hai ya paisa mila?")
        d = body.draft or {}
        fields = ledger.validate_fields(kind, d, today_ist())
        cid = d.get("contractor_id") if isinstance(d.get("contractor_id"), int) else None
        contractor = ledger.get_or_create_contractor(conn, worker["id"], str(d.get("contractor") or ""), cid)
        transcript = " | ".join(t.strip()[:300] for t in body.transcripts if isinstance(t, str) and t.strip())
        entry, created = ledger.add_entry(conn, worker["id"], contractor["id"], kind, fields, client_id=body.client_id,
                                          transcript=transcript, lat=body.lat, lon=body.lon, accuracy=body.accuracy,
                                          recorded_at=body.recorded_at)
        contractor = ledger.get_contractor(conn, worker["id"], entry["contractor_id"])
        view = ledger.view_entry(conn, entry, contractor)
        return {"entry": view, "created": created, "contractor": ledger.public_contractor(conn, contractor),
                "needs_phone": not contractor["phone"],
                "share": _share(conn, request, worker, contractor, view) if contractor["phone"] else None,
                **(msg.say("ask_phone", req_lang(request), name=msg.name_with_honorific(contractor["name"], req_lang(request)))
                   if not contractor["phone"] else {})}

    @app.post("/api/contractors/{cid}/phone")
    def contractor_phone(cid: int, body: PhoneIn, request: Request, worker=Depends(current_worker), conn=Depends(get_conn)):
        raw = body.phone.strip()
        phone = parse_phone(raw)
        if not phone:
            return JSONResponse({"code": "bad_phone", **msg.say("bad_phone", req_lang(request))}, status_code=400)
        c = ledger.set_phone(conn, worker["id"], cid, phone)
        if body.lang or not c.get("lang"):
            c = ledger.set_contractor_lang(conn, worker["id"], cid, body.lang or worker.get("lang") or req_lang(request))
        # share the newest entry that has not been sent yet
        det = ledger.contractor_detail(conn, c)
        pending = [v for v in det["entries"] if v["status"] == "not_sent"]
        share = _share(conn, request, worker, c, pending[-1]) if pending else None
        if len(pending) > 1:
            text = ledger.reminder_text(conn, worker, c, base_url(request))
            share = {"text": text, "wa": ledger.wa_link(c["phone"], text), "entry_ids": [v["id"] for v in pending]}
        return {"contractor": ledger.public_contractor(conn, c), "share": share}

    @app.post("/api/contractors/{cid}/lang")
    def contractor_lang(cid: int, body: LangIn, worker=Depends(current_worker), conn=Depends(get_conn)):
        c = ledger.set_contractor_lang(conn, worker["id"], cid, body.lang)
        return {"contractor": ledger.public_contractor(conn, c)}

    @app.get("/api/contractors/{cid}")
    def contractor_detail(cid: int, worker=Depends(current_worker), conn=Depends(get_conn)):
        c = ledger.get_contractor(conn, worker["id"], cid)
        return ledger.contractor_detail(conn, c)

    @app.get("/api/contractors/{cid}/reminder")
    def reminder(cid: int, request: Request, worker=Depends(current_worker), conn=Depends(get_conn)):
        c = ledger.get_contractor(conn, worker["id"], cid)
        text = ledger.reminder_text(conn, worker, c, base_url(request))
        if not text:
            raise ledger.LedgerError("nothing_pending", "Koi entry jawab ke intezaar mein nahi hai.")
        det = ledger.contractor_detail(conn, c)
        ids = [v["id"] for v in det["entries"] if v["status"] in ("sent", "no_reply", "not_sent")]
        return {"text": text, "wa": ledger.wa_link(c["phone"], text), "entry_ids": ids}

    @app.get("/api/entries/{eid}/share")
    def entry_share(eid: int, request: Request, worker=Depends(current_worker), conn=Depends(get_conn)):
        e = ledger.entry_for_worker(conn, worker["id"], eid)
        c = ledger.get_contractor(conn, worker["id"], e["contractor_id"])
        if not c["phone"]:
            return {"needs_phone": True, "contractor": ledger.public_contractor(conn, c),
                    **msg.say("ask_phone", req_lang(request), name=msg.name_with_honorific(c["name"], req_lang(request)))}
        return _share(conn, request, worker, c, ledger.view_entry(conn, e, c))

    class SharedIds(BaseModel):
        entry_ids: list[int] = Field(default_factory=list, max_length=50)

    @app.post("/api/shared")
    def mark_shared(body: SharedIds, worker=Depends(current_worker), conn=Depends(get_conn)):
        n = 0
        for eid in body.entry_ids:
            try:
                e = ledger.entry_for_worker(conn, worker["id"], eid)
            except ledger.LedgerError:
                continue
            ledger.add_share(conn, e["id"])
            n += 1
        return {"marked": n}

    @app.post("/api/entries/{eid}/correct")
    def correct(eid: int, body: Correction, request: Request, worker=Depends(current_worker), conn=Depends(get_conn)):
        new = ledger.correct_entry(conn, worker["id"], eid, body.draft or {}, body.client_id, today_ist())
        c = ledger.get_contractor(conn, worker["id"], new["contractor_id"])
        view = ledger.view_entry(conn, new, c)
        return {"entry": view, "share": _share(conn, request, worker, c, view, False) if c["phone"] else None,
                "needs_phone": not c["phone"]}

    @app.post("/api/entries/{eid}/cancel")
    def cancel(eid: int, body: Correction, worker=Depends(current_worker), conn=Depends(get_conn)):
        new = ledger.cancel_entry(conn, worker["id"], eid, body.client_id)
        return {"entry": ledger.view_entry(conn, new)}

    @app.post("/api/entries/{eid}/accept")
    def accept(eid: int, body: Correction, worker=Depends(current_worker), conn=Depends(get_conn)):
        new = ledger.accept_dispute(conn, worker["id"], eid, body.client_id, today_ist())
        return {"entry": ledger.view_entry(conn, new)}

    @app.get("/api/verify")
    def verify(worker=Depends(current_worker), conn=Depends(get_conn)):
        ok, bad = ledger.verify_chain(conn, worker["id"])
        return {"ok": ok, "broken_at": bad}

    # ------------------------------------------------------------ contractor API (no login, secret tokens)

    def _token(t: str):
        if not TOKEN_RE.match(t or ""):
            raise ledger.LedgerError("not_found", "Link galat hai.", 404)
        return t

    @app.get("/api/c/{token}")
    def contractor_view(token: str, request: Request, conn=Depends(get_conn)):
        limit("lookup", client_ip(request), 120, 60)
        e = ledger.entry_by_token(conn, _token(token))
        if not e:
            raise ledger.LedgerError("not_found", "Link galat hai ya purana hai.", 404)
        c = dict(conn.execute("SELECT * FROM contractors WHERE id = ?", (e["contractor_id"],)).fetchone())
        w = conn.execute("SELECT name, lang FROM workers WHERE id = ?", (e["worker_id"],)).fetchone()
        v = ledger.view_entry(conn, e, c)
        nxt = ledger.successor(conn, e["id"])
        original = None
        if e["corrects_id"]:
            o = conn.execute("SELECT * FROM entries WHERE id = ?", (e["corrects_id"],)).fetchone()
            if o:
                ov = ledger.view_entry(conn, dict(o), c)
                original = {k: ov[k] for k in ("date_label", "hours", "day_part", "wage", "advance", "amount", "responses")}
        for r in v["responses"]:
            r.pop("same_device", None)
        v.pop("token", None)
        return {"entry": v, "worker_name": w["name"], "contractor_name": c["name"],
                "lang": ledger.contractor_lang(c, dict(w)),
                "new_token": nxt["token"] if nxt and nxt["kind"] != "void" else None,
                "cancelled": bool(nxt and nxt["kind"] == "void"), "original": original,
                "payroll_token": ledger.payroll_token(conn, c["phone"]) if c["phone"] else None}

    @app.post("/api/c/{token}/respond")
    def contractor_respond(token: str, body: ContractorReply, request: Request, conn=Depends(get_conn)):
        limit("respond", client_ip(request), 30, 600)
        e = ledger.entry_by_token(conn, _token(token))
        if not e:
            raise ledger.LedgerError("not_found", "Link galat hai ya purana hai.", 404)
        r = ledger.add_response(conn, e, body.response, body.note, body.proposed, via="link",
                                same_device=same_device(request, conn, e["worker_id"]))
        return {"ok": True, "response": {"response": r["response"], "note": r["note"], "proposed": r["proposed"],
                                         "at": r["created_at"]}}

    @app.get("/api/payroll/{token}")
    def payroll(token: str, request: Request, week: str | None = None, conn=Depends(get_conn)):
        limit("lookup", client_ip(request), 120, 60)
        try:
            d = date.fromisoformat(week) if week else today_ist()
        except ValueError:
            d = today_ist()
        data = ledger.payroll_data(conn, _token(token), d)
        for w in data["workers"]:
            for e in w["entries"]:
                for r in e["responses"]:
                    r.pop("same_device", None)
        return data

    @app.post("/api/payroll/{token}/confirm")
    def payroll_confirm(token: str, body: WeekConfirm, request: Request, conn=Depends(get_conn)):
        limit("respond", client_ip(request), 30, 600)
        try:
            d = date.fromisoformat(body.week) if body.week else today_ist()
        except ValueError:
            d = today_ist()
        n = ledger.confirm_week(conn, _token(token), body.contractor_id, d,
                                same_device_fn=lambda wid: same_device(request, conn, wid))
        return {"confirmed": n}

    @app.get("/api/proof/{token}")
    def proof(token: str, request: Request, conn=Depends(get_conn)):
        limit("lookup", client_ip(request), 120, 60)
        return ledger.proof_data(conn, _token(token))

    # ------------------------------------------------------------ pages

    def page(name: str):
        return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})

    @app.get("/")
    def home():
        return page("index.html")

    @app.get("/c/{token}")
    def confirm_page(token: str):
        return page("confirm.html")

    @app.get("/payroll/{token}")
    def payroll_page(token: str):
        return page("payroll.html")

    @app.get("/p/{token}")
    def proof_page(token: str):
        return page("hisaab.html")

    @app.get("/sw.js")
    def service_worker():
        return FileResponse(STATIC / "sw.js", media_type="application/javascript",
                            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    @app.get("/manifest.webmanifest")
    def manifest():
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/healthz")
    def health():
        return {"ok": True}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
