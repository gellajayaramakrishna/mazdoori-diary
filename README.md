# Mazdoori Diary 📒

**A voice-first work and wage diary for India's daily-wage workers.**
The worker speaks his day's work. The contractor confirms it on WhatsApp with one tap. Both sides get an honest record.

Built for the Scaler × Wispr **"India Runs on Voice"** hackathon · Theme: **Livelihoods and small business**.

## Quick start (one command, no keys needed)

```bash
docker compose up --build
```

Open **http://localhost:8000** and tap **"Demo dekhein"** to see two weeks of demo data, or type your name to start fresh.

- No API keys are needed. Without keys the app says so on screen ("key not set"), uses the browser's own speech recognition (Chrome) or the text box, and the rule-based parser understands every sentence.
- To use the full speech pipeline, put `STT_API_KEY` / `LLM_API_KEY` in a `.env` file next to `docker-compose.yml` (see `.env.example`) and run the command again.
- Data is kept in a Docker volume, so it survives restarts. `docker compose down -v` wipes it (demo data reloads on the next start).
- On a laptop, hold the mic button or the **Space bar** to talk.

## Environment variables and API keys

All are optional. Put them in a `.env` file next to `docker-compose.yml` (copy `.env.example`); Docker Compose reads it automatically. `.env` is in `.gitignore`, so keys are never committed.

| Variable | Default | What it does |
|---|---|---|
| `STT_API_KEY` | *(empty)* | **API key** for speech-to-text. Empty: the app shows "Speech key not set" and uses the browser's own speech recognition or the text box. |
| `STT_BASE_URL` | `https://api.groq.com/openai/v1` | Any OpenAI-compatible `/audio/transcriptions` endpoint. |
| `STT_MODEL` | `whisper-large-v3` | Speech-to-text model. |
| `LLM_API_KEY` | *(empty)* | **API key** for the language model. Empty: the app shows "LLM key not set" and the rule-based parser handles every sentence. |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` | Any OpenAI-compatible `/chat/completions` endpoint with JSON mode. |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Language model. If the provider has retired it, the app falls back to `openai/gpt-oss-120b` on its own. |
| `LLM_TIMEOUT` | `8` | Seconds to wait for the language model before the rules answer alone. |
| `MIN_DAILY_WAGE` | `513.50` | Legal minimum wage for one full day, in rupees (Gujarat, unskilled, 1 Oct 2026 to 31 Mar 2027). `0` turns the check off. |
| `MIN_WAGE_NOTE` | `Gujarat, unskilled work, 1 Oct 2026 to 31 Mar 2027` | Where the rate comes from, printed on the proof sheet and complaint letter. |
| `MAX_DAILY_WAGE` | `3000` | A day's wage above this is double-checked out loud. |
| `MAX_HOURS` | `16` | More hours than this in a day is double-checked. |
| `NO_REPLY_HOURS` | `48` | After this long with no answer from the contractor, an entry turns yellow. |
| `MAX_BACKDATE_DAYS` | `60` | How far back an entry can be dated. |
| `SEED_ON_START` | `1` in Docker Compose, `0` otherwise | Load the demo data when the database is empty. |
| `DEMO_TOKEN` | `demo-ramesh-2026` | Login of the demo worker (`/?restore=demo-ramesh-2026`). |
| `DB_PATH` | `/app/data/mazdoori.db` in Docker | SQLite file (kept in the `mazdoori-data` volume). |
| `PUBLIC_BASE_URL` | *(empty)* | Force the address used inside WhatsApp links (otherwise taken from the request). |

One free Groq key (console.groq.com) works for both `STT_API_KEY` and `LLM_API_KEY`.

---

## The problem

Crores of construction labourers, helpers, painters, loaders and farm workers are paid by the day.

- Work is agreed **verbally** ("500 tay hua").
- Advances are given in **cash**, nobody writes them down.
- At the end of the week the contractor says *"tu toh 4 din hi aaya tha"*, and the worker has no proof.

Most of these workers can't comfortably read or type. Existing "khata" apps need typing, menus and English. So nothing gets recorded, and the weaker side loses.

## The idea

> **The worker owns the record. The contractor confirms it.**

1. The worker holds one big mic button and says, in his own words:
   *"Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua, 200 advance mila."*
2. The app reads it back, out loud and on a big card:
   *"Sharma ji, aaj 8 ghante, 500 rupaye tay, 200 advance. Sahi hai?"* → **Haan / Nahi**
3. On *Haan*, the entry is saved with time, GPS and the exact words spoken. It can never be edited or deleted.
4. The app opens WhatsApp with a ready Hindi message and a private link for the contractor.
5. The contractor taps **"हाँ, सही है"** or **"ग़लत है"** (and types his version). No app, no login.
6. Green = confirmed, yellow = no reply in 48 hours, red = disputed (both versions shown side by side).

The contractor also gets something: a **weekly payroll page** with every worker who logged work at his site. That is why he keeps answering.

---

## What it does

### Worker (voice-first web app)
| Feature | How |
|---|---|
| Hold-to-talk mic with live sound bar | `MediaRecorder` + Web Audio analyser |
| Log work | "Aaj Sharma ji ki site pe 8 ghante kaam kiya, 500 tay hua, 200 advance mila" |
| Log payment | "Sharma ji ne 1500 diye" |
| Spoken read-back + Haan/Nahi (spoken or tapped) | browser `speechSynthesis` in Hindi |
| Ask questions | "Sharma ji ka kitna baaki hai?" · "Is hafte kitne din kaam kiya?" · "Kaun kaun paisa dena baaki hai?" |
| Proof sheet | "Hisaab bhejo" → one printable page per contractor, save as PDF from the print dialog |
| Minimum wage check | when a new contractor's rate is below the legal minimum, the read-back says so once, out loud ("legal minimum for this work is 513.50 rupees, this is 213.50 less") before Haan/Nahi; the worker still decides. It is not repeated on every entry: every low day is still marked in the contractor's detail and on the proof sheet, with the total shortfall |
| Complaint letter | one tap on the proof sheet: a letter to the Labour Officer in English, filled from the record (days, agreed, received, due, minimum-wage shortfall, online link, tamper check). Printing gives the letter as page 1 and the record as the attachment |
| First time a contractor appears | asks "Sharma ji ka number boliye" (spoken digits work: "nau aath saat…") |
| Fix mistakes | tap a field on the read-back card, or say "nahi, advance 300 tha" |
| Correct / cancel later | new entry that points to the old one; old one stays visible, struck through |
| Accept contractor's version | one tap creates the correction, already confirmed |
| Reminders | "Yaad dilao" sends one WhatsApp message listing all pending entries |
| No internet | voice notes saved on the phone (IndexedDB), finished entries queued (localStorage), both sync later |
| Backup | a private restore link the worker can WhatsApp to himself |

### Contractor (just a link)
- Entry page in simple Hindi with two big buttons.
- **Tapped the wrong button? He can change his answer.** Every change is kept in the history and shown.
- If he says *Galat*, he fills his version (hours / full day / half day / "aaya hi nahi", wage, advance, note).
- Weekly payroll page: all workers, days, wages, advances, dues, previous/next week, one tap to confirm the week's pending entries (never overrides a dispute).

---

## Six languages: हिन्दी · English · తెలుగు · मराठी · ગુજરાતી · বাংলা

The very first screen asks **"Apni bhasha chuniye / Choose your language"** with six big buttons, each written in its own script, so a worker who can't read English still finds his own. After that, everything is in his language:

| | What happens |
|---|---|
| **Worker speaks** | in his language, or mixed with Hindi/English; the speech service is never forced to one language, only given an example sentence in the chosen one |
| **App replies** | screen text and spoken read-back in his language, using the phone's voice for it (Hindi is shown in Roman Hinglish and spoken in Devanagari, because Hindi voices read Devanagari correctly) |
| **Contractor reads** | WhatsApp message, confirmation page and payroll page in **his own** language, which the worker picks when saving the number (a Telugu worker on a Gujarati contractor's site is normal). The contractor can switch it from a dropdown on his page |
| **Proof sheet** | in the worker's language **with English next to every label**, so a labour officer can read it too |
| **Errors** | server error messages come back in the worker's language |

The language can be changed any time in Settings (worker) or from the page header (contractor).

## Languages and messy speech

- Speech-to-text is not forced to one language, so Hindi, Hinglish, Marathi, Gujarati, Telugu and Bengali mixed in one sentence all go through.
- The rule-based parser understands each language's words for yes/no (*avunu, ho, ha, hyan*), today/yesterday (*ninna, kaal, gaikale, gotokal*), full/half day (*purti roju, purna divas, aakho divas, sara din*), hours (*gantalu, tas, kalak, ghonta*), agreed wage (*kooli, tharale, nakki*), honorific forms (*garu/gari, jinchya, jini, babur*), and regional numbers (*aidu vandalu* = 500, *paachshe* = 500, *panchsho* = 500, *rendu velu* = 2000).
- Transcripts in Devanagari (or Gujarati, Bengali, Telugu script) are transliterated to Roman with a small built-in transliterator, so one keyword list and one number parser handle every script.
- Numbers as digits or words: `500`, `₹500`, `5k`, `paanch sau`, `पाँच सौ`, `five hundred`, and the fraction words Indians actually use for money: **dhai sau = 250, dedh hazaar = 1500, sawa sau = 125, saadhe teen sau = 350, paune do sau = 175**. All Hindi numbers 1–99 are supported ("pachpan" = 55).
- Ambiguous words are handled: "do" is 2 in "do sau" but "give" in "paise do"; "saath" is 60 or "with".
- Contractor names are always stored in Roman script with honorifics removed. "Sharmaji", "Sharma sahab", "शर्मा जी", "sharma seth" all land on the same contractor (fuzzy matching on a folded spelling key plus a consonant skeleton).

## Error handling

| Situation | What happens |
|---|---|
| Press shorter than 0.5 s, mostly silence, empty file | "Awaaz saaf nahi aayi, thoda paas aakar dobara boliye." (checked on the phone and again on the server) |
| Transcriber hallucinates on silence ("Thank you.", "धन्यवाद") | treated as empty |
| Missing name / money / hours | asks only for that piece: "Kiski site pe kaam kiya?", "Kitne rupaye tay hue the?" |
| Unclear intent | "Kaam likhna hai ya paisa mila?" with two big chips |
| Wage above ₹3,000/day, or more than 2× this worker's usual wage, or hours above 16 | asked on its own first ("Aapne 5,000 bola, sahi hai?"), then again in the read-back |
| Worker says *Nahi* at read-back | "Kya galat hai, naam ya paise?" and only that field is asked again |
| Same contractor, same day logged twice | "Sharma ji ka aaj ka kaam pehle se likha hai. Phir bhi dobara likhna hai?" |
| "3 din kaam kiya" | asks for one day at a time, so each day has its own date and proof |
| "kal" | always yesterday (work already done), never a future date; future dates are rejected |
| Language model down, slow or wrong | rule-based parser takes over, the demo never breaks |
| Language model invents a number | every rupee amount must be traceable to a number the worker actually said, else it is double-checked out loud |
| Language model invents a name | dropped unless it resembles a word in the sentence |
| No internet | voice notes and entries are kept on the phone, "Baad mein bhejenge", sent automatically later |
| Same entry sent twice by the offline queue | `client_id` makes saving idempotent, never a duplicate |
| No speech API key at all | the phone uses Chrome's built-in speech recognition, or the worker types |

## Safety and trust features (the weak spots, and how they are closed)

- **Append-only, enforced by the database.** SQLite triggers abort any `UPDATE`/`DELETE` on entries, contractor responses, phone-number changes and share logs. Corrections are new rows that point to the old one.
- **Tamper evidence.** Every entry is hash-chained (SHA-256) to the worker's previous entry. The proof sheet shows "no tampering" or the exact entry where the chain breaks. The worker can run the check from Settings.
- **Contractor's mistaken tap is not final.** He can change his answer; the full history (e.g. "ग़लत → हाँ") is shown to both sides.
- **Corrected entry, old link.** If the worker corrected an entry, the contractor's old link says "ये एंट्री बदल दी गई है" and sends him to the new one. Answers on the old version are refused.
- **Self-confirmation flag.** If a "contractor" reply comes from the worker's own phone and network, it is marked "⚠️ मज़दूर के ही फ़ोन से" on the proof sheet.
- **Phone-number changes are logged** and shown on the proof sheet, so a worker can't quietly point confirmations to his own second SIM.
- **Bulk "all correct" never overrides a dispute.**
- **Secret links.** Every confirmation link is a 144-bit random token. Worker device tokens are stored only as SHA-256 hashes. The shareable proof sheet never contains confirmation tokens.
- **No leaks through links.** `Referrer-Policy: no-referrer`, strict Content-Security-Policy (no inline scripts), `X-Frame-Options: DENY`, all user text rendered with `textContent` (no XSS).
- **Server re-validates everything.** The conversation state lives on the phone, so the server sanitises it every turn and re-validates every entry (dates, amounts, hours, ownership) before saving.
- **Rate limits** on contractor answers, link lookups, sign-ups and speech requests; max 20 answers per entry.
- **Workers are isolated.** A worker can only see and change his own contractors and entries.
- **The minimum wage check never warns wrongly.** It uses the lowest legal rate in the state (Gujarat, unskilled, Zone II: Rs 441 basic + Rs 72.50 special allowance = Rs 513.50 a day, 1 Oct 2026 to 31 Mar 2027). A half day or fewer hours get the matching share; overtime is not guessed. Change `MIN_DAILY_WAGE` for another state or the next revision, or set it to 0 to turn the check off.

---

## How it works

```
 Phone (worker)                         Server (FastAPI)                         Contractor
 ──────────────                         ────────────────                         ──────────
 hold mic → record (webm/opus)
   ├─ <0.5s / silent → "Awaaz saaf nahi aayi"
   └─ POST /api/transcribe  ───────────► speech-to-text API (Groq Whisper)
                                         └─ hallucination filter
 POST /api/turn {text, state} ─────────► dialog.step()
                                           ├─ understand.extract()
                                           │    ├─ rule parser (numbers, names, dates, intents)
                                           │    └─ language model (JSON) → validated by rules
                                           ├─ ask missing piece / double-check / read back
                                           └─ queries answered from the ledger
 speak reply (hi-IN) + show big card
 "Haan" → POST /api/entries ───────────► validate → append entry (hash-chained, GPS, words)
 WhatsApp share (wa.me, Hindi) ─────────────────────────────────────────────────► /c/<token>
                                         POST /api/c/<token>/respond ◄──────────── Haan / Galat (+ his version)
                                         GET  /api/payroll/<token>   ◄──────────── weekly payroll
 "Hisaab bhejo" → /p/<token> (printable proof, Save as PDF)
```

### Project structure
```
app/
  main.py        HTTP routes, security headers, rate limits, pages
  dialog.py      conversation state machine (ask / check / read-back / fix)
  understand.py  merges language model + rules, keeps the model honest
  parser.py      rule-based intent, contractor, site, date, hours, wage, advance
  numbers.py     spoken numbers (Hindi/English/regional, dhai/dedh/sawa/saadhe/paune), phone numbers
  names.py       honorific stripping, Roman display names, fuzzy matching
  translit.py    Devanagari / Gujarati / Bengali / Telugu → Roman
  textnorm.py    spelling folding for Hinglish ("paanch" = "panch")
  ledger.py      entries, corrections, responses, statuses, balances, answers, payroll, proof, hash chain
  db.py          SQLite schema + append-only triggers
  llm.py         speech-to-text and language model clients (OpenAI-compatible)
  messages.py    every sentence the server says, in 6 languages (Hindi: Roman for screen, Devanagari for speech)
  money.py, timeutil.py, security.py, config.py
Dockerfile, docker-compose.yml   one-command start
static/
  index.html, app.js       worker app
  confirm.html/.js         contractor entry page
  payroll.html/.js         contractor weekly payroll
  hisaab.html/.js          printable proof sheet
  i18n.js                  every word the pages show, in 6 languages
  common.js, style.css, sw.js (offline shell), manifest.webmanifest, icon.svg
scripts/seed.py            two weeks of realistic demo data
tests/                     181 pytest tests (test_languages.py covers all six languages)
```

### Money
All money is stored as **integer paise**. Balance per contractor:

```
balance = agreed wages − advances − payments      (over active entries only)
```

An entry stops being active when a later entry corrects or cancels it. Struck-through rows are shown but never counted.

---

## Run locally without Docker

Needs Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                 # add your Groq key (free) to STT_API_KEY and LLM_API_KEY
python -m scripts.seed --reset       # demo data, prints the demo links
uvicorn app.main:app --reload
```

Open the "Worker app" link the seed printed, e.g. `http://localhost:8000/?restore=demo-ramesh-2026`.

- On a laptop: hold the mic button, or hold the **Space bar**.
- Without any key: everything still works. Speech falls back to Chrome's built-in recognition, or type in the box under the prompt. The rule parser handles understanding.
- On a phone: the mic and GPS need HTTPS. Use the Render deploy below, or a tunnel such as `cloudflared tunnel --url http://localhost:8000`.

Get a free Groq key at console.groq.com. The same key works for both `STT_API_KEY` and `LLM_API_KEY`.

### Tests
```bash
pytest
```
Covers the number parser (Hinglish, Devanagari, fraction words, regional words, phone numbers), the field parser (word order, missing fields, dates, honorifics), the full dialog (missing pieces, suspicious amounts, Nahi-fix-one-field, cancel, tampered state, model hallucinations), the ledger (balance maths, paise precision, append-only triggers, hash-chain tamper detection, 48-hour rule, corrections, disputes, payroll) and the HTTP API end to end. Tests never call real APIs.

## Deploy to Render (free)

1. Push this folder to a GitHub repo.
2. On render.com: **New → Blueprint**, pick the repo. `render.yaml` sets everything up.
   (Or **New → Web Service**: build `pip install -r requirements.txt`, start
   `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips "*"`.)
3. In the service's **Environment** tab set `STT_API_KEY` and `LLM_API_KEY`.
4. Open `https://<your-app>.onrender.com/?restore=demo-ramesh-2026`.

Notes on the free tier, so there are no surprises on demo day:
- The free disk is **not persistent**: data resets on every deploy/restart. `SEED_ON_START=1` reloads the demo data automatically. For real use, attach a Render Disk and set `DB_PATH` to it, or move to Postgres.
- Free services sleep after ~15 minutes idle; the first request takes ~30–50 seconds. Open the app a minute before you present.

## How to demo

See **[DEMO_SCRIPT.md](DEMO_SCRIPT.md)** for a 2-minute script.

Seed data: worker **Ramesh Kumar** with three contractors.
- **Sharma** (Baner): 7 days, mostly confirmed (green), one dispute (red, both versions), one ₹2,000 payment.
- **Verma** (Wakad): this week, sent but no reply for over 48 hours (yellow).
- **Gupta** (Hinjewadi): one corrected entry (old row struck through) and one cancelled.
- A second worker, **Suresh**, also works for Sharma, so Sharma's payroll page shows two workers.

---

## Design decisions (for judges' questions)

**Why does the worker own the record, not the contractor?**
The worker is the one who gets cheated and the one with time at the end of the day. If the contractor had to enter data, it would never happen. Confirmation is one tap for him, and the payroll page gives him a reason to tap.

**Why push-to-talk and not always listening?**
Construction sites are loud. Push-to-talk means we only hear what the worker meant to say, saves data, and gives a clear start/end for the "too short / too quiet" checks.

**Why both a language model and a rule parser?**
The model understands messy, code-mixed speech much better. The rules never go down, cost nothing and never invent anything. We use the model for understanding and the rules as a fact-checker: a rupee amount the model returns must appear among the numbers the worker actually said, or the worker is asked to confirm it out loud. Names must appear in the sentence. Dates are computed by our calendar code, never by the model.

**Why read back everything, and confirm twice for big amounts?**
Speech recognition will mishear "paanch sau" as "paanch hazaar" sometimes. A wrong entry sent to a contractor destroys trust in the whole system. One extra "Haan" is cheap.

**Why is the conversation state kept on the phone?**
The server stays simple and stateless; a conversation survives an app restart; and every dialog path is a pure function we can unit-test. The server never trusts that state: it sanitises it every turn and re-validates the final entry.

**Why let the contractor have a different language from the worker?**
Migrant work is the norm: a Telugu worker on a Gujarati contractor's site, a Bengali worker in Mumbai. If the confirmation arrives in a language the contractor can't read, he won't tap anything, and the record stays yellow. So each side reads in his own language, and the proof sheet carries English for anyone else.

**Why Devanagari for speech but Roman on screen?**
Hindi text-to-speech voices pronounce Devanagari correctly and mangle Roman Hinglish. On screen, Roman Hinglish is what most workers see in their own WhatsApp chats. The contractor's pages are in Devanagari Hindi.

**Why append-only + hash chain?**
This record may end up in front of a labour officer or a panchayat. "Nobody can quietly change it, not even the worker" is what makes it believable. A correction is visible as a correction.

**Why a 48-hour yellow status instead of "auto-confirmed"?**
Silence is not agreement. Yellow tells the worker to remind him now, while the day is still fresh, instead of finding out at the end of the month.

**Why SQLite?**
One file, zero setup, fast, and triggers give us database-level append-only. It is easy to move to Postgres later; the SQL is plain.

## Known limits (honest list)

- The contractor's phone number is not verified with an OTP; the same-device flag and the logged phone history reduce, but don't remove, the risk of a worker confirming his own entries.
- Speech quality on very noisy sites depends on the speech-to-text service.
- Translations were written for this project; a native speaker should proofread each language once. Telugu, Marathi, Gujarati and Bengali text-to-speech voices exist on Android Chrome but may be missing on some laptops, in which case the reply is still shown on screen.
- WhatsApp sending uses `wa.me` share links (the worker taps send). A WhatsApp Business API integration could send and remind automatically.
