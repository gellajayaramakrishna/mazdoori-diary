"""Rule-based understanding of one spoken sentence.

This is the offline/fallback brain: regex + keyword lists, no network. It is also used
to cross-check the language model, because every rupee amount the model returns must
be a number this parser can actually find in what the worker said.

Output is an `Extraction`. Fields stay None when they were not said - nothing is
guessed. The dialog layer then asks only for what is missing.
"""
from dataclasses import dataclass, field, asdict
from datetime import date, timedelta

from .names import HONORIFICS, best_match, display_name, name_key
from .numbers import CURRENCY, NumSpan, find_numbers, split_glued
from .textnorm import canon, canon_set, canon_tokens, tokens
from .translit import has_indic


def _set(words: str) -> set[str]:
    return canon_set(words.split())


HOUR_UNITS = _set("ghante ghanta ghanton gante ganta ghante hour hours hr hrs tas taas gantalu gantala ghonta ghanta kalak kalako")
DAY_UNITS = _set("din dino day days divas dibas dibos roju rojulu")
AGO = _set("pehle pahle pahile pehele ago purana")
ADVANCE_KW = _set("advance adwans advans edavans edvans edvance adv udhar udhaar peshgi agrim upad upaad uchal uchhal "
                  "advhans adavhans edabhans edbhans adbhans advanse")
WAGE_KW = _set("tay tai tey thay fix fixed rate rozi roj rozana majduri mazdoori mazduri majdoori dihadi dehadi "
               "diyadi pagar pagaar kooli kuli wage wages salary hajri haziri rojgar rojandari agreed agreement "
               "majuri mojuri jeetham tharale tharle tharla tharavle nakki nakkhi fix")
FILLERS = _set("hua hue hui tha the thi mila mile mili hai hain ka ke ki mein me main rupaye rupees rs rupay rupiya "
               "rupaiya paise paisa diya diye aur or bhi to toh se ko liya liye milega milenge dene dena")
WORK_KW = _set("kaam kam kiya kiye kari karya karyu kelo kela kel kaj korechi pani chesanu shift duty labour work "
               "worked dihadi dehadi majduri mazdoori ghante ghanta ghanton tay tai chesa chesanu chesaanu kaaj kaj "
               "korechi korlam kela kelay karyu karyun")
PAY_VERBS = _set("diye diya die dia de dila dile diley dilo diyeche aapya apya aapi icharu ichharu ichadu mile mila "
                 "mil payment paid pay gave given received chukaya chukta bhugtan jama ichcharu icharu ichchaaru "
                 "dilet dila diyechhen diyechen aapya aapyaa")
QUESTION_KW = _set("kitna kitne kitni kaun kon kis kya kab how much many total kiti kitlu entha koto evaru ekkada "
                    "enni enta kiti kona ketla ketli kon kader koto kara who whom")
BALANCE_KW = _set("baaki baki bacha bache bakaya dena lena udhari pending due dues hisaab hisab balance owe owes "
                   "baakee bakki raavaali ravali yene lena levana pabo")
WEEK_KW = _set("hafte hafta hafton week saptah aathvada athvada athavdyat aathvadyat varam vaaram athvadiye adhvadiye saptahe")
LAST_KW = _set("pichhle pichle pichhla pichla last gata gaya magchya machhya")
ALL_KW = _set("sab sabka sabhi saare sare kaun kon kis who everyone all evaru konakade kone kader")
HISAAB_KW = _set("hisaab hisab hishab report parchi proof print pdf slip statement account lekka lekkalu hishob hisaab")
SEND_KW = _set("bhejo bhej dikhao dikha nikalo nikal banao bana chahiye send show pampu pampandi pathva pathav mokal mokalo pathao dekhao")
CANCEL_KW = _set("rehne chhodo chodo cancel band ruko mat")
FULL_DAY = [("pura", "din"), ("pure", "din"), ("poora", "din"), ("full", "day"), ("din", "bhar"), ("ek", "din"),
            ("puro", "divas"), ("pura", "divas"), ("full", "din"), ("purn", "divas"), ("purna", "divas"),
            ("purti", "roju"), ("puurti", "roju"), ("roju", "anta"), ("akho", "divas"), ("aakho", "divas"),
            ("sara", "din"), ("saara", "din"), ("whole", "day")]
FULL_DAY_SINGLE = _set("dinbhar fullday")
HALF_DAY = [("aadha", "din"), ("adha", "din"), ("aadhe", "din"), ("half", "day"), ("half", "din"), ("adha", "divas"),
            ("ardha", "divas"), ("sagam", "roju"), ("adadho", "divas"), ("adadhu", "divas"), ("aadhaa", "din")]
HALF_DAY_SINGLE = _set("halfday aadha adha half")

YES_KW = _set("haan han ha haa haanji hanji ji sahi theek thik thike bilkul ok okay yes yess yeah correct hau ho hoy "
              "barobar avunu avnu sare sari saraina hyan hya hyaan accha acha right saachu sachu sathik thik")
NO_KW = _set("nahi nahin nai na no galat nako nathi kaadu kadu ledu wrong naa mat tappu chuk chuuk khotu khotun bhul "
             "nahiye nei")

TODAY_KW = _set("aaj aj aaje today ivala ivaala iroju eeroju")
YESTERDAY_KW = _set("kal kaal gaikale gaikal gaiykale yesterday ninna gotokal gatakal gatokal kalke")
DAY_BEFORE_KW = _set("parson parso parason parsun parva parvaa monna paramdivase paramdivas porshu parshu")
WEEKDAYS = {
    0: _set("somvar somvaar monday som"), 1: _set("mangalvar mangal tuesday"), 2: _set("budhvar budh wednesday"),
    3: _set("guruvar brihaspativar veervar thursday"), 4: _set("shukravar shukra friday jumma"),
    5: _set("shanivar shani saturday"), 6: _set("ravivar itvaar itwar sunday"),
}
TARIKH = _set("tarikh tareekh tarik date")

_HON = canon_set(HONORIFICS)
_PARTICLES_AFTER_NAME = _set("ki ke ka ne se ko s")
_NAME_STOP = (
    _set("aaj kal parson maine main mai mein mera meri mujhe hum hamne humne unki unke unka uski uske is us ye yeh "
         "vo woh site pe par ka ki ke ko ne se kaam kiya hua tha thi the hai aur or to toh bhi din ghante rupaye rs "
         "advance tay mila mile diye diya sahi haan nahi kitna kitne kaun baaki hisaab bhejo liye yahan paas ghar wala "
         "wali vale a an of at for and i me my today yesterday sabka sab aapka apna kis kya jo abhi pura aadha half "
         "full day building ghar makaan khet farm kothi plot dukaan shop godown project kaam par "
         "i worked work at the on in we my got me today hours site paid gave rupees ee naa nenu mi mee "
         "tumhi aamhi hu tame ami apni aaji s lo loo ku ki ni nu daggara dagara purn purna purti sara ardha "
         "adadho akho sagam whole")
    | HOUR_UNITS | DAY_UNITS | ADVANCE_KW | WAGE_KW | FILLERS | WORK_KW | PAY_VERBS | QUESTION_KW | BALANCE_KW
    | WEEK_KW | HISAAB_KW | SEND_KW | YES_KW | NO_KW | AGO | TARIKH | LAST_KW | CANCEL_KW | TODAY_KW | YESTERDAY_KW | DAY_BEFORE_KW | CURRENCY | _HON
    | set().union(*WEEKDAYS.values())
)
_SITE_WORDS = _set("site saait sait saitlo saitulo saitavar saitvar saite saitmadhye building kothi plot project khet farm godown")


@dataclass
class Extraction:
    intent: str | None = None  # log_work | payment | query_balance | query_week | query_all | hisaab | yes | no | cancel
    contractor: str | None = None  # Roman display name, honorifics stripped
    site: str | None = None
    date: str | None = None  # ISO date
    hours: float | None = None
    day_part: str | None = None  # full | half
    days_count: float | None = None
    wage: int | None = None  # rupees
    advance: int | None = None
    amount: int | None = None
    yes_no: str | None = None  # yes | no
    week_offset: int = 0  # 0 this week, -1 last week
    numbers: list = field(default_factory=list)  # every number heard, for cross-checking
    unverified: list = field(default_factory=list)  # money fields we could not trace back to the transcript
    source: str = "rules"

    def to_dict(self):
        return asdict(self)


def _has_pair(toks: list[str], pairs) -> bool:
    cp = [(canon(a), canon(b)) for a, b in pairs]
    return any((toks[i], toks[i + 1]) in cp for i in range(len(toks) - 1))


def detect_yes_no(text: str) -> str | None:
    toks = canon_tokens(text)
    if any(t in NO_KW for t in toks):
        return "no"
    # "ji" alone means yes, but inside "Sharma ji ..." it is just respect
    yes_words = YES_KW if all(t in YES_KW for t in toks) else YES_KW - {"ji"}
    if any(t in yes_words for t in toks):
        return "yes"
    return None


def detect_cancel(text: str) -> bool:
    toks = canon_tokens(text)
    if "rehne" in toks or canon("rehne") in toks:
        return True
    return any(t in CANCEL_KW for t in toks) and not any(t in WORK_KW or t in PAY_VERBS for t in toks)


def parse_date(toks: list[str], today: date) -> tuple[str | None, set[int]]:
    """Returns (iso date or None, token indices used). 'kal' always means yesterday here:
    a worker logs work already done, never future work."""
    used: set[int] = set()
    for i in range(len(toks) - 2):
        if (toks[i], toks[i + 1], toks[i + 2]) == ("day", "before", "yesterday"):
            return (today - timedelta(days=2)).isoformat(), {i, i + 1, i + 2}
    for i, t in enumerate(toks):
        if t in DAY_BEFORE_KW:
            return (today - timedelta(days=2)).isoformat(), {i}
    for i, t in enumerate(toks):
        if t in YESTERDAY_KW:
            return (today - timedelta(days=1)).isoformat(), {i}
    # "3 din pehle"
    for s in find_numbers(toks):
        nxt = toks[s.end + 1] if s.end + 1 < len(toks) else None
        nxt2 = toks[s.end + 2] if s.end + 2 < len(toks) else None
        if nxt in DAY_UNITS and nxt2 in AGO:
            return (today - timedelta(days=int(s.value))).isoformat(), set(range(s.start, s.end + 3))
        if nxt in TARIKH and 1 <= s.value <= 31:
            day = int(s.value)
            y, m = today.year, today.month
            for _ in range(2):
                try:
                    d = date(y, m, day)
                except ValueError:
                    d = None
                if d and d <= today:
                    return d.isoformat(), set(range(s.start, s.end + 2))
                m -= 1
                if m == 0:
                    y, m = y - 1, 12
            return None, set(range(s.start, s.end + 2))
    for i, t in enumerate(toks):
        for wd, words in WEEKDAYS.items():
            if t in words:
                back = (today.weekday() - wd) % 7
                if back == 0 and i > 0 and toks[i - 1] in LAST_KW:
                    back = 7
                return (today - timedelta(days=back)).isoformat(), {i}
    for i, t in enumerate(toks):
        if t in TODAY_KW:
            return today.isoformat(), {i}
    return None, used


def _scan(toks, idx, step, keywords: set[str]):
    """Walk from idx in direction step, skipping filler words. Returns (meaningful_dist, raw_dist) of
    the first keyword found within 2 meaningful tokens, else None."""
    meaningful = 0
    j = idx + step
    while 0 <= j < len(toks):
        t = toks[j]
        if t[0].isdigit():
            return None
        if t in keywords:
            return meaningful + 1, abs(j - idx)
        if t not in FILLERS:
            meaningful += 1
            if meaningful >= 2:
                return None
        j += step
    return None


def assign_numbers(toks: list[str], spans: list[NumSpan], skip: set[int]):
    """Decide which number is hours / days / wage / advance using nearby keywords.
    Each keyword occurrence can only explain one number."""
    out = {"hours": None, "days": None, "wage": None, "advance": None}
    free: list[NumSpan] = []
    candidates = []
    for s in spans:
        if s.start in skip:
            continue
        nxt = toks[s.end + 1] if s.end + 1 < len(toks) else None
        if nxt in HOUR_UNITS:
            if out["hours"] is None:
                out["hours"] = s.value
            continue
        if nxt in DAY_UNITS:
            if out["days"] is None:
                out["days"] = s.value
            continue
        found = False
        for fld, kws in (("advance", ADVANCE_KW), ("wage", WAGE_KW)):
            for step, pref in ((1, 0), (-1, 1)):
                hit = _scan(toks, s.end if step == 1 else s.start, step, kws)
                if hit:
                    candidates.append((hit[0], hit[1], pref, fld, s))
                    found = True
        if not found:
            free.append(s)
    taken_fields: set[str] = set()
    taken_spans: set[int] = set()
    for _, _, _, fld, s in sorted(candidates, key=lambda c: (c[0], c[1], c[2])):
        if fld in taken_fields or id(s) in taken_spans:
            continue
        out[fld] = s.value
        taken_fields.add(fld)
        taken_spans.add(id(s))
    for _, _, _, fld, s in candidates:
        if id(s) not in taken_spans and s not in free:
            free.append(s)
    return out, free


def find_contractor(raw: list[str], toks: list[str], known: list[dict]) -> str | None:
    # 1) word before an honorific: "Sharma ji", "Verma sahab", or glued "Sharmaji"
    for i, t in enumerate(toks):
        if t in _HON and i > 0:
            j = i - 1
            if toks[j] not in _NAME_STOP and toks[j].isalpha():
                # two-word name only when it is a contractor we already know ("Rakesh Sharma ji")
                if j - 1 >= 0 and known and toks[j - 1] not in _NAME_STOP and toks[j - 1].isalpha():
                    m, _ = best_match(f"{raw[j - 1]} {raw[j]}", known, threshold=0.95)
                    if m:
                        return m["name"]
                single, _ = best_match(raw[j], known, threshold=0.85) if known else (None, 0)
                return single["name"] if single else display_name(raw[j])
    for i, t in enumerate(toks):
        lw = raw[i].lower()
        for suf in ("ji", "jee", "bhai", "sahab", "saheb", "seth"):
            if lw.endswith(suf) and len(lw) - len(suf) >= 3 and canon(lw[: -len(suf)]) not in _NAME_STOP:
                single, _ = best_match(raw[i], known, threshold=0.85) if known else (None, 0)
                return single["name"] if single else display_name(raw[i])
    # 2) a known contractor mentioned anywhere (single word or two-word name)
    if known:
        for n in (2, 1):
            for i in range(len(raw) - n + 1):
                chunk = " ".join(raw[i:i + n])
                if any(canon(w) in _NAME_STOP for w in raw[i:i + n]):
                    continue
                m, score = best_match(chunk, known, threshold=0.85)
                if m:
                    return m["name"]
    # 3) word before an English payment verb: "Sharma paid me 1500"
    for i, t in enumerate(toks[:-1]):
        if toks[i + 1] in _set("paid gave") and t not in _NAME_STOP and t.isalpha() and len(t) > 2:
            single, _ = best_match(raw[i], known, threshold=0.85) if known else (None, 0)
            return single["name"] if single else display_name(raw[i])
    # 4) word before "ki site", "ke yahan", "ne", "se", "ka"
    for i, t in enumerate(toks[:-1]):
        if toks[i + 1] in _PARTICLES_AFTER_NAME and t not in _NAME_STOP and t.isalpha() and len(t) > 2:
            nxt2 = toks[i + 2] if i + 2 < len(toks) else ""
            if toks[i + 1] in ("ki", "ke") and nxt2 not in _SITE_WORDS | _set("yahan paas ghar liye kaam"):
                continue
            single, _ = best_match(raw[i], known, threshold=0.85) if known else (None, 0)
            return single["name"] if single else display_name(raw[i])
    return None


def find_site(raw: list[str], toks: list[str], contractor: str | None) -> str | None:
    ckey = name_key(contractor) if contractor else None
    for i, t in enumerate(toks):
        if t not in _SITE_WORDS:
            continue
        # "Baner wali site", "Baner site"
        j = i - 1
        if j >= 0 and toks[j] in _set("wali vali wala vale"):
            j -= 1
        if j >= 0 and toks[j] not in _NAME_STOP and toks[j].isalpha() and name_key(raw[j]) != ckey:
            return display_name(raw[j])
        # "site Baner pe" (only with a place word after it, so "site, pura din" is not a site name)
        k = i + 1
        if (k + 1 < len(toks) and toks[k + 1] in _set("pe par mein me main") and toks[k] not in _NAME_STOP
                and toks[k].isalpha() and name_key(raw[k]) != ckey):
            return display_name(raw[k])
    return None


def detect_intent(toks: list[str], has_contractor: bool, spans) -> tuple[str | None, int]:
    s = set(toks)
    week_offset = -1 if s & LAST_KW and s & WEEK_KW else 0
    if s & HISAAB_KW and (s & SEND_KW or len(toks) <= 3):
        return "hisaab", week_offset
    is_question = bool(s & QUESTION_KW)
    if is_question or (s & BALANCE_KW and not spans):
        if s & WEEK_KW or (s & DAY_UNITS and not has_contractor and not s & BALANCE_KW):
            return "query_week", week_offset
        if s & BALANCE_KW or s & PAY_VERBS:
            if has_contractor and not (s & ALL_KW - _set("kis kaun kon")):
                return "query_balance", week_offset
            return "query_all", week_offset
        if has_contractor:
            return "query_balance", week_offset
    if s & (WORK_KW | HOUR_UNITS | WAGE_KW) or _has_pair(toks, FULL_DAY + HALF_DAY):
        return "log_work", week_offset
    if s & PAY_VERBS and spans:
        return "payment", week_offset
    return None, week_offset


def parse(text: str, known: list[dict] | None = None, today: date | None = None) -> Extraction:
    from .timeutil import today_ist

    today = today or today_ist()
    known = known or []
    raw = split_glued(tokens(text))
    toks = [canon(t) if not t[0].isdigit() else t for t in raw]
    if has_indic(text):
        # names from Devanagari come out as "sharmaa"; people write "Sharma"
        raw = [t.replace("aa", "a").replace("ii", "i").replace("uu", "u") for t in raw]
    ex = Extraction()
    if not toks:
        return ex

    ex.yes_no = detect_yes_no(text)
    if detect_cancel(text):
        ex.intent = "cancel"

    iso, date_used = parse_date(toks, today)
    ex.date = iso
    spans = [s for s in find_numbers(toks) if s.start not in date_used]
    ex.numbers = [int(round(s.value)) for s in spans]

    ex.contractor = find_contractor(raw, toks, known)
    ex.site = find_site(raw, toks, ex.contractor)

    if ex.intent != "cancel":
        ex.intent, ex.week_offset = detect_intent(toks, bool(ex.contractor), spans)

    if _has_pair(toks, HALF_DAY) or (set(toks) & HALF_DAY_SINGLE and not set(toks) & HOUR_UNITS):
        ex.day_part = "half"
    elif _has_pair(toks, FULL_DAY) or set(toks) & FULL_DAY_SINGLE:
        ex.day_part = "full"

    assigned, free = assign_numbers(toks, spans, date_used)
    ex.hours = assigned["hours"]
    if assigned["days"] is not None:
        if assigned["days"] == 1:
            ex.day_part = ex.day_part or "full"
        else:
            ex.days_count = assigned["days"]
    money_free = [s for s in free if s.has_currency or s.value >= 50]

    if ex.intent == "payment":
        candidates = [s for s in spans if s.start not in date_used and toks[min(s.end + 1, len(toks) - 1)] not in HOUR_UNITS | DAY_UNITS]
        amounts = [s for s in candidates if s.has_currency or s.value >= 10]
        if len(amounts) == 1:
            ex.amount = int(round(amounts[0].value))
    else:
        if assigned["wage"] is not None:
            ex.wage = int(round(assigned["wage"]))
        if assigned["advance"] is not None:
            ex.advance = int(round(assigned["advance"]))
        # one leftover money-like number in a work sentence is the agreed wage ("pura din, 600 rupaye")
        if ex.intent == "log_work" and ex.wage is None and len(money_free) == 1:
            ex.wage = int(round(money_free[0].value))
    # "advance nahi mila" / "koi advance nahi" -> explicitly zero
    if ex.advance is None and set(toks) & ADVANCE_KW and set(toks) & _set("nahi nahin koi zero nil"):
        ex.advance = 0
    return ex
