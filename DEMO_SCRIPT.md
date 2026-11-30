# 2-minute demo script

**Before recording**
- Open the deployed app 1 minute early (Render free tier wakes up slowly).
- Phone (or Chrome in mobile view, 400px wide) with the worker app: `/?restore=demo-ramesh-2026&lang=hi` (the `lang=hi` skips the language picker; open plain `/` to show the picker)
- A second tab (or a second phone) for the contractor side.
- Volume up, so the spoken read-back is heard in the video.
- Seed data is fresh (`python -m scripts.seed --reset`, or a fresh Render deploy).

---

### 0:00 – 0:15 · The problem (talk over the home screen)
> "Crores of daily-wage workers in India agree their wage verbally and get advances in cash. Nothing is written. At the end of the week the contractor says *'tu toh 4 din hi aaya tha'*, and the worker has no proof. Most of them can't type. So we built a diary they can **speak** to."

Point at the cards: *"Ramesh works for three contractors. Green dots are days the contractor confirmed, yellow means no reply for 48 hours, red is a dispute."*

### 0:12 – 0:18 · Languages (show, don't explain)
On a fresh browser tab the first screen is the language picker: **हिन्दी · English · తెలుగు · मराठी · ગુજરાતી · বাংলা**.
> "The worker picks his language once. The app talks back in it, and the contractor gets his messages in his own language."

(If you have time at the end: pick తెలుగు, type *"ఈ రోజు శర్మ గారి సైట్‌లో 8 గంటలు పని చేశాను, 500 కూలి"*, and show the Telugu read-back. On the phone-number step, pick ગુજરાતી for the contractor and show the WhatsApp message in Gujarati.)

### 0:18 – 0:45 · Log a day by voice
Hold the mic and say:
> **"Aaj Khan bhai ki site pe 8 ghante kaam kiya, 500 tay hua, 200 advance mila."**

The app speaks: *"Naya naam. Khan ji, aaj 8 ghante, 500 rupaye tay, 200 advance. Sahi hai?"*

> "Notice it read everything back, and it noticed Khan is a new name."

Hold the mic: **"Nahi, advance 300 tha."** → read-back changes only the advance.

Tap **Haan**. It asks: *"Khan ji ka number boliye."*
Hold the mic: **"Nau aath ek do teen chaar paanch chhe saat aath."**
Tap **WhatsApp pe bhejo** → show the Hindi message with the link.

### 0:45 – 1:10 · The contractor's side
Open the **Verma** contractor link from the seed output (or the link inside the WhatsApp message).
> "The contractor installs nothing. He just sees this, in Hindi."

Tap **ग़लत है** → change the wage → **भेजिए**. Then:
> "And if he tapped the wrong button by mistake, he can change his answer. Both answers stay in the history."

Tap **ग़लती से दबाया? जवाब बदलें** → **हाँ, सही है**. Shows *ग़लत → हाँ*.

Tap **अपने सभी मज़दूरों का हफ़्ते का हिसाब** → payroll page:
> "This is why the contractor uses it: one page with every worker's days and dues for the week."

### 1:10 – 1:35 · Questions and proof
Back on the worker app, hold the mic:
> **"Sharma ji ka kitna baaki hai?"** → *"Sharma ji ka 1,900 baaki hai. 6 din confirmed, 1 entry pe jhagda hai."*

> **"Hisaab bhejo."** → tap **Sharma ji ka hisaab** → the proof sheet.

> "Every row has the date, hours, wage, advance, GPS and time it was spoken, and the contractor's reply. The disputed day shows both versions. Nothing can be deleted: corrections appear as new rows, and every entry is hash-chained, so the sheet itself says 'no tampering'. Print or save as PDF for a labour officer."

> **Minimum wage.** With a new contractor, say **"Aaj Khan bhai ki site pe 8 ghante kaam kiya, 400 tay hua"** → *"Dhyan dijiye: is kaam ki sarkari nyuntam mazdoori 513.50 rupaye hai. Yeh 113.50 rupaye kam hai…"* (said once, when the rate is first set). Then open **Gupta ji → Hisaab / PDF**: the 450-rupee day is marked ⚠ and the shortfall is totalled.

> **Complaint letter.** On the proof sheet tap **📝 शिकायत पत्र** → a letter to the Labour Officer, already filled from the record. **Print / PDF** → page 1 is the letter, page 2 is the record. "From a voice note to a complaint a labour office can act on, in one tap."

### 1:35 – 1:50 · It doesn't break
- Tap the mic very briefly → *"Awaaz saaf nahi aayi, thoda paas aakar dobara boliye."*
- Type or say **"Sharma ji ki site pe pura din kaam kiya 5000 tay"** → *"Aapne 5,000 rupaye bola, sahi hai?"* (confirmed twice)
- (Optional) DevTools → Network → Offline, speak → *"Baad mein bhejenge"*, go online → **Ab likho**.

### 1:50 – 2:00 · Close
> "Mazdoori Diary: the worker owns the record, the contractor confirms it, and both sides stay honest. Just voice and WhatsApp, in the worker's own language."

---

**If something goes wrong live**
- Mic blocked → type the same sentence in the box under the prompt; everything else is identical.
- Speech API slow → the rule-based parser still understands typed Hinglish.
- Data looks messy after rehearsals → `python -m scripts.seed --reset` (locally) or redeploy (Render).
