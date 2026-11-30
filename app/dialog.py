"""The conversation: one spoken turn in, one spoken reply out.

It is a small state machine and it is deliberately *stateless on the server*: the
phone sends the current state with every turn and gets the next state back. That
keeps the server simple, survives app restarts mid-conversation, and makes every
path unit-testable without a browser.

Modes
  idle     - waiting for a fresh sentence
  collect  - asked for one missing field (awaiting = which one)
  check    - a value looked suspicious, asked "Aapne 5000 bola, sahi hai?"
  confirm  - read-back done, waiting for Haan / Nahi
  fix      - worker said Nahi, asked "Kya galat hai, naam ya paise?"

Golden rules
  - never guess money or names: missing -> ask for exactly that piece
  - suspicious values are confirmed twice (once on their own, once in the read-back)
  - on Nahi, only the wrong field is asked again; everything else is kept
"""
from contextvars import ContextVar
from copy import deepcopy
from datetime import date, timedelta

from . import messages as msg
from . import minwage
from .names import best_match, display_name
from .parser import ADVANCE_KW, CANCEL_KW, HOUR_UNITS, NO_KW, PAY_VERBS, WAGE_KW, Extraction, _NAME_STOP, _set
from .textnorm import canon, canon_tokens, tokens

MONEY = ("wage", "advance", "amount")

# language of the current turn; set by step()/fix_field() so every helper can speak it
_LANG: ContextVar[str] = ContextVar("dialog_lang", default=msg.DEFAULT_LANG)


def _say(key: str, **kw) -> dict:
    return msg.say(key, _LANG.get(), **kw)
QUERY_INTENTS = {"query_balance", "query_week", "query_all", "hisaab"}
PAYMENT_MAX = 100_000  # a single cash payment above 1 lakh gets a double check

_F_CONTRACTOR = _set("naam name contractor thekedar thekedaar malik seth aadmi banda peru perlu naav nav")
_F_HOURS = _set("ghante ghanta hour hours time samay pura poora aadha adha half full purna ardha aakho adadho "
                "sagam purti sara adha") | HOUR_UNITS
_F_DATE = _set("tarikh tareekh date din aaj kal parson day divas roju tedi dibos")
_F_WAGE = _set("paise paisa rupaye rupees amount money dabbulu dabulu taka rupayalu rupiya") | WAGE_KW
_INTENT_WORK = _set("kaam kam work kiya majduri mazdoori dihadi likhna likho")
_INTENT_PAY = _set("paisa paise payment mila mile diye diya") | PAY_VERBS
_ZERO = _set("zero shunya nahi nahin koi nil kuch jiro jhiro sunna none nothing ledu nathi nahiye nei kahi")

EXPECT = {"contractor": "name", "wage": "number", "advance": "number", "amount": "number",
          "hours": "hours", "date": "date", "intent": "intent"}


def new_state() -> dict:
    return {"mode": "idle", "intent": None, "draft": {}, "awaiting": None, "verified": [], "unverified": [],
            "tries": 0, "transcripts": [], "pending": None}


def _sanitize(state) -> dict:
    """State comes back from the phone, so never trust its shape."""
    base = new_state()
    if not isinstance(state, dict):
        return base
    for k in base:
        if k in state and isinstance(state[k], type(base[k]) if base[k] is not None else (str, dict, type(None))):
            base[k] = state[k]
    if base["mode"] not in ("idle", "collect", "check", "confirm", "fix"):
        base["mode"] = "idle"
    if base["intent"] not in (None, "log_work", "payment"):
        base["intent"] = None
    d = base["draft"] if isinstance(base["draft"], dict) else {}
    clean = {}
    for k in MONEY:
        v = d.get(k)
        clean[k] = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 10_000_000 else None
    h = d.get("hours")
    clean["hours"] = float(h) if isinstance(h, (int, float)) and not isinstance(h, bool) and 0 < h <= 24 else None
    clean["day_part"] = d.get("day_part") if d.get("day_part") in ("full", "half") else None
    for k in ("contractor", "site", "date"):
        v = d.get(k)
        clean[k] = v.strip()[:80] if isinstance(v, str) and v.strip() else None
    cid = d.get("contractor_id")
    clean["contractor_id"] = cid if isinstance(cid, int) and not isinstance(cid, bool) else None
    clean["is_new"] = bool(d.get("is_new"))
    base["draft"] = clean
    base["verified"] = [f for f in base["verified"] if isinstance(f, str)][:10]
    base["unverified"] = [f for f in base["unverified"] if isinstance(f, str)][:10]
    base["transcripts"] = [t for t in base["transcripts"] if isinstance(t, str)][-10:]
    base["tries"] = base["tries"] if isinstance(base["tries"], int) else 0
    return base


def _reply(state, action, text: dict, expect="any", **extra) -> dict:
    out = {"state": state, "action": action, "expect": expect, "draft": deepcopy(state.get("draft") or {}),
           "intent": state.get("intent"), **text}
    out.update(extra)
    return out


def _resolve_contractor(state, name: str, ctx):
    known = ctx.get("contractors", [])
    match, _ = best_match(name, known, threshold=0.8) if known else (None, 0)
    d = state["draft"]
    if match:
        d["contractor"], d["contractor_id"], d["is_new"] = match["name"], match["id"], False
    else:
        d["contractor"], d["contractor_id"], d["is_new"] = display_name(name) or name, None, True


def _name_from_answer(text: str) -> str | None:
    """When asked 'Kiski site pe?', a bare 'Verma' is the answer even without 'ji'."""
    words = [w for w in tokens(text) if w.isalpha() and canon(w) not in _NAME_STOP and len(w) > 1]
    if 1 <= len(words) <= 3:
        return display_name(" ".join(words))
    return None


def _first_number(ex: Extraction):
    return ex.numbers[0] if ex.numbers else None


def _field_from_text(text: str, intent: str | None) -> str | None:
    toks = set(canon_tokens(text))
    if toks & ADVANCE_KW:
        return "advance"
    if toks & _F_HOURS:
        return "hours"
    if toks & _F_DATE:
        return "date"
    if toks & _F_WAGE:
        return "amount" if intent == "payment" else "wage"
    if toks & _F_CONTRACTOR:
        return "contractor"
    return None


def _value_for(field: str, ex: Extraction, text: str, direct: bool):
    """Pull a value for one field out of this turn. direct=True means the worker is
    answering a question about exactly this field, so a bare number counts."""
    if field == "contractor":
        if ex.contractor:
            return ex.contractor
        return _name_from_answer(text) if direct else None
    if field == "date":
        return ex.date
    if field == "hours":
        if ex.hours:
            return ("hours", ex.hours)
        if ex.day_part:
            return ("day_part", ex.day_part)
        n = _first_number(ex)
        if direct and n is not None and 0 < n <= 24:
            return ("hours", float(n))
        return None
    if field in MONEY:
        v = getattr(ex, field)
        if v is not None:
            return v
        if field == "amount" and ex.wage is not None:
            return ex.wage
        n = _first_number(ex)
        if n is not None and (direct or len(ex.numbers) == 1):
            return n
        if field == "advance" and direct and set(canon_tokens(text)) & _ZERO:
            return 0
    return None


def _apply(state, field, value, ex: Extraction, ctx):
    d = state["draft"]
    if field == "contractor":
        _resolve_contractor(state, value, ctx)
    elif field == "hours":
        kind, v = value
        if kind == "hours":
            d["hours"], d["day_part"] = float(v), None
        else:
            d["hours"], d["day_part"] = None, v
    elif field == "date":
        d["date"] = value
    else:
        d[field] = int(value)
        # a value the worker just said himself is traceable, even if the model gave it first
        if field in state["unverified"] and int(value) in ex.numbers:
            state["unverified"].remove(field)
    if field in state["verified"]:
        state["verified"].remove(field)


def _same(d: dict, field: str, value) -> bool:
    if field == "hours":
        kind, v = value
        return d.get(kind) == v
    if field == "contractor":
        return (display_name(value) or value) == d.get("contractor")
    return d.get(field) == value


def _clear(state, field):
    d = state["draft"]
    if field == "hours":
        d["hours"], d["day_part"] = None, None
    elif field == "contractor":
        d["contractor"], d["contractor_id"], d["is_new"] = None, None, False
    else:
        d[field] = None
    if field in state["verified"]:
        state["verified"].remove(field)


def _ask(state, field) -> dict:
    state["mode"], state["awaiting"] = "collect", field
    intent = state["intent"]
    key = {"contractor": "ask_contractor_payment" if intent == "payment" else "ask_contractor_work",
           "wage": "ask_wage", "advance": "ask_advance", "amount": "ask_amount", "hours": "ask_hours",
           "date": "ask_date", "intent": "ask_intent"}[field]
    text = _say(key)
    if state["tries"] >= 2:
        text = msg.join(_say("try_typing"), text)
    return _reply(state, "ask", text, EXPECT[field], awaiting=field)


def _date_problem(iso: str | None, ctx) -> str | None:
    if not iso:
        return None
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return "future_date"
    today = ctx["today"]
    if d > today:
        return "future_date"
    if d < today - timedelta(days=ctx.get("max_backdate_days", 60)):
        return "too_old"
    return None


def _next(state, ctx) -> dict:
    d, intent, today = state["draft"], state["intent"], ctx["today"]
    d["date"] = d.get("date") or today.isoformat()
    problem = _date_problem(d["date"], ctx)
    if problem:
        d["date"] = None
        state["mode"], state["awaiting"] = "collect", "date"
        return _reply(state, "ask", _say(problem), "date", awaiting="date")

    required = ["contractor", "hours", "wage"] if intent == "log_work" else ["contractor", "amount"]
    for f in required:
        missing = (d.get("hours") is None and d.get("day_part") is None) if f == "hours" else d.get(f) in (None, "")
        if missing:
            return _ask(state, f)

    # same contractor, same day already written: probably said twice by mistake
    if intent == "log_work" and d.get("contractor_id") and "duplicate" not in state["verified"]:
        if d["date"] in ctx.get("work_dates", {}).get(d["contractor_id"], ()):
            state["mode"], state["awaiting"] = "check", "duplicate"
            return _reply(state, "check", _say("duplicate_day", name=msg.name_with_honorific(d["contractor"], _LANG.get()),
                                               day=msg.date_words(d["date"], today, _LANG.get())), "yes_no",
                          awaiting="duplicate")

    max_wage = ctx.get("max_wage", 3000)
    usual = ctx.get("usual_wage")
    checks = []
    for f in state["unverified"]:
        if d.get(f) and f in MONEY:
            checks.append(f)
    if intent == "log_work":
        if d.get("hours") and d["hours"] > ctx.get("max_hours", 16):
            checks.append("hours")
        w = d.get("wage") or 0
        if w > max_wage or (usual and w > 2 * usual):
            checks.append("wage")
        if (d.get("advance") or 0) > max(max_wage, w):
            checks.append("advance")
    elif (d.get("amount") or 0) > PAYMENT_MAX:
        checks.append("amount")
    for f in checks:
        if f not in state["verified"]:
            state["mode"], state["awaiting"] = "check", f
            text = (_say("suspicious_hours", hours=msg.hours_text(d["hours"])) if f == "hours"
                    else _say("suspicious_money", amount=msg.rupees(d[f])))
            return _reply(state, "check", text, "yes_no", awaiting=f)

    state["mode"], state["awaiting"], state["tries"] = "confirm", None, 0
    if intent == "log_work":
        text = msg.readback_work(d, today, d.get("is_new"), _LANG.get())
        # below the legal minimum wage: said once, when a new contractor's rate is first set, so the worker
        # knows before he settles into it. After that it is not repeated on every entry (the proof sheet
        # still marks every low day). The worker still decides: it is his record.
        floor = ctx.get("min_wage_paise", 0)
        short = minwage.shortfall_paise("work", d.get("hours"), d.get("day_part"), round((d.get("wage") or 0) * 100), floor)
        if short and d.get("is_new"):
            due = minwage.due_paise(d.get("hours"), d.get("day_part"), floor)
            text = msg.join(_say("below_min", min=msg.money(due), short=msg.money(short)), text)
    else:
        text = msg.readback_payment(d, today, d.get("is_new"), _LANG.get())
    return _reply(state, "confirm", text, "yes_no")


def _start(state, intent, ex: Extraction, ctx) -> dict:
    state["intent"] = intent
    d = state["draft"]
    if ex.contractor:
        _resolve_contractor(state, ex.contractor, ctx)
    d["site"] = ex.site
    d["date"] = ex.date
    if intent == "log_work":
        if ex.days_count and ex.days_count > 1:
            fresh = new_state()
            return _reply(fresh, "ask", _say("multi_day"), "any")
        d["hours"], d["day_part"] = ex.hours, (None if ex.hours else ex.day_part)
        d["wage"], d["advance"] = ex.wage, ex.advance
    else:
        d["amount"] = ex.amount if ex.amount is not None else None
    state["unverified"] = [f for f in ex.unverified if f in (("wage", "advance") if intent == "log_work" else ("amount",))]
    return _next(state, ctx)


def step(text: str, state, ctx: dict) -> dict:
    """ctx: today (date), contractors (list of {id,name,name_key}), usual_wage (rupees|None),
    max_wage, max_hours, extract (callable text -> Extraction)."""
    _LANG.set(msg.norm_lang(ctx.get("lang")))
    state = _sanitize(state)
    text = (text or "").strip()
    if not text:
        return _reply(state, "unclear", _say("unclear_audio"), EXPECT.get(state["awaiting"], "any")
                      if state["mode"] == "collect" else ("yes_no" if state["mode"] in ("check", "confirm") else "any"))
    state["transcripts"] = (state["transcripts"] + [text[:300]])[-10:]
    ex: Extraction = ctx["extract"](text)
    toks = set(canon_tokens(text))

    if ex.intent == "cancel" or (toks & CANCEL_KW and len(toks) <= 3 and not ex.numbers):
        return _reply(new_state(), "done", _say("cancelled"))

    mode = state["mode"]

    if mode == "idle":
        if ex.intent in QUERY_INTENTS:
            q = {"type": ex.intent, "contractor": ex.contractor, "week_offset": ex.week_offset}
            return _reply(new_state(), "hisaab" if ex.intent == "hisaab" else "query", {"say": "", "speak": ""}, query=q)
        if ex.intent in ("log_work", "payment"):
            return _start(state, ex.intent, ex, ctx)
        # something was said but not whether it is work or payment
        state["pending"] = ex.to_dict() if (ex.contractor or ex.numbers) else None
        state["tries"] += 1
        return _ask(state, "intent")

    if mode == "collect":
        field = state["awaiting"]
        if field == "intent":
            if toks & _INTENT_WORK or ex.intent == "log_work":
                intent = "log_work"
            elif toks & _INTENT_PAY or ex.intent == "payment":
                intent = "payment"
            else:
                state["tries"] += 1
                return _ask(state, "intent")
            pending = state.get("pending") or {}
            base = Extraction(**{k: v for k, v in pending.items() if k in Extraction.__dataclass_fields__}) if pending else ex
            # fields said in this answer win over the earlier sentence
            for f in ("contractor", "site", "date", "hours", "day_part", "wage", "advance", "amount"):
                if getattr(ex, f) is not None:
                    setattr(base, f, getattr(ex, f))
            if intent == "payment" and base.amount is None and len(base.numbers) == 1:
                base.amount = base.numbers[0]
            if intent == "log_work" and base.wage is None and len([n for n in base.numbers if n >= 50]) == 1:
                base.wage = [n for n in base.numbers if n >= 50][0]
            state["pending"] = None
            state["draft"] = _sanitize({})["draft"]
            return _start(state, intent, base, ctx)
        value = _value_for(field, ex, text, direct=True)
        if value is None:
            state["tries"] += 1
            return _ask(state, field)
        state["tries"] = 0
        _apply(state, field, value, ex, ctx)
        return _next(state, ctx)

    if mode == "check":
        field = state["awaiting"]
        if field == "duplicate":
            if ex.yes_no == "yes":
                state["verified"].append("duplicate")
                return _next(state, ctx)
            if ex.yes_no == "no":
                return _reply(new_state(), "done", _say("cancelled"))
            return _reply(state, "check", _say("ask_yes_no"), "yes_no", awaiting=field)
        new_value = _value_for(field, ex, text, direct=False) if field != "hours" else (
            ("hours", ex.hours) if ex.hours else None)
        current = state["draft"].get(field)
        if new_value is not None and (new_value[1] if field == "hours" else new_value) != current:
            _apply(state, field, new_value, ex, ctx)
            return _next(state, ctx)
        if ex.yes_no == "yes":
            state["verified"].append(field)
            if field in state["unverified"]:
                state["unverified"].remove(field)
            return _next(state, ctx)
        if ex.yes_no == "no":
            _clear(state, field)
            if field in state["unverified"]:
                state["unverified"].remove(field)
            return _ask(state, field)
        return _reply(state, "check", _say("ask_yes_no"), "yes_no", awaiting=field)

    if mode == "confirm":
        field = _field_from_text(text, state["intent"])
        if field:
            value = _value_for(field, ex, text, direct=False)
            if value is not None and not _same(state["draft"], field, value):
                _apply(state, field, value, ex, ctx)
                return _next(state, ctx)
        if ex.yes_no == "yes" and not (toks & NO_KW):
            # re-check before saving: the state came from the phone and may be incomplete
            check = _next(deepcopy(state), ctx)
            if check["action"] != "confirm":
                return check
            draft = deepcopy(state["draft"])
            out = _reply(new_state(), "save", _say("saved"), "any", intent=state["intent"])
            out["draft"] = draft
            out["transcripts"] = state["transcripts"]
            return out
        if ex.yes_no == "no":
            if field:
                _clear(state, field)
                return _ask(state, field)
            state["mode"], state["tries"] = "fix", 0
            return _reply(state, "ask", _say("ask_which_field"), "field")
        return _reply(state, "confirm", _say("ask_yes_no"), "yes_no")

    if mode == "fix":
        field = _field_from_text(text, state["intent"])
        if not field and ex.contractor:
            field = "contractor"
        if field:
            value = _value_for(field, ex, text, direct=False)
            if value is not None and not (field == "contractor" and canon(value) in _F_CONTRACTOR):
                _apply(state, field, value, ex, ctx)
                return _next(state, ctx)
            _clear(state, field)
            return _ask(state, field)
        if ex.yes_no == "yes" and not (toks & NO_KW):
            return _next(state, ctx)
        state["tries"] += 1
        text_out = _say("ask_which_field")
        if state["tries"] >= 2:
            text_out = msg.join(_say("try_typing"), text_out)
        return _reply(state, "ask", text_out, "field")

    return _reply(new_state(), "ask", _say("ask_intent"), "intent")


def fix_field(state, field: str, lang: str = msg.DEFAULT_LANG) -> dict:
    """Tapping a field on the read-back card: same as saying 'naam galat hai'."""
    _LANG.set(msg.norm_lang(lang))
    state = _sanitize(state)
    if field not in ("contractor", "wage", "advance", "amount", "hours", "date") or state["mode"] not in ("confirm", "fix", "check"):
        return _reply(state, "ask", _say("ask_which_field"), "field")
    _clear(state, field)
    state["tries"] = 0
    return _ask(state, field)

