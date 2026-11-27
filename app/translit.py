"""Small Indic-script to Roman transliterator.

Speech-to-text often returns Hindi/Marathi in Devanagari, and sometimes Gujarati,
Bengali or Telugu script. We need Roman text so that one keyword list and one
number parser work for everything, and so contractor names are always stored in
Roman script.

Trick: Unicode lays out the main Indic scripts in parallel 128-codepoint blocks, so
the same offset means the same letter in every script (क, ক, ક, క are all offset
0x15). One table keyed by offset covers all of them.
"""

BLOCKS = [0x0900, 0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0B80, 0x0C00, 0x0C80, 0x0D00]

VOWELS = {
    0x05: "a", 0x06: "aa", 0x07: "i", 0x08: "ii", 0x09: "u", 0x0A: "uu", 0x0B: "ri",
    0x0D: "e", 0x0E: "e", 0x0F: "e", 0x10: "ai", 0x11: "o", 0x12: "o", 0x13: "o", 0x14: "au",
}
CONSONANTS = {
    0x15: "k", 0x16: "kh", 0x17: "g", 0x18: "gh", 0x19: "n",
    0x1A: "ch", 0x1B: "chh", 0x1C: "j", 0x1D: "jh", 0x1E: "n",
    0x1F: "t", 0x20: "th", 0x21: "d", 0x22: "dh", 0x23: "n",
    0x24: "t", 0x25: "th", 0x26: "d", 0x27: "dh", 0x28: "n", 0x29: "n",
    0x2A: "p", 0x2B: "ph", 0x2C: "b", 0x2D: "bh", 0x2E: "m",
    0x2F: "y", 0x30: "r", 0x31: "r", 0x32: "l", 0x33: "l", 0x34: "zh", 0x35: "v",
    0x36: "sh", 0x37: "sh", 0x38: "s", 0x39: "h",
}
MATRAS = {
    0x3E: "aa", 0x3F: "i", 0x40: "ii", 0x41: "u", 0x42: "uu", 0x43: "ri",
    0x45: "e", 0x46: "e", 0x47: "e", 0x48: "ai", 0x49: "o", 0x4A: "o", 0x4B: "o", 0x4C: "au",
}
NUKTA_FORMS = {"k": "q", "kh": "kh", "g": "g", "j": "z", "d": "d", "dh": "dh", "ph": "f", "y": "y"}
# Precomposed nukta letters in Devanagari (U+0958..U+095F)
PRECOMPOSED = {0x0958: "q", 0x0959: "kh", 0x095A: "g", 0x095B: "z", 0x095C: "d", 0x095D: "dh", 0x095E: "f", 0x095F: "y"}
VIRAMA, NUKTA, CANDRABINDU, ANUSVARA, VISARGA = 0x4D, 0x3C, 0x01, 0x02, 0x03


def _offset(ch: str):
    cp = ord(ch)
    if cp in PRECOMPOSED:
        return "pre", PRECOMPOSED[cp]
    for base in BLOCKS:
        if base <= cp < base + 0x80:
            return "off", cp - base
    return None, None


def has_indic(text: str) -> bool:
    return any(_offset(c)[0] for c in text)


# Scripts whose words drop the final inherent 'a' (Hindi "kamal", Bengali "kaj").
# Telugu, Kannada, Malayalam, Tamil and Odia pronounce it ("varma", "vandala"), so it is kept there.
SCHWA_DROP_BLOCKS = {0x0900, 0x0980, 0x0A00, 0x0A80}


def _block(ch: str):
    cp = ord(ch)
    if 0x0958 <= cp <= 0x095F:
        return 0x0900
    for base in BLOCKS:
        if base <= cp < base + 0x80:
            return base
    return None


def transliterate(text: str) -> str:
    """Return a lowercase Roman rendering of any Indic-script text; other characters pass through."""
    # zero-width joiners split words like "సైట్‌లో" into two; Bengali "অ্যা" is the English 'æ' sound
    text = text.replace("\u200c", "").replace("\u200d", "").replace("অ্যা", "এ").replace("\u0972", "\u0905")
    out: list[str] = []
    block = None
    pending = None  # consonant waiting to know if it gets inherent 'a'
    word_units = 0  # syllable units in the current word (for final schwa deletion)

    def flush(final: bool):
        nonlocal pending
        if pending is not None:
            # Hindi drops the inherent 'a' at the end of a word (kamal -> kamal, not kamala)
            if final and word_units > 1 and block in SCHWA_DROP_BLOCKS:
                out.append(pending)
            else:
                out.append(pending + "a")
            pending = None

    for ch in text:
        kind, val = _offset(ch)
        if kind:
            block = _block(ch)
        if kind == "pre":
            flush(False)
            pending = val
            word_units += 1
            continue
        if kind is None:
            flush(True)
            word_units = 0
            out.append(ch)
            continue
        off = val
        if 0x66 <= off <= 0x6F:  # digits
            flush(True)
            word_units = 0
            out.append(str(off - 0x66))
        elif off in CONSONANTS:
            flush(False)
            pending = CONSONANTS[off]
            word_units += 1
        elif off == NUKTA:
            if pending is not None:
                pending = NUKTA_FORMS.get(pending, pending)
        elif off in MATRAS:
            if pending is not None:
                out.append(pending + MATRAS[off])
                pending = None
            else:
                out.append(MATRAS[off])
        elif off == VIRAMA:
            if pending is not None:
                out.append(pending)
                pending = None
        elif off in (CANDRABINDU, ANUSVARA):
            flush(False)
            out.append("n")
        elif off == VISARGA:
            flush(False)
            out.append("h")
        elif off in VOWELS:
            flush(False)
            out.append(VOWELS[off])
            word_units += 1
        elif off in (0x64, 0x65):  # danda
            flush(True)
            word_units = 0
            out.append(".")
        else:
            flush(False)
    flush(True)
    return "".join(out).lower()


def to_roman(text: str) -> str:
    return transliterate(text) if has_indic(text) else text
