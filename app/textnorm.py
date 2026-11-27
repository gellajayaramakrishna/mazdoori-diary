"""Text normalisation shared by the number parser, name matcher and keyword rules.

Hinglish has no fixed spelling: "paanch", "panch", "पाँच" are the same word, and so
are "ghante"/"ghante", "nahi"/"nahin"/"नहीं". `canon()` folds these variants into one
key so every keyword list only has to list a word once.
"""
import re

from .translit import to_roman

_DIGIT_LETTER = re.compile(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)")
_COMMA_IN_NUMBER = re.compile(r"(?<=\d),(?=\d)")
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[a-z]+")


def canon(word: str) -> str:
    """Fold common spelling variants of a single Roman word."""
    w = word.lower()
    w = w.replace("oo", "u").replace("ee", "i")
    w = w.replace("w", "v").replace("z", "j").replace("ph", "f").replace("sh", "s")
    w = w.replace("q", "k").replace("x", "ks")
    # collapse doubled letters: aa->a, ii->i, tt->t, chch->ch
    w = re.sub(r"(.)\1+", r"\1", w)
    w = w.replace("chch", "ch")
    # "gyarah" -> "gyara", "chhah" -> "chha": a trailing h after a vowel is silent
    if len(w) > 2 and w.endswith("h") and w[-2] in "aeiou":
        w = w[:-1]
    # "nahin" -> "nahi", "haan" -> "han" stays (needed to keep "han" distinct from "ha")
    if len(w) > 3 and w.endswith("in") and w[:-2].endswith("h"):
        w = w[:-1]
    return w


def prepare(text: str) -> str:
    """Roman, lowercase, with currency symbols and digit/letter joins split apart."""
    t = to_roman((text or "").replace("\u200c", "").replace("\u200d", "")).lower()
    t = t.replace("₹", " rs ").replace("/-", " rs ")
    t = _COMMA_IN_NUMBER.sub("", t)
    t = _DIGIT_LETTER.sub(" ", t)
    return t


def tokens(text: str) -> list[str]:
    """Raw Roman tokens (not canonicalised)."""
    return _TOKEN.findall(prepare(text))


def canon_tokens(text: str) -> list[str]:
    return [canon(t) if not t[0].isdigit() else t for t in tokens(text)]


def canon_set(words) -> set[str]:
    return {canon(w) for w in words}
