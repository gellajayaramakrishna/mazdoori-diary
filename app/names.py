"""Contractor names: strip honorifics, store in Roman script, match fuzzily.

"Sharmaji", "Sharma sahab", "शर्मा जी" and "sharma seth" must all land on the same
contractor, otherwise one contractor's days get split across several cards and the
balance looks wrong. Every contractor gets a `name_key` (folded spelling, no
honorific) and lookups compare keys, with a fuzzy fallback for small spelling slips.
"""
import re
from difflib import SequenceMatcher

from .textnorm import canon
from .translit import has_indic, transliterate

HONORIFICS = [
    "ji", "jee", "jii", "bhai", "bhaiya", "bhaiyya", "bhaiyaa", "bhaisahab", "sahab", "saheb", "sahib", "saab",
    "seth", "sethji", "sheth", "sir", "babu", "bhau", "dada", "anna", "garu", "bhaiji", "uncle", "chacha",
    "mistri", "thekedar", "thekedaar", "contractor", "malik", "maalik", "mukadam", "mukaddam", "shri", "shree", "mr",
    # possessive / respectful forms in Telugu, Marathi, Gujarati, Bengali ("Sharma gari site", "Sharma jinchya")
    "gari", "gaari", "garu", "jinchya", "jinchi", "jinche", "jinna", "jini", "jina", "jine", "jinu", "babur", "babu",
    "dar", "saheb", "sahebanchya", "bhaini", "bhaina", "sir's",
]
_HON_CANON = {canon(h) for h in HONORIFICS}
# glued suffixes: "sharmaji", "rameshbhai", "guptasahab"
_GLUED = sorted({"ji", "jee", "bhai", "sahab", "saheb", "seth", "bhaiya", "garu", "anna"}, key=len, reverse=True)


def _strip_glued(word: str) -> str:
    lw = word.lower()
    for suf in _GLUED:
        if lw.endswith(suf) and len(lw) - len(suf) >= 3:
            return word[: len(word) - len(suf)]
    return word


def _roman_words(name: str) -> list[str]:
    text = name.strip()
    from_indic = has_indic(text)
    if from_indic:
        text = transliterate(text)
    words = re.findall(r"[A-Za-z]+", text)
    cleaned = []
    for w in words:
        if canon(w) in _HON_CANON:
            continue
        w = _strip_glued(w)
        if canon(w) in _HON_CANON:
            continue
        if from_indic:
            # transliteration doubles long vowels; people write "Sharma", not "Sharmaa"
            w = w.replace("aa", "a").replace("ii", "i").replace("uu", "u")
        cleaned.append(w)
    return cleaned


def display_name(name: str) -> str:
    """Roman, title-case, honorifics removed. 'sharma ji' -> 'Sharma'."""
    words = _roman_words(name)
    return " ".join(w[:1].upper() + w[1:].lower() for w in words)


def name_key(name: str) -> str:
    """Folded key used for matching. 'Sharmaji' and 'शर्मा साहब' both -> 'sarma'."""
    return " ".join(canon(w) for w in _roman_words(name))


def _skeleton(key: str) -> str:
    """Consonant skeleton: 'kamala' and 'kamla' both -> 'kml'."""
    return re.sub(r"[aeiouy\s]", "", key).replace("v", "b").replace("w", "b")


def similarity(a_key: str, b_key: str) -> float:
    if not a_key or not b_key:
        return 0.0
    if a_key == b_key:
        return 1.0
    a_tokens, b_tokens = set(a_key.split()), set(b_key.split())
    # "sarma" vs "rakes sarma": surname-only mention of a known full name
    if a_tokens and b_tokens and (a_tokens <= b_tokens or b_tokens <= a_tokens):
        return 0.9
    ratio = SequenceMatcher(None, a_key, b_key).ratio()
    if _skeleton(a_key) and _skeleton(a_key) == _skeleton(b_key):
        ratio = max(ratio, 0.88)
    return ratio


def best_match(name: str, candidates: list[dict], threshold: float = 0.8):
    """candidates: dicts with 'name_key'. Returns (candidate, score) or (None, best_score).
    If two different candidates tie closely we return None so the app asks instead of guessing."""
    key = name_key(name)
    if not key:
        return None, 0.0
    scored = sorted(((similarity(key, c["name_key"]), c) for c in candidates), key=lambda x: -x[0])
    if not scored or scored[0][0] < threshold:
        return None, scored[0][0] if scored else 0.0
    if len(scored) > 1 and scored[1][0] >= threshold and scored[0][0] - scored[1][0] < 0.05 and scored[0][0] < 1.0:
        return None, scored[0][0]
    return scored[0][1], scored[0][0]
