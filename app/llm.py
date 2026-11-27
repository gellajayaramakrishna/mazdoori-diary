"""Clients for the speech-to-text API and the language model API.

Both speak the OpenAI-compatible HTTP format, so Groq, OpenAI, Together, a local
server etc. all work by changing the base URL in .env. Every call has a short
timeout and every failure returns None: the caller falls back to the rule parser,
so the demo never breaks because an API is slow or down.
"""
import json
import logging

import httpx

from .config import settings

log = logging.getLogger("mazdoori.llm")

# Vocabulary hint for the transcriber. Helps it spell Hinglish wage words consistently.
STT_PROMPT = (
    "Mazdoori diary. Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 rupaye tay hua, 200 advance mila. "
    "Verma sahab ne 1500 diye. Kitna baaki hai? Hisaab bhejo. Haan. Nahi."
)

# Whisper-style models invent these on silence or noise. Treat them as "no speech".
HALLUCINATIONS = {
    "", "you", "thank you", "thank you.", "thanks for watching", "thanks for watching!", "bye", "bye.",
    "subtitles by the amara.org community", "please subscribe", "धन्यवाद", "धन्यवाद।", "शुक्रिया",
    "हाँ।", ".", "...", "music", "[music]", "(music)", "♪", "[silence]", "[no speech]", "ok", "okay",
}


def clean_transcript(text: str | None) -> str:
    if not text:
        return ""
    t = " ".join(text.split()).strip()
    low = t.lower().strip(" .!?।")
    if t.lower() in HALLUCINATIONS or low in HALLUCINATIONS or not any(ch.isalnum() for ch in t):
        return ""
    return t


# One example sentence per language. It is only a spelling/vocabulary hint; the language is never forced,
# because workers switch languages mid-sentence.
STT_PROMPTS = {
    "hi": STT_PROMPT,
    "en": "Mazdoori diary. Today I worked 8 hours at Sharma's site, 500 rupees agreed, 200 advance. Verma paid 1500.",
    "te": "మజ్దూరీ డైరీ. ఈ రోజు శర్మ గారి సైట్‌లో 8 గంటలు పని చేశాను, 500 కూలి, 200 అడ్వాన్స్. వర్మ గారు 1500 ఇచ్చారు.",
    "mr": "मजुरी डायरी. आज शर्मा जींच्या साईटवर 8 तास काम केलं, 500 ठरले, 200 ॲडव्हान्स मिळाला. वर्मा जींनी 1500 दिले.",
    "gu": "મજૂરી ડાયરી. આજે શર્મા જીની સાઇટ પર 8 કલાક કામ કર્યું, 500 નક્કી, 200 એડવાન્સ મળ્યો. વર્મા જીએ 1500 આપ્યા.",
    "bn": "মজুরি ডায়েরি। আজ শর্মা বাবুর সাইটে 8 ঘণ্টা কাজ করেছি, 500 টাকা ঠিক, 200 অ্যাডভান্স। বর্মা বাবু 1500 দিয়েছেন।",
}


def transcribe(audio: bytes, filename: str, content_type: str, lang: str = "hi") -> str | None:
    """Returns transcript text ('' when nothing intelligible), or None if the API is unavailable."""
    if not settings.stt_enabled:
        return None
    try:
        with httpx.Client(timeout=20) as client:
            r = client.post(
                f"{settings.stt_base_url.rstrip('/')}/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.stt_api_key}"},
                files={"file": (filename, audio, content_type or "audio/webm")},
                # no language forced: workers mix Hindi, Marathi, Telugu, English in one sentence
                data={"model": settings.stt_model, "response_format": "json", "temperature": "0",
                      "prompt": STT_PROMPTS.get(lang, STT_PROMPT)},
            )
        if r.status_code != 200:
            log.warning("transcription failed: %s %s", r.status_code, r.text[:200])
            return None
        return clean_transcript(r.json().get("text", ""))
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("transcription error: %s", exc)
        return None


EXTRACT_SYSTEM = """You read one sentence spoken by an Indian daily-wage worker about his work diary.
The sentence may be Hindi, Hinglish, Marathi, Gujarati, Telugu, Bengali or English, mixed, in Roman or native script.
Return ONLY a JSON object with these keys:
"intent": one of "log_work", "payment", "query_balance", "query_week", "query_all", "hisaab", "unknown"
  log_work = he is recording a day of work; payment = a contractor paid him money (not an advance in a work sentence);
  query_balance = asks how much one contractor owes; query_week = asks days worked this/last week;
  query_all = asks who all still owe money; hisaab = wants the account/proof sheet sent or shown.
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


def extract(text: str, known_names: list[str]) -> dict | None:
    """Ask the language model for structured fields. None on any failure."""
    if not settings.llm_enabled:
        return None
    payload = {
        "model": settings.llm_model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": EXTRACT_SYSTEM.replace("{known}", json.dumps(known_names[:50], ensure_ascii=False))},
            {"role": "user", "content": text},
        ],
    }
    try:
        with httpx.Client(timeout=settings.llm_timeout) as client:
            r = client.post(
                f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                json=payload,
            )
        if r.status_code != 200:
            log.warning("extract failed: %s %s", r.status_code, r.text[:200])
            return None
        content = r.json()["choices"][0]["message"]["content"]
        data = json.loads(content)
        return data if isinstance(data, dict) else None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        log.warning("extract error: %s", exc)
        return None
