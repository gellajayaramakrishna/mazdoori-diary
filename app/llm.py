"""Clients for the speech-to-text API and the language model API.

Both speak the OpenAI-compatible HTTP format, so Groq, OpenAI, Together, a local
server etc. all work by changing the base URL in .env. Every call has a short
timeout and every failure returns None: the caller falls back to the rule parser,
so the demo never breaks because an API is slow or down.
"""
import json
import logging
import re

import httpx

from .config import settings

log = logging.getLogger("mazdoori.llm")

# Speech-to-text hint: a short word list, never a full sentence. Whisper treats the hint as "what was said
# just before", and with a short clip it can copy a similar-looking sentence from it instead of listening
# ("Gupta ji ka kitna baaki hai" coming back as an example's "Verma ... Kitna baaki hai?"). A bare list of
# words plus the worker's own contractor names gives the spelling help without anything to copy.
STT_PROMPT = "Mazdoori diary: ghante, pura din, aadha din, tay, advance, diye, baaki, hisaab, haan, nahi."

HALLUCINATIONS = {
    "", "you", "thank you", "thank you.", "thanks for watching", "thanks for watching!", "bye", "bye.",
    "subtitles by the amara.org community", "please subscribe", "धन्यवाद", "धन्यवाद।", "शुक्रिया",
    ".", "...", "music", "[music]", "(music)", "♪", "[silence]", "[no speech]",
}


# Speech-to-text often writes a spoken "five hundred" / "paanch sau" like a price tag or a clock time:
# "5.00", "5:00", "5 00". Read literally that is 5 rupees (or 0), which no day's wage ever is.
# So 1-2 digits followed by ".00" / ":00" / " 00" become hundreds, unless an hour/time word follows
# ("8.00 ghante", "8:00 baje" stay as they are).
_TIME_WORDS = (r"(?:ghante|ghanta|ghante|hours?|hrs?|baje|am|pm|o'?clock|बजे|घंटे|घंटा|గంటలు|గంట|तास|વાગ્યે|કલાક|"
               r"ঘণ্টা|টায়|minutes?|mins?|minute|मिनट|"
               # a multiplier after it means the decimal is real: "1.00 lakh", "2.00 hazaar"
               r"lakh|lac|lakhs|hazaar|hazar|hajar|thousand|k|crore|sau|hundred|लाख|हज़ार|हजार|सौ)")
_HUNDREDS = re.compile(r"(?<![\d.,:])(\d{1,2})\s?[.:]\s?00(?!\d)(?![.,:]\d)(?!\s*" + _TIME_WORDS + r"\b)", re.I)
_SPACED_HUNDREDS = re.compile(r"(?<![\d.,:])(\d{1,2}) 00(?!\d)(?![.,:]\d)(?!\s*" + _TIME_WORDS + r"\b)", re.I)


def fix_spoken_hundreds(t: str) -> str:
    t = _HUNDREDS.sub(lambda m: str(int(m.group(1)) * 100), t)
    return _SPACED_HUNDREDS.sub(lambda m: str(int(m.group(1)) * 100), t)


def clean_transcript(text: str | None) -> str:
    if not text:
        return ""
    t = " ".join(text.split()).strip()
    low = t.lower().strip(" .!?।")
    if t.lower() in HALLUCINATIONS or low in HALLUCINATIONS or not any(ch.isalnum() for ch in t):
        return ""
    return fix_spoken_hundreds(t)


# One short word list per language (see STT_PROMPT for why it is not a sentence).
STT_PROMPTS = {
    "hi": STT_PROMPT,
    "en": "Work diary: hours, full day, half day, agreed, advance, paid, pending, account, yes, no.",
    "te": "మజ్దూరీ డైరీ: గంటలు, పూర్తి రోజు, సగం రోజు, కూలి, అడ్వాన్స్, ఇచ్చారు, బాకీ, అవును, కాదు.",
    "mr": "मजुरी डायरी: तास, पूर्ण दिवस, अर्धा दिवस, ठरले, ॲडव्हान्स, दिले, बाकी, हिशोब, हो, नाही.",
    "gu": "મજૂરી ડાયરી: કલાક, આખો દિવસ, અડધો દિવસ, નક્કી, એડવાન્સ, આપ્યા, બાકી, હિસાબ, હા, ના.",
    "bn": "মজুরি ডায়েরি: ঘণ্টা, পুরো দিন, অর্ধেক দিন, ঠিক, অ্যাডভান্স, দিয়েছেন, বাকি, হিসাব, হ্যাঁ, না।",
}

# The worker picked his language on the first screen. Telling the model which one it is stops short clips
# from being guessed as another language or script (Hindi coming back in Urdu script, which nothing can read).
STT_LANGUAGE = {"hi": "hi", "en": "en", "te": "te", "mr": "mr", "gu": "gu", "bn": "bn"}


def strip_prompt_echo(text: str, prompt: str) -> str:
    """Remove the hint where it came back as if it had been spoken.

    Only whole parts of the hint are removed: its word list, and its names list when it holds two or more
    names and stands as its own sentence. A single spoken name ("Gupta ji ka...") is never touched."""
    if not text:
        return text
    out = text
    for base in set(STT_PROMPTS.values()):
        if prompt.startswith(base):
            for piece in (base, base.rstrip(".। ")):
                out = out.replace(piece, " ")
            out = " ".join(out.split()).lstrip(" ,.:।")
            names = prompt[len(base):].strip().rstrip(".")
            if "," in names:  # "Sharma, Verma, Gupta" echoed as a sentence of its own
                out = re.sub(r"(^|[.!?।]\s*)" + re.escape(names) + r"\s*(?:[.!?।]|$)", r"\1 ", out)
            break
    return " ".join(out.split()).strip(" ,.:।")


def stt_prompt(lang: str, names: list[str] | None = None) -> str:
    """The language's example sentence, plus this worker's own contractor names.

    Speech-to-text spells a name it has been told to expect far more reliably: "Sharma ji ka kitna baaki
    hai" stops coming back as "sab ka kitna baaki hai". Capped so the hint stays well inside the model's
    prompt limit."""
    base = STT_PROMPTS.get(lang, STT_PROMPT)
    seen, clean = set(), []
    for n in names or []:
        n = " ".join(str(n).split())[:30]
        if n and n.lower() not in seen:
            seen.add(n.lower())
            clean.append(n)
        if len(clean) == 12:
            break
    return f"{base} {', '.join(clean)}." if clean else base


def transcribe(audio: bytes, filename: str, content_type: str, lang: str = "hi",
               names: list[str] | None = None) -> str | None:
    """Returns transcript text ('' when nothing intelligible), or None if the API is unavailable."""
    if not settings.stt_enabled:
        return None
    prompt = stt_prompt(lang, names)
    try:
        with httpx.Client(timeout=20) as client:
            r = client.post(
                f"{settings.stt_base_url.rstrip('/')}/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.stt_api_key}"},
                files={"file": (filename, audio, content_type or "audio/webm")},
                data={"model": settings.stt_model, "response_format": "json", "temperature": "0",
                      "prompt": prompt, **({"language": STT_LANGUAGE[lang]} if lang in STT_LANGUAGE else {})},
            )
        if r.status_code != 200:
            log.warning("transcription failed: %s %s", r.status_code, r.text[:200])
            return None
        return clean_transcript(strip_prompt_echo(r.json().get("text", ""), prompt))
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("transcription error: %s", exc)
        return None


EXTRACT_SYSTEM = """You read one sentence spoken by an Indian daily-wage worker about his work diary.
The sentence may be Hindi, Hinglish, Marathi, Gujarati, Telugu, Bengali or English, mixed, in Roman or native script.
Return ONLY a JSON object with these keys:
"intent": one of "log_work", "payment", "query_balance", "query_week", "query_all", "hisaab", "unknown"
  log_work = he is recording a day of work; payment = a contractor paid him money (not an advance in a work sentence);
  query_balance = asks how much ONE contractor owes, and a contractor name is said
    ("Sharma ji ka kitna baaki hai?", "How much does Verma owe me?");
  query_week = asks days worked this/last week;
  query_all = asks about ALL contractors together and NO name is said ("kis kis ka baaki hai?", "kul kitna baaki hai?");
  hisaab = wants the account/proof sheet sent or shown.
"contractor": contractor's name in ROMAN script, without honorifics (ji, bhai, sahab, seth, saheb, garu, anna), or null
"site": site/place name if said, else null
"date_word": "today", "yesterday", "day_before_yesterday", a weekday in English, "N_days_ago", or null if not said
"hours": number of hours worked, or null
"day_part": "full" or "half" if he said full day / half day, else null
"days_count": number of days if he said more than one day, else null
"wage": agreed money for this work in rupees as an integer, or null
"advance": advance money received in rupees as an integer, or null (0 only if he clearly said no advance)
"amount": money paid in a payment sentence in rupees as an integer, or null
"week": "this" or "last" for week questions, else null
Rules: NEVER guess. If a value was not said, use null. Convert number words to digits
(paanch sau=500, dhai sau=250, dedh hazaar=1500, sawa sau=125, saadhe teen sau=350, paune do sau=175).
"kal" means yesterday. Known contractor names (prefer these spellings if one matches): {known}"""


# Groq retired llama-3.3-70b-versatile on 16 Aug 2026 and points to gpt-oss-120b. Model names are a config
# value, but providers retire them, so a retired or unknown model falls back to this one on its own.
FALLBACK_MODEL = "openai/gpt-oss-120b"
_working_model: str | None = None  # remembered after the first success, so a dead model is not retried each time


def _payload(model: str, text: str, known_names: list[str]) -> dict:
    p = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": EXTRACT_SYSTEM.replace("{known}", json.dumps(known_names[:50], ensure_ascii=False))},
            {"role": "user", "content": text},
        ],
    }
    if "gpt-oss" in model:
        p["reasoning_effort"] = "low"  # a short extraction: keep it quick
    return p


def _json_object(content: str | None) -> dict | None:
    if not content:
        return None
    content = content.strip()
    try:
        data = json.loads(content)
    except ValueError:  # tolerate a fenced or wrapped reply
        a, b = content.find("{"), content.rfind("}")
        if a < 0 or b <= a:
            return None
        data = json.loads(content[a:b + 1])
    return data if isinstance(data, dict) else None


def _model_gone(status: int, body: str) -> bool:
    low = body.lower()
    return status in (400, 404) and ("model" in low and any(w in low for w in
        ("decommission", "deprecat", "not found", "does not exist", "not supported", "no longer", "retired", "unknown")))


def extract(text: str, known_names: list[str]) -> dict | None:
    """Ask the language model for structured fields. None on any failure."""
    global _working_model
    if not settings.llm_enabled:
        return None
    models = [_working_model or settings.llm_model]
    if FALLBACK_MODEL not in models:
        models.append(FALLBACK_MODEL)
    try:
        with httpx.Client(timeout=settings.llm_timeout) as client:
            for model in models:
                r = client.post(
                    f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                    json=_payload(model, text, known_names),
                )
                if r.status_code == 200:
                    data = _json_object(r.json()["choices"][0]["message"].get("content"))
                    if data is not None:
                        _working_model = model
                    return data
                if _model_gone(r.status_code, r.text):
                    log.warning("model %s is not available, trying the next one", model)
                    continue
                log.warning("extract failed: %s %s", r.status_code, r.text[:200])
                return None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        log.warning("extract error: %s", exc)
    return None
