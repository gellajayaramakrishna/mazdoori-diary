"""Combine the language model with the rule parser, and keep the model honest.

Why both? The model handles messy code-mixed speech far better; the rules never go
down and never invent anything. We merge them with three safety rules:

1. Money must be traceable: a rupee amount from the model that is not among the
   numbers the rule parser heard is marked "unverified", and the dialog makes the
   worker confirm it out loud before read-back.
2. Names must be traceable: a contractor name from the model must resemble a word
   actually in the sentence, otherwise it is dropped and the worker is asked.
3. Dates come from the rule parser's calendar logic (the model only gives a word
   like "yesterday"), so "kal" can never become a future date.
"""
from datetime import date, timedelta

from . import llm
from .names import display_name, name_key, similarity
from .parser import Extraction, parse
from .textnorm import tokens

INTENTS = {"log_work", "payment", "query_balance", "query_week", "query_all", "hisaab"}
_EN_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _int_or_none(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(str(v).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None
    if f < 0 or f > 10_000_000:
        return None
    return int(round(f))


def _float_or_none(v, hi=24.0):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if 0 < f <= hi * 4 else None


def _name_in_text(name: str, text: str) -> bool:
    key = name_key(name)
    if not key:
        return False
    words = tokens(text)
    chunks = words + [f"{a} {b}" for a, b in zip(words, words[1:])]
    return any(similarity(key, name_key(c)) >= 0.75 for c in chunks)


def _llm_date(word, today: date):
    if not word or not isinstance(word, str):
        return None
    w = word.strip().lower()
    if w == "today":
        return today.isoformat()
    if w == "yesterday":
        return (today - timedelta(days=1)).isoformat()
    if w == "day_before_yesterday":
        return (today - timedelta(days=2)).isoformat()
    if w.endswith("_days_ago"):
        try:
            n = int(w.split("_")[0])
            if 0 <= n <= 60:
                return (today - timedelta(days=n)).isoformat()
        except ValueError:
            return None
    if w in _EN_WEEKDAYS:
        back = (today.weekday() - _EN_WEEKDAYS.index(w)) % 7
        return (today - timedelta(days=back)).isoformat()
    return None


def merge(rules: Extraction, data: dict | None, text: str, known: list[dict], today: date) -> Extraction:
    if not data:
        return rules
    ex = Extraction(**{k: v for k, v in rules.to_dict().items()})
    ex.source = "llm+rules"
    heard = set(rules.numbers)

    intent = data.get("intent")
    if intent in INTENTS and rules.intent != "cancel":
        ex.intent = intent

    name = data.get("contractor")
    if isinstance(name, str) and name.strip():
        clean = display_name(name)
        if clean and _name_in_text(clean, text):
            # prefer the stored spelling of a known contractor
            best = max(known, key=lambda c: similarity(name_key(clean), c["name_key"]), default=None)
            if best and similarity(name_key(clean), best["name_key"]) >= 0.85:
                clean = best["name"]
            ex.contractor = clean

    site = data.get("site")
    if isinstance(site, str) and site.strip() and not ex.site and _name_in_text(site, text):
        ex.site = display_name(site)

    if ex.date is None:
        ex.date = _llm_date(data.get("date_word"), today)

    hours = _float_or_none(data.get("hours"))
    if hours is not None:
        ex.hours = hours
    if data.get("day_part") in ("full", "half"):
        ex.day_part = data["day_part"]
    days = _float_or_none(data.get("days_count"), hi=31)
    if days and days > 1:
        ex.days_count = days
    if data.get("week") == "last":
        ex.week_offset = -1

    unverified = []
    for fld in ("wage", "advance", "amount"):
        v = _int_or_none(data.get(fld))
        if v is None:
            continue
        rule_v = getattr(rules, fld)
        if v == 0 and fld == "advance":
            ex.advance = 0 if rule_v in (None, 0) else rule_v
            continue
        ex_val = v
        if v not in heard or (rule_v is not None and rule_v != v):
            unverified.append(fld)
        setattr(ex, fld, ex_val)
    # a question that names one contractor is about that contractor, whatever label the model chose
    # ("Sharma ji ka kitna baaki hai?" must not read out everyone's dues)
    if ex.intent == "query_all" and (ex.contractor or rules.contractor):
        ex.intent, ex.contractor = "query_balance", ex.contractor or rules.contractor
    # in a payment sentence, an advance/wage reading from the model is the paid amount
    if ex.intent == "payment" and ex.amount is None and rules.amount is not None:
        ex.amount = rules.amount
    ex.unverified = unverified
    return ex


def extract(text: str, known: list[dict], today: date, use_llm: bool = True) -> Extraction:
    rules = parse(text, known, today)
    if rules.intent == "cancel" or not use_llm:
        return rules
    data = llm.extract(text, [c["name"] for c in known])
    return merge(rules, data, text, known, today)
