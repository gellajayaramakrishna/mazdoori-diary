"""Spoken-number parser for Hindi / Hinglish / English (+ a few regional words).

Handles: digits ("500", "1,500", "₹500", "5k"), Hindi words 1-99 ("pachpan" = 55),
multipliers ("paanch sau", "do hazaar paanch sau", "dedh lakh"), and the fraction
words that Indians use for money all the time:
    dhai sau = 250, dedh hazaar = 1500, sawa sau = 125,
    saadhe teen sau = 350, paune do sau = 175.

The parser returns spans (value + token positions) so the field parser can look at
neighbouring words ("500 tay", "200 advance") to decide what each number means.
"""
from dataclasses import dataclass

from .textnorm import canon, canon_tokens

_HINDI_1_99 = {
    1: "ek", 2: "do", 3: "teen tin", 4: "char chaar", 5: "paanch panch panc", 6: "chhe chhah che chah chhai chha",
    7: "saat sat", 8: "aath ath", 9: "nau", 10: "das dus",
    11: "gyarah gyara igyara", 12: "barah bara", 13: "terah tera", 14: "chaudah chauda chodah", 15: "pandrah pandra",
    16: "solah sola", 17: "satrah satra", 18: "atharah athara attharah", 19: "unnis unees", 20: "bees bis",
    21: "ikkis ikis", 22: "bais baees", 23: "teis tees_", 24: "chaubis chobis", 25: "pachchis pachis pachees",
    26: "chhabbis chabbis", 27: "sattais satais", 28: "athais atthais attais", 29: "untis unatis", 30: "tees tis",
    31: "ikattis iktis", 32: "battis", 33: "taintis tetis", 34: "chauntis chontis", 35: "paintis pentis",
    36: "chhattis chattis", 37: "saintis sentis", 38: "adtis artis aratis", 39: "untalis", 40: "chalis chaalis",
    41: "iktalis", 42: "bayalis", 43: "taitalis tetalis", 44: "chavalis chauvalis chawalis", 45: "paintalis pentalis",
    46: "chhiyalis", 47: "saintalis sentalis", 48: "adtalis artalis", 49: "unchas", 50: "pachas pachaas",
    51: "ikyavan ikkyavan", 52: "bavan baavan", 53: "tirpan tirepan", 54: "chauvan chouvan", 55: "pachpan",
    56: "chhappan chappan", 57: "sattavan", 58: "atthavan athavan", 59: "unsath", 60: "saath",
    61: "iksath", 62: "basath", 63: "tirsath tresath", 64: "chausath chosath", 65: "painsath pensath",
    66: "chhiyasath", 67: "sadsath sarsath", 68: "adsath arsath", 69: "unhattar", 70: "sattar",
    71: "ikhattar", 72: "bahattar", 73: "tihattar", 74: "chauhattar", 75: "pachhattar pachattar",
    76: "chhihattar", 77: "satattar sathattar", 78: "athattar", 79: "unasi unnasi", 80: "assi",
    81: "ikyasi", 82: "bayasi", 83: "tirasi", 84: "chaurasi", 85: "pachasi",
    86: "chhiyasi", 87: "sattasi", 88: "athasi atthasi", 89: "navasi nawasi", 90: "nabbe nabe",
    91: "ikyanve", 92: "banve", 93: "tiranve", 94: "chauranve", 95: "pachanve",
    96: "chhiyanve", 97: "sattanve", 98: "atthanve", 99: "ninyanve ninanve",
}
_ENGLISH = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine",
    10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen", 16: "sixteen",
    17: "seventeen", 18: "eighteen", 19: "nineteen", 20: "twenty", 30: "thirty", 40: "forty fourty",
    50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety",
}
# A few unambiguous regional words (Marathi, Telugu, Bengali, Gujarati)
_REGIONAL = {
    # Telugu
    1: "okati", 2: "rendu", 3: "moodu mudu", 4: "naalugu nalugu", 5: "aidu", 6: "aaru", 7: "edu", 8: "enimidi",
    9: "tommidi", 10: "padi", 20: "iravai", 30: "muppai", 40: "nalabhai nalabai", 50: "yabhai yabai",
    60: "aravai", 70: "debbai", 80: "enabhai enabai", 90: "tombhai tombai",
    # Marathi (most words are shared with Hindi)
    # 2 "don" is ambiguous in English, handled below
    # 5 paach, 6 saha, 10 daha, 20 vees, 50 pannas, 80 ainshi, 90 navvad
    # Gujarati: 3 tran, 9 nav, 20 vees, 30 trees, 40 chaalees, 70 sitter, 90 nevu
    # Bengali: 2 dui, 6 chhoy, 9 noy, 10 dosh, 20 kuri, 30 tirish, 40 chollish, 50 ponchash, 60 shat,
    #          70 sottor, 80 ashi, 90 nobboi
}
_REGIONAL_EXTRA = {
    2: "dui don", 3: "tran", 5: "paach panch", 6: "saha chhoy", 9: "nav noy", 10: "daha dosh",
    20: "vees kuri", 30: "trees tirish", 40: "chaalees chollish", 50: "pannas ponchash", 60: "shat",
    70: "sitter sottor", 80: "ainshi ashi", 90: "navvad nevu nobboi",
}

# Marathi says hundreds as one word: paachshe = 500, donshe = 200
_MARATHI_HUNDREDS = {
    100: "ekshe", 150: "didshe dedhshe", 200: "donshe", 250: "adichshe", 300: "tinshe teenshe", 400: "charshe chaarshe",
    500: "pachshe paachshe", 600: "sahashe sahshe", 700: "satshe saatshe", 800: "aathshe athshe", 900: "naushe",
}
WORD_VALUES: dict[str, float] = {}
for table in (_HINDI_1_99, _ENGLISH, _REGIONAL, _REGIONAL_EXTRA, _MARATHI_HUNDREDS):
    for value, words in table.items():
        for w in words.split():
            WORD_VALUES[canon(w.rstrip("_"))] = value
# Devanagari "पाचशे" comes out of transliteration as "paachashe" (an extra 'a' before "she")
for value, words in _MARATHI_HUNDREDS.items():
    for w in words.split():
        WORD_VALUES[canon(w[:-3] + "ashe")] = value

MULTIPLIERS = {canon(w): m for w, m in [
    ("sau", 100), ("so", 100), ("hundred", 100), ("shambhar", 100), ("vanda", 100), ("vandalu", 100), ("vandala", 100),
    ("sho", 100), ("sow", 100), ("hazaar", 1000), ("hajar", 1000), ("hazar", 1000), ("thousand", 1000),
    ("veyyi", 1000), ("velu", 1000), ("k", 1000),
    ("lakh", 100000), ("lac", 100000), ("lakhs", 100000),
]}
FRACTION_WORDS = {canon("dhai"): 2.5, canon("dhaai"): 2.5, canon("adhai"): 2.5, canon("dedh"): 1.5, canon("derh"): 1.5}
PREFIX_ADD = {canon("saadhe"): 0.5, canon("sadhe"): 0.5, canon("sarhe"): 0.5}  # saadhe teen = 3.5
PREFIX_MUL = {canon("sava"): 0.25, canon("sawa"): 0.25}  # sawa do = 2.25
PREFIX_SUB = {canon("paune"): -0.25, canon("pone"): -0.25}  # paune do = 1.75

BARE_MULTIPLIERS = {canon(w) for w in ["sau", "hundred", "hazaar", "hajar", "hazar", "thousand", "lakh"]}
CURRENCY = {canon(w) for w in "rs rupaye rupay rupaiya rupiya rupee rupees rupe rupya inr taka rupayalu paise paisa".split()}
UNITS = {canon(w) for w in "ghante ghanta ghanton gante ganta hour hours hr hrs tas taas gantalu ghonta kalak din dino days day roj".split()}

# Words that are numbers only when something number-like follows them
# ("do" = 2 in "do sau" but "give" in "paise do"; "saath" = 60 or "with").
AMBIGUOUS = {canon(w) for w in ["do", "saath", "ek", "one", "so", "sat", "k", "tran", "edu", "aaru", "padi", "don",
                                  "nav", "shat", "ashi", "sow"]}
_CONTEXT = set(MULTIPLIERS) | CURRENCY | UNITS | set(FRACTION_WORDS)


@dataclass
class NumSpan:
    value: float
    start: int  # first token index
    end: int  # last token index (inclusive)
    has_currency: bool = False

    @property
    def int_value(self) -> int:
        return int(round(self.value))


def _is_word_number(tok: str) -> bool:
    return tok in WORD_VALUES or tok in FRACTION_WORDS


def _followed_by_context(toks: list[str], i: int) -> bool:
    nxt = toks[i + 1] if i + 1 < len(toks) else None
    if nxt is None:
        return False
    return nxt in _CONTEXT or nxt[0].isdigit() or nxt in WORD_VALUES


_GLUE_SUFFIXES = sorted([m for m in MULTIPLIERS if len(m) >= 2], key=len, reverse=True)


def split_glued(raw_tokens: list[str]) -> list[str]:
    """Bengali/Telugu often glue the number to 'hundred': 'panchsho' (500), 'aiduvandalu' (500).
    Split such a token into ['panch', 'sho'] so the normal rules apply."""
    out = []
    for t in raw_tokens:
        c = canon(t) if t and not t[0].isdigit() else t
        done = False
        if c not in WORD_VALUES and c not in MULTIPLIERS and not t[:1].isdigit():
            for suf in _GLUE_SUFFIXES:
                if c.endswith(suf) and len(c) > len(suf):
                    head = c[: -len(suf)]
                    if head.endswith("a") and head not in WORD_VALUES and head[:-1] in WORD_VALUES:
                        head = head[:-1]  # "panchaso" -> "panch" + "so"
                    if head in WORD_VALUES or head in ("ek", "e"):
                        out.extend([head if head != "e" else "ek", suf])
                        done = True
                        break
        if not done:
            out.append(t)
    return out


def find_numbers(text_or_tokens) -> list[NumSpan]:
    toks = split_glued(canon_tokens(text_or_tokens)) if isinstance(text_or_tokens, str) else list(text_or_tokens)
    spans: list[NumSpan] = []
    i = 0
    n = len(toks)
    while i < n:
        start = i
        tok = toks[i]
        prefix_add = prefix_mul = 0.0
        prefix_sub = 0.0
        # optional saadhe / sawa / paune before a number
        if tok in PREFIX_ADD or tok in PREFIX_MUL or tok in PREFIX_SUB:
            nxt = toks[i + 1] if i + 1 < n else None
            if nxt is not None and (nxt[0].isdigit() or _is_word_number(nxt) or nxt in MULTIPLIERS):
                prefix_add = PREFIX_ADD.get(tok, 0.0)
                prefix_mul = PREFIX_MUL.get(tok, 0.0)
                prefix_sub = PREFIX_SUB.get(tok, 0.0)
                i += 1
                tok = toks[i]
            else:
                i += 1
                continue

        is_digit = tok[0].isdigit()
        bare_mult = tok in BARE_MULTIPLIERS  # "sau rupaye" = 100, "hazaar" = 1000
        if not (is_digit or _is_word_number(tok) or bare_mult or (tok in MULTIPLIERS and tok != "k" and (prefix_add or prefix_mul or prefix_sub))):
            i += 1
            continue
        if not is_digit and tok in AMBIGUOUS and not (prefix_add or prefix_mul or prefix_sub) and not _followed_by_context(toks, i):
            i += 1
            continue

        total = 0.0
        current = 0.0
        last_scale = float("inf")  # scale of the last multiplier group, to know when a new number starts
        have_value = False
        prefix_applied = False
        prev_was_mult = False

        def apply_prefix(v: float) -> float:
            nonlocal prefix_applied
            if prefix_applied:
                return v
            prefix_applied = True
            return v + prefix_add + prefix_mul + prefix_sub

        while i < n:
            tok = toks[i]
            if tok[0].isdigit() or _is_word_number(tok):
                if tok[0].isdigit():
                    v = float(tok)
                elif tok in FRACTION_WORDS:
                    v = FRACTION_WORDS[tok]
                else:
                    v = float(WORD_VALUES[tok])
                if have_value:
                    # English "twenty five": tens followed by a unit digit
                    if not prev_was_mult and current and current % 10 == 0 and 20 <= current <= 90 and v < 10 and not tok[0].isdigit():
                        current += v
                        i += 1
                        continue
                    # "do hazaar paanch sau", "paanch sau pachas": a smaller number right
                    # after a multiplier continues the same amount
                    if prev_was_mult and v < last_scale:
                        current += v
                        prev_was_mult = False
                        i += 1
                        continue
                    break  # a new, separate number begins here
                if tok in AMBIGUOUS and not tok[0].isdigit() and i != start and not _followed_by_context(toks, i):
                    break
                current = apply_prefix(v)
                have_value = True
                prev_was_mult = False
                i += 1
            elif tok in MULTIPLIERS:
                if tok == "k" and not have_value:
                    break
                m = MULTIPLIERS[tok]
                base = current if current else apply_prefix(1.0) if not have_value else 1.0
                if m >= 1000:
                    total += base * m
                    current = 0.0
                else:
                    # "pandrah sau" = 15 * 100; "do hazaar paanch sau" adds 500 to 2000
                    current = base * m
                last_scale = m
                have_value = True
                prev_was_mult = True
                i += 1
            else:
                break

        if have_value:
            value = total + current
            end = i - 1
            has_cur = (i < n and toks[i] in CURRENCY) or (start > 0 and toks[start - 1] in CURRENCY)
            spans.append(NumSpan(value=value, start=start, end=end, has_currency=has_cur))
        else:
            i = max(i, start + 1)
    return spans


def parse_number(text: str):
    """First number in the text (int if whole), or None."""
    spans = find_numbers(text)
    if not spans:
        return None
    v = spans[0].value
    return int(v) if float(v).is_integer() else v


_DIGIT_WORDS = {
    canon(w): d for d, ws in {
        0: "zero shunya sunya oh sunna jiro jhiro shunyo", 1: "ek one okati", 2: "do two rendu don be dui",
        3: "teen three moodu mudu tran tin", 4: "char chaar four nalugu naalugu", 5: "paanch panch five aidu paach",
        6: "chhe chhah six aaru saha chha chhoy", 7: "saat seven edu", 8: "aath eight enimidi aat",
        9: "nau nine tommidi nav noy",
    }.items() for w in ws.split()
}


def parse_phone(text: str) -> str | None:
    """Read a 10-digit Indian mobile number spoken as digits or digit-words.
    Accepts optional +91 / 91 / 0 prefix. Supports "double five" / "do baar paanch"."""
    toks = canon_tokens(text)
    digits = ""
    repeat = 1
    for t in toks:
        if t in ("double", "dabal", "dubal"):
            repeat = 2
            continue
        if t in ("triple", "tripal"):
            repeat = 3
            continue
        if t.isdigit():
            digits += t * repeat if len(t) == 1 else t
            repeat = 1
        elif t in _DIGIT_WORDS:
            digits += str(_DIGIT_WORDS[t]) * repeat
            repeat = 1
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return digits
    return None
