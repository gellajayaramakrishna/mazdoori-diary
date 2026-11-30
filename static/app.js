/* Mazdoori Diary - worker app.
   Flow: hold mic -> record -> /api/transcribe -> /api/turn (dialog) -> read-back -> Haan -> /api/entries
   Offline: voice notes go to IndexedDB, finished entries go to a localStorage queue; both sync when online. */
"use strict";

const $ = (id) => document.getElementById(id);
const LS = { token: "md_token", queue: "md_queue", home: "md_home", name: "md_name", lang: "md_lang" };

const app = {
  token: localStorage.getItem(LS.token),
  config: { stt: true, llm: true },
  dstate: null,          // dialog state, round-tripped with the server
  convoStart: null,      // when this conversation started (ISO) - becomes the entry's recorded_at
  mode: "talk",          // talk | name | phone
  phoneFor: null,        // contractor waiting for a phone number
  position: null,        // last GPS fix
  busy: false,
  home: null,
};

/* ------------------------------------------------------------ small utils */

function uuid() {
  if (window.crypto && crypto.randomUUID) return crypto.randomUUID().replace(/-/g, "");
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

class NetError extends Error {}

/* yyyy-mm-dd in the phone's own time zone (toISOString alone is UTC and is wrong before 5:30 am in India) */
function localIso(offsetDays) {
  const t = Date.now() + (offsetDays || 0) * 864e5 - new Date().getTimezoneOffset() * 6e4;
  return new Date(t).toISOString().slice(0, 10);
}

async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (app.token) headers["X-Worker-Token"] = app.token;
  headers["X-Lang"] = CURRENT_LANG;  // the server answers in the worker's language
  let body = opts.body;
  if (body && !(body instanceof FormData)) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeout || 25000);
  let r;
  try {
    r = await fetch(path, { method: opts.method || (body ? "POST" : "GET"), headers, body, signal: ctrl.signal });
  } catch (e) {
    throw new NetError("offline");
  } finally {
    clearTimeout(timer);
  }
  let data = null;
  try { data = await r.json(); } catch (_) { data = null; }
  if (!r.ok) {
    const err = new Error((data && (data.message || data.say)) || t("err_generic"));
    err.status = r.status; err.data = data || {};
    if (r.status === 401 && path !== "/api/workers") { localStorage.removeItem(LS.token); app.token = null; showOnboarding(); }
    throw err;
  }
  return data;
}

/* ------------------------------------------------------------ speaking */

/* find a voice for the chosen language; phones without one still show the text */
function voiceFor(code) {
  if (!("speechSynthesis" in window)) return null;
  const tts = langMeta(code).tts, base = tts.split("-")[0];
  const vs = speechSynthesis.getVoices();
  return vs.find((v) => v.lang === tts) || vs.find((v) => v.lang && v.lang.replace("_", "-").startsWith(base)) || null;
}
if ("speechSynthesis" in window) { speechSynthesis.getVoices(); speechSynthesis.onvoiceschanged = () => speechSynthesis.getVoices(); }

function speak(text) {
  if (!text || !("speechSynthesis" in window)) return;
  try {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = langMeta().tts;
    const v = voiceFor();
    if (v) u.voice = v;
    u.rate = 0.95;
    speechSynthesis.speak(u);
  } catch (_) { /* speaking is a bonus, never a blocker */ }
}

/* show + speak a translated line: say(ts("key")) */
function sayT(key, vars, titleKey) { const m = ts(key, vars); show(m.say, m.speak, titleKey ? t(titleKey) : undefined); }

function show(say, speakText, title) {
  app.idle = false;
  $("prompt").textContent = say || "";
  if (title) $("talkTitle").textContent = title;
  speak(speakText || "");
}

/* ------------------------------------------------------------ location */

function requestLocation() {
  if (!("geolocation" in navigator)) return;
  if (app.position && Date.now() - app.position.at < 5 * 60 * 1000) return;
  navigator.geolocation.getCurrentPosition(
    (p) => { app.position = { lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy, at: Date.now() }; },
    () => {},
    { enableHighAccuracy: true, timeout: 8000, maximumAge: 5 * 60 * 1000 }
  );
}

/* ------------------------------------------------------------ offline storage */

const idb = {
  db: null,
  open() {
    if (this.db) return Promise.resolve(this.db);
    return new Promise((res, rej) => {
      if (!("indexedDB" in window)) return rej(new Error("no idb"));
      const req = indexedDB.open("mazdoori", 1);
      req.onupgradeneeded = () => req.result.createObjectStore("voice", { keyPath: "id" });
      req.onsuccess = () => { this.db = req.result; res(this.db); };
      req.onerror = () => rej(req.error);
    });
  },
  async tx(mode, fn) {
    const db = await this.open();
    return new Promise((res, rej) => {
      const t = db.transaction("voice", mode);
      const store = t.objectStore("voice");
      const out = fn(store);
      t.oncomplete = () => res(out && out.result !== undefined ? out.result : out);
      t.onerror = () => rej(t.error);
    });
  },
  add(note) { return this.tx("readwrite", (s) => s.put(note)); },
  all() { return this.tx("readonly", (s) => s.getAll()); },
  remove(id) { return this.tx("readwrite", (s) => s.delete(id)); },
};

function queue() { try { return JSON.parse(localStorage.getItem(LS.queue) || "[]"); } catch (_) { return []; } }
function setQueue(q) { localStorage.setItem(LS.queue, JSON.stringify(q)); renderBanner(); }

let flushing = false;
async function flushQueue() {
  if (flushing || !navigator.onLine || !app.token) return;
  flushing = true;
  let sent = 0;
  try {
    let q = queue();
    while (q.length) {
      const item = q[0];
      try {
        await api("/api/entries", { body: item });   // same client_id => server returns the same entry, never a duplicate
        sent += 1;
      } catch (e) {
        if (e instanceof NetError) break;
        if (e.status === 401) break;
        if (e.status === 429) break;
        // the server rejected it (e.g. bad date): keep a note so it is not lost silently
        const failed = JSON.parse(localStorage.getItem("md_failed") || "[]");
        failed.push({ item, error: e.message, at: new Date().toISOString() });
        localStorage.setItem("md_failed", JSON.stringify(failed.slice(-20)));
      }
      q = queue().slice(1);
      setQueue(q);
    }
  } finally {
    flushing = false;
  }
  if (sent) { toast(t("sent_old", { n: sent })); loadHome(); }
}

let bannerSeq = 0;
async function renderBanner() {
  const seq = ++bannerSeq;
  const q = queue();
  let notes = [];
  try { notes = await idb.all(); } catch (_) { notes = []; }
  if (seq !== bannerSeq) return;  // a newer render started while we waited; let it win
  const real = $("banner");
  const box = document.createElement("div");
  if (!navigator.onLine) {
    box.appendChild(h("div", { class: "card notice" }, t("offline_banner")));
  }
  if (q.length) {
    box.appendChild(h("div", { class: "card notice" }, t("queue_banner", { n: q.length })));
  }
  if (notes.length) {
    box.appendChild(h("div", { class: "card notice" },
      h("div", { text: t("notes_banner", { n: notes.length }) }),
      navigator.onLine ? h("button", { class: "btn brand small mt", type: "button", onclick: playNextNote }, t("write_now")) : null));
  }
  // the app runs without any API keys; say so plainly instead of failing silently
  if (!app.config.stt || !app.config.llm) {
    const parts = [];
    if (!app.config.stt) parts.push(t(browserRecognition() ? "key_stt_browser" : "key_stt_type"));
    if (!app.config.llm) parts.push(t("key_llm"));
    box.appendChild(h("div", { class: "card notice small", text: "🔑 " + parts.join(" · ") }));
  }
  const failed = JSON.parse(localStorage.getItem("md_failed") || "[]");
  if (failed.length) {
    box.appendChild(h("div", { class: "card notice bad" },
      h("div", { text: t("failed_banner", { n: failed.length, err: failed[failed.length - 1].error }) }),
      h("button", { class: "btn small mt", type: "button", onclick: () => { localStorage.removeItem("md_failed"); renderBanner(); } }, t("ok"))));
  }
  real.replaceChildren(...box.childNodes);
}

async function playNextNote() {
  let notes = [];
  try { notes = await idb.all(); } catch (_) { return; }
  if (!notes.length) return renderBanner();
  notes.sort((a, b) => a.recordedAt.localeCompare(b.recordedAt));
  const note = notes[0];
  setBusy(true, t("understanding_voice"));
  try {
    const text = await transcribe(note.blob, note.durationMs, note.voicedRatio);
    await idb.remove(note.id);
    renderBanner();
    resetConvo();
    app.convoStart = note.recordedAt;
    if (note.position) app.position = note.position;
    if (text) await handleText(text);
  } catch (e) {
    if (e instanceof NetError) toast(t("no_net_later"));
    else toast(e.message);
  } finally {
    setBusy(false);
  }
}

/* ------------------------------------------------------------ recording */

const rec = { stream: null, ctx: null, analyser: null, recorder: null, chunks: [], t0: 0, frames: 0, voiced: 0, raf: 0,
  recognition: null, recognized: "", interim: "", recError: "", peak: 0, floor: 1 };

function pickMime() {
  if (!window.MediaRecorder) return "";
  for (const m of ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"]) {
    if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) return m;
  }
  return "";
}

function browserRecognition() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function useBrowserSpeech() {
  return !app.config.stt && browserRecognition();
}

async function startRecording() {
  if (app.busy || rec.recorder || rec.recognition) return;
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  requestLocation();
  if (!app.convoStart) app.convoStart = new Date().toISOString();
  $("mic").classList.add("rec");
  $("micLabel").textContent = t("recording");

  if (useBrowserSpeech()) {
    const R = browserRecognition();
    const r = new R();
    r.lang = langMeta().tts; r.interimResults = true; r.continuous = true; r.maxAlternatives = 1;
    rec.recognized = ""; rec.interim = ""; rec.recError = "";
    rec.t0 = performance.now();
    r.onresult = (ev) => {
      let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) rec.recognized += " " + ev.results[i][0].transcript;
        else interim += ev.results[i][0].transcript;
      }
      rec.interim = interim;  // if the finger lifts before Chrome finalises, the interim words are still used
    };
    r.onerror = (ev) => { rec.recError = ev.error || "error"; };
    rec.recognition = r;
    try { r.start(); } catch (_) { /* already started */ }
    return;
  }

  if (!navigator.mediaDevices || !window.MediaRecorder) {
    micIdle();
    sayT("no_mic");
    return;
  }
  try {
    if (!rec.stream || !rec.stream.active) {
      rec.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    }
  } catch (e) {
    micIdle();
    sayT("mic_perm");
    return;
  }
  // the finger may already have lifted while the permission prompt was open
  if (!$("mic").classList.contains("rec")) return;

  rec.chunks = []; rec.frames = 0; rec.voiced = 0; rec.peak = 0; rec.floor = 1;
  const mime = pickMime();
  rec.recorder = new MediaRecorder(rec.stream, mime ? { mimeType: mime } : undefined);
  rec.recorder.ondataavailable = (e) => { if (e.data && e.data.size) rec.chunks.push(e.data); };
  rec.recorder.start(250);
  rec.t0 = performance.now();

  try {
    rec.ctx = rec.ctx || new (window.AudioContext || window.webkitAudioContext)();
    if (rec.ctx.state === "suspended") await rec.ctx.resume();
    const src = rec.ctx.createMediaStreamSource(rec.stream);
    rec.analyser = rec.ctx.createAnalyser();
    rec.analyser.fftSize = 1024;
    src.connect(rec.analyser);
    const buf = new Float32Array(rec.analyser.fftSize);
    const loop = () => {
      if (!rec.analyser) return;
      rec.analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
      const rms = Math.sqrt(sum / buf.length);
      rec.frames += 1;
      // a frame "carries speech" when it is clearly above this mic's own background level,
      // so quiet laptop mics and loud phone mics are judged fairly
      rec.peak = Math.max(rec.peak, rms);
      if (rms > 0.0005) rec.floor = Math.min(rec.floor, rms);
      if (rms > Math.max(0.006, rec.floor * 3)) rec.voiced += 1;
      $("levelBar").style.width = Math.min(100, Math.round(rms * 400)) + "%";
      rec.raf = requestAnimationFrame(loop);
    };
    loop();
  } catch (_) { rec.analyser = null; }
}

function micIdle() {
  $("mic").classList.remove("rec");
  $("micLabel").textContent = t(app.mode === "phone" ? "mic_phone" : app.mode === "name" ? "mic_name" : "mic_talk");
  $("levelBar").style.width = "0";
}

async function stopRecording() {
  const wasRecording = $("mic").classList.contains("rec");
  micIdle();
  if (rec.recognition) {
    const r = rec.recognition;
    rec.recognition = null;
    const dur = performance.now() - rec.t0;
    await new Promise((res) => { r.onend = res; try { r.stop(); } catch (_) { res(); } setTimeout(res, 2500); });
    const text = (rec.recognized.trim() || rec.interim.trim());
    if (rec.recError === "not-allowed" || rec.recError === "service-not-allowed") return sayT("mic_perm");
    if (dur < 500 || !text) { whyUnclear(dur, null, rec.recError || "no words"); return sayT("unclear"); }
    return handleText(text);
  }
  if (!rec.recorder) return;
  const recorder = rec.recorder;
  rec.recorder = null;
  cancelAnimationFrame(rec.raf);
  rec.analyser = null;
  const durationMs = Math.round(performance.now() - rec.t0);
  const voicedRatio = rec.frames ? rec.voiced / rec.frames : 1;
  const blob = await new Promise((res) => {
    recorder.onstop = () => res(new Blob(rec.chunks, { type: recorder.mimeType || "audio/webm" }));
    try { recorder.stop(); } catch (_) { res(new Blob(rec.chunks)); }
  });
  if (!wasRecording) return;
  // push-to-talk noise guards, checked on the phone first so we don't waste data
  // only reject what is really too short or really silent; borderline clips go to the server
  const silent = rec.peak < 0.012 && voicedRatio < 0.03;
  if (durationMs < 500 || silent || blob.size < 1500) {
    whyUnclear(durationMs, rec.peak, durationMs < 500 ? "too short" : "too quiet");
    return sayT("unclear");
  }
  if (!navigator.onLine) return saveVoiceNote(blob, durationMs, voicedRatio);
  setBusy(true, t("listening"));
  try {
    const text = await transcribe(blob, durationMs, voicedRatio);
    if (text) await handleText(text);
  } catch (e) {
    if (e instanceof NetError) return saveVoiceNote(blob, durationMs, voicedRatio);
    if (e.status === 503) {
      app.config.stt = false;
      renderBanner();
      sayT(browserRecognition() ? "stt_off_browser" : "stt_off_type");
    } else {
      show(e.message, "");
    }
  } finally {
    setBusy(false);
  }
}

async function transcribe(blob, durationMs, voicedRatio) {
  const fd = new FormData();
  const ext = (blob.type || "").includes("mp4") ? "m4a" : (blob.type || "").includes("ogg") ? "ogg" : "webm";
  fd.append("audio", blob, `speech.${ext}`);
  fd.append("duration_ms", String(durationMs));
  fd.append("voiced_ratio", String(voicedRatio.toFixed(3)));
  fd.append("lang", CURRENT_LANG);
  const r = await api("/api/transcribe", { body: fd, timeout: 30000 });
  if (r.unclear) { whyUnclear(durationMs, rec.peak, r.reason || "no words"); show(r.say, r.speak); return ""; }
  return r.text;
}

async function saveVoiceNote(blob, durationMs, voicedRatio) {
  try {
    await idb.add({ id: uuid(), blob, durationMs, voicedRatio, recordedAt: app.convoStart || new Date().toISOString(), position: app.position });
    resetConvo();
    sayT("note_saved", null, "title_later");
  } catch (_) {
    sayT("note_fail");
  }
  renderBanner();
}

/* one muted line under the prompt: why the recording was not used (duration, loudness, reason) */
function whyUnclear(ms, peak, reason) {
  const parts = [`⏱ ${(ms / 1000).toFixed(1)}s`];
  if (peak !== null && peak !== undefined) parts.push(`🔊 ${Math.min(100, Math.round(peak * 400))}%`);
  parts.push(reason);
  $("heard").textContent = "(" + parts.join(" · ") + ")";
}

function setBusy(on, label) {
  app.busy = on;
  $("mic").classList.toggle("busy", on);
  if (on && label) $("micLabel").textContent = label;
  if (!on) micIdle();
}

/* ------------------------------------------------------------ conversation */

function resetConvo() {
  app.dstate = null;
  app.convoStart = null;
  $("panel").textContent = "";
  $("heard").textContent = "";
  $("talkTitle").textContent = t("title_talk");
}

async function handleText(text, quiet) {
  text = (text || "").trim();
  if (!text) return;
  // a tapped chip sends a fixed Hinglish phrase; only show what the worker himself said or typed
  if (!quiet) $("heard").textContent = `🗣 “${text}”`;
  if (app.mode === "name") return finishOnboarding(text);
  if (app.mode === "phone") return submitPhone(text);
  if (!app.convoStart) app.convoStart = new Date().toISOString();
  if (!navigator.onLine) {
    // the read-back was already agreed field by field, so a "Haan" can be saved on the phone and sent later
    if (app.dstate && app.dstate.mode === "confirm" && /^(haan|han|ha|haa|yes|ok|sahi|हाँ|हां|అవును|हो|હા|হ্যাঁ)/i.test(text)) {
      return saveEntry({ intent: app.dstate.intent, draft: app.dstate.draft, transcripts: app.dstate.transcripts || [] });
    }
    return sayT("offline_hint");
  }
  setBusy(true, t("thinking"));
  try {
    const r = await api("/api/turn", { body: { text, state: app.dstate, recorded_at: app.convoStart } });
    await renderReply(r);
  } catch (e) {
    show(e instanceof NetError ? t("net_retry") : e.message, "");
  } finally {
    setBusy(false);
  }
}

const FIELD_ICONS = { contractor: "👤", date: "📅", hours: "⏱", wage: "💰", advance: "💵", amount: "💰", site: "📍" };
const fieldLabel = (f) => t("f_" + f);

function fieldValue(f, d) {
  if (f === "contractor") return withHon(d.contractor || "?") + (d.is_new ? " " + t("v_new") : "");
  if (f === "date") {
    const iso = d.date;
    if (iso === localIso(0)) return t("v_today");
    if (iso === localIso(-1)) return t("v_yesterday");
    return iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "?";
  }
  if (f === "hours") return d.hours ? t("v_hours", { h: daysText(d.hours) }) : t(d.day_part === "half" ? "v_half" : "v_full");
  if (f === "advance") return d.advance ? rs(d.advance) : t("v_none");
  if (f === "site") return d.site || "";
  return d[f] !== null && d[f] !== undefined ? rs(d[f]) : "?";
}

function sendQuick(text) { return () => handleText(text, true); }

function yesNoButtons() {
  return h("div", { class: "row mt" },
    h("button", { class: "btn yes big", type: "button", onclick: sendQuick("haan") }, t("yes")),
    h("button", { class: "btn no big", type: "button", onclick: sendQuick("nahi") }, t("no")));
}

function chips(list) {
  return h("div", { class: "chips" }, list.map(([label, text]) => h("button", { class: "chip", type: "button", onclick: sendQuick(text) }, label)));
}

function cancelChip() {
  return h("div", { class: "chips" }, h("button", { class: "chip", type: "button", onclick: () => {
    resetConvo(); sayT("cancelled");
  } }, t("cancel")));
}

async function renderReply(r) {
  app.dstate = r.state;
  const panel = $("panel");
  panel.textContent = "";
  const input = $("typeInput");
  input.setAttribute("inputmode", r.expect === "number" ? "numeric" : "text");
  input.placeholder = t(r.expect === "number" ? "ph_rupees" : r.expect === "name" ? "ph_name" : "ph_default");

  if (r.action === "save") return saveEntry(r);

  window.scrollTo({ top: 0, behavior: "smooth" });
  show(r.say, r.speak, t({ confirm: "title_confirm", check: "title_check", ask: "title_ask", query: "title_answer", hisaab: "title_hisaab" }[r.action] || "title_talk"));

  if (r.action === "confirm") {
    const d = r.draft;
    const fields = r.intent === "payment" ? ["contractor", "date", "amount"] : ["contractor", "date", "hours", "wage", "advance"];
    if (d.site) fields.push("site");
    // answer buttons first so they are never hidden under the mic; the details below can be tapped to fix
    panel.appendChild(yesNoButtons());
    panel.appendChild(h("div", { class: "muted small mt", text: t("fix_hint") }));
    panel.appendChild(h("div", { class: "fields" }, fields.map((f, i) => h("button", {
      // name gets a full row; the rest pair up, and a leftover last box spans the row
      class: "field" + (f === "contractor" || (i === fields.length - 1 && (fields.length - 1) % 2 === 1) ? " wide" : ""),
      type: "button", "aria-label": t("fix_aria", { f: fieldLabel(f) }),
      onclick: f === "site" ? null : async () => {
        try { renderReply(await api("/api/turn/fix", { body: { state: app.dstate, field: f } })); } catch (e) { toast(e.message); }
      },
    }, h("span", { class: "k", text: `${FIELD_ICONS[f]} ${fieldLabel(f)}` }), h("span", { class: "v", text: fieldValue(f, d) }),
       f === "site" ? null : h("span", { class: "edit", text: t("edit_mark") })))));
    panel.appendChild(cancelChip());
    return;
  }
  if (r.action === "check" || r.expect === "yes_no") { panel.appendChild(yesNoButtons()); panel.appendChild(cancelChip()); return; }
  if (r.action === "query") { resetConvoKeepPanel(); return; }
  if (r.action === "hisaab") {
    resetConvoKeepPanel();
    (r.targets || []).forEach((tg) => panel.appendChild(h("a", { class: "btn brand mt", style: { width: "100%" }, href: `/p/${tg.proof_token}?lang=${CURRENT_LANG}`, target: "_blank", rel: "noopener" }, t("hisaab_of", { name: withHon(tg.name) }))));
    return;
  }
  if (r.action === "done") { resetConvoKeepPanel(); return; }
  // chip labels are in the worker's language; what they send is a fixed phrase the server always understands
  if (r.expect === "intent") panel.appendChild(chips([[t("c_work"), "kaam likhna hai"], [t("c_pay"), "paisa mila"]]));
  else if (r.expect === "hours") panel.appendChild(chips([[t("c_full"), "pura din"], [t("c_half"), "aadha din"], [t("c_h8"), "8 ghante"], [t("c_h10"), "10 ghante"]]));
  else if (r.expect === "date") panel.appendChild(chips([[t("c_today"), "aaj"], [t("c_yest"), "kal"], [t("c_dby"), "parson"]]));
  else if (r.expect === "field") panel.appendChild(chips([[t("c_name"), "naam"], [t("c_money"), "paise"], [t("c_hrs"), "ghante"], [t("c_adv"), "advance"], [t("c_day"), "tarikh"]]));
  else if (r.expect === "name" && app.home && app.home.contractors.length) {
    panel.appendChild(chips(app.home.contractors.slice(0, 6).map((c) => [`👤 ${withHon(c.name)}`, `${c.name} ji`])));
  }
  if (r.state && r.state.mode !== "idle") panel.appendChild(cancelChip());
  if (r.expect === "number") input.focus();
}

function resetConvoKeepPanel() { app.dstate = null; app.convoStart = null; }

/* ------------------------------------------------------------ saving & sharing */

async function saveEntry(r) {
  const pos = app.position && Date.now() - app.position.at < 15 * 60 * 1000 ? app.position : null;
  const payload = {
    client_id: uuid(), intent: r.intent, draft: r.draft, transcripts: r.transcripts || [],
    lat: pos ? pos.lat : null, lon: pos ? pos.lon : null, accuracy: pos ? pos.accuracy : null,
    recorded_at: app.convoStart || new Date().toISOString(),
  };
  resetConvo();
  try {
    const res = await api("/api/entries", { body: payload });
    afterSaved(res);
  } catch (e) {
    if (e instanceof NetError || e.status >= 500) {
      setQueue(queue().concat([payload]));
      sayT("saved_offline", null, "title_later");
    } else {
      show(e.message, "", t("title_retry"));
    }
  }
}

function waButton(share, label) {
  const ids = share.entry_ids || (share.entry_id ? [share.entry_id] : []);
  return h("a", {
    class: "btn wa big mt", style: { width: "100%" }, href: share.wa, target: "_blank", rel: "noopener",
    onclick: () => { api("/api/shared", { body: { entry_ids: ids } }).then(loadHome).catch(() => {}); },
  }, label || t("wa_send"));
}

function afterSaved(res) {
  loadHome();
  const panel = $("panel");
  panel.textContent = "";
  if (res.needs_phone) {
    app.mode = "phone";
    app.phoneFor = res.contractor;
    micIdle();
    show(res.say, res.speak, t("title_phone"));
    phonePanel(res.contractor);
    $("typeInput").focus();
    return;
  }
  if (res.created === false) show(t("dup_saved"), "", t("title_saved"));
  else sayT("saved_share", null, "title_saved");
  if (res.share) panel.appendChild(waButton(res.share));
}

async function submitPhone(text) {
  if (!app.phoneFor) { app.mode = "talk"; return; }
  setBusy(true, t("checking_number"));
  try {
    const res = await api(`/api/contractors/${app.phoneFor.id}/phone`, { body: { phone: text, lang: app.phoneLang || CURRENT_LANG } });
    const name = app.phoneFor.name;
    app.mode = "talk"; app.phoneFor = null;
    $("typeInput").setAttribute("inputmode", "text");
    $("typeInput").placeholder = t("ph_default");
    const panel = $("panel");
    panel.textContent = "";
    const p = res.contractor.phone;
    sayT("phone_ok", { name: withHon(name), name_s: withHonSpoken(name), p: `${p.slice(0, 5)} ${p.slice(5)}` }, "title_phone_ok");
    if (res.share) panel.appendChild(waButton(res.share));
    loadHome();
  } catch (e) {
    const d = e.data || {};
    show(d.say || e.message, d.speak || "", t("title_phone_retry"));
  } finally {
    setBusy(false);
  }
}

/* ------------------------------------------------------------ home */

async function loadHome() {
  if (!app.token) return;
  try {
    app.home = await api("/api/me");
    localStorage.setItem(LS.home, JSON.stringify(app.home));
  } catch (e) {
    if (!(e instanceof NetError)) return;
    try { app.home = JSON.parse(localStorage.getItem(LS.home) || "null"); } catch (_) { app.home = null; }
  }
  renderHome();
  if (app.idle && app.mode === "talk" && !app.dstate) setIdlePrompt();  // the name is known now
}

function renderHome() {
  const box = $("cards");
  box.textContent = "";
  if (!app.home) return;
  $("who").textContent = app.home.worker.name;
  $("listTitle").textContent = t("my_contractors");
  const cs = app.home.contractors;
  if (!cs.length) {
    box.appendChild(h("div", { class: "card muted", text: t("empty_home") }));
    return;
  }
  for (const c of cs) {
    const s = c.summary;
    const bal = s.balance_paise;
    const waitingTxt = [];
    if (s.disputed) waitingTxt.push(t("n_disputed", { n: s.disputed }));
    if (s.no_reply) waitingTxt.push(t("n_noreply", { n: s.no_reply }));
    else if (s.waiting) waitingTxt.push(t("n_waiting", { n: s.waiting }));
    box.appendChild(h("div", { class: "card ccard", role: "button", tabindex: "0", onclick: (ev) => { if (!ev.target.closest("a,button")) openContractor(c.id); } },
      h("div", {}, h("div", { class: "name", text: withHon(c.name) }),
        h("div", { class: "meta", text: t("days_work", { d: daysText(s.days) }) + (waitingTxt.length ? " · " + waitingTxt.join(", ") : "") })),
      h("div", {}, h("div", { class: "owed" + (bal < 0 ? " neg" : ""), text: rsPaise(Math.abs(bal)) }),
        h("div", { class: "meta", style: { textAlign: "right" }, text: t(bal > 0 ? "owed_due" : bal < 0 ? "owed_over" : "owed_even") })),
      h("div", { class: "dots", "aria-label": "status" }, s.dots.map((d) => h("span", { class: "dot " + d }))),
      h("div", { class: "actions" },
        h("a", { class: "btn small ghost", href: `/p/${c.proof_token}?lang=${CURRENT_LANG}`, target: "_blank", rel: "noopener" }, t("btn_hisaab")),
        c.phone && s.waiting ? h("button", { class: "btn small ghost", type: "button", onclick: () => remind(c) }, t("btn_remind")) : null,
        !c.phone ? h("button", { class: "btn small ghost", type: "button", onclick: () => askPhone(c) }, t("btn_number")) : null)));
  }
}

/* phone capture: note + which language the contractor's messages go in + "later" */
function phonePanel(c) {
  app.mode = "phone"; app.phoneFor = c;
  app.phoneLang = c.lang || CURRENT_LANG;
  micIdle();
  const panel = $("panel");
  panel.textContent = "";
  $("typeInput").setAttribute("inputmode", "tel");
  $("typeInput").placeholder = t("ph_phone");
  panel.appendChild(h("div", { class: "muted small", text: t("phone_note") }));
  panel.appendChild(h("div", { class: "lbl", text: t("contractor_lang_q") }));
  const row = h("div", { class: "chips" });
  const paint = () => [...row.children].forEach((b) => b.classList.toggle("on", b.dataset.code === app.phoneLang));
  LANGS.forEach((l) => row.appendChild(h("button", { class: "chip", type: "button", "data-code": l.code, onclick: () => { app.phoneLang = l.code; paint(); } }, l.native)));
  panel.appendChild(row);
  paint();
  panel.appendChild(h("div", { class: "chips" }, h("button", { class: "chip", type: "button", onclick: () => {
    app.mode = "talk"; app.phoneFor = null; micIdle(); panel.textContent = "";
    $("typeInput").setAttribute("inputmode", "text"); $("typeInput").placeholder = t("ph_default");
    sayT("later_msg");
  } }, t("later"))));
}

function askPhone(c) {
  sayT("ask_phone", { name: withHon(c.name), name_s: withHonSpoken(c.name) }, "title_phone");
  phonePanel(c);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function remind(c) {
  try {
    const r = await api(`/api/contractors/${c.id}/reminder`);
    openShareSheet(r, t("remind_title", { name: withHon(c.name) }));
  } catch (e) { toast(e.message); }
}

/* ------------------------------------------------------------ sheets (contractor detail, edit, share, settings) */

function openSheet(title, ...content) {
  const s = $("sheet");
  s.textContent = "";
  s.appendChild(h("header", { class: "top" },
    h("button", { class: "iconbtn", type: "button", "aria-label": t("wapas"), onclick: closeSheet }, "←"),
    h("span", { class: "logo", text: title }), h("span", { class: "spacer" })));
  s.appendChild(h("div", { class: "wrap" }, ...content));
  s.classList.remove("hidden");
  s.scrollTop = 0;
}
function closeSheet() { $("sheet").classList.add("hidden"); $("sheet").textContent = ""; }

function openShareSheet(share, title) {
  openSheet(title || "WhatsApp",
    h("div", { class: "card" }, h("h2", { text: t("msg_will_go") }), h("div", { style: { whiteSpace: "pre-wrap" }, text: share.text })),
    waButton(share));
}

function workLabel(e) {
  if (e.hours) return t("v_hours", { h: daysText(e.hours) });
  return t(e.day_part === "half" ? "v_half" : "v_full");
}

function entrySummary(e) {
  if (e.kind === "payment") return t("e_paid", { amt: rs(e.amount) });
  if (e.kind === "void") return t("e_void");
  return `${workLabel(e)} · ${t("e_tay", { amt: rs(e.wage) })}` + (e.advance ? ` · ${t("e_adv", { amt: rs(e.advance) })}` : "");
}

function proposalText(kind, p) {
  if (!p) return "";
  if (kind === "payment") return p.amount !== undefined ? t("p_paid", { amt: rs(p.amount) }) : "";
  if (p.wage === 0) return t("p_none") + (p.advance ? ` · ${t("e_adv", { amt: rs(p.advance) })}` : "");
  const parts = [];
  if (p.hours) parts.push(t("v_hours", { h: daysText(p.hours) })); else if (p.day_part) parts.push(t(p.day_part === "half" ? "v_half" : "v_full"));
  if (p.wage !== undefined) parts.push(t("e_tay", { amt: rs(p.wage) }));
  if (p.advance !== undefined) parts.push(t("e_adv", { amt: rs(p.advance) }));
  return parts.join(" · ");
}

const STATUS_KEY = { confirmed: "st_confirmed", disputed: "st_disputed", no_reply: "st_no_reply", sent: "st_sent",
  not_sent: "st_not_sent", cancelled: "st_cancelled", superseded: "st_superseded" };

async function openContractor(id) {
  let det;
  try { det = await api(`/api/contractors/${id}`); } catch (e) { return toast(e instanceof NetError ? t("no_net") : e.message); }
  const c = det.contractor, s = det.summary;
  const list = h("div", { class: "card" });
  const entries = det.entries.slice().reverse();
  for (const e of entries) {
    const old = e.status === "superseded" || e.status === "cancelled";
    const last = e.responses.length ? e.responses[e.responses.length - 1] : null;
    const box = h("div", { class: "entry" + (old ? " old" : "") },
      h("div", { class: "line1" }, h("span", { text: `${e.date_label} · ${entrySummary(e)}` }),
        h("span", { class: "badge " + e.color, text: tc(STATUS_KEY[e.status] || "st_sent") })),
      h("div", { class: "line2", text: [e.site ? `📍 ${e.site}` : null, `🕑 ${localTime(e.recorded_at)}`, e.lat !== null ? t("gps") : null,
        e.reason === "accepted_dispute" ? t("accepted_label") : e.corrects_id ? t("fix_label") : null, `#${e.hash}`].filter(Boolean).join(" · ") }));
    if (e.responses.length > 1) box.appendChild(h("div", { class: "line2", text: t("changed_answer", { list: e.responses.map((r) => t(r.response === "confirm" ? "ans_yes" : "ans_no")).join(" → ") }) }));
    if (last && last.same_device) box.appendChild(h("div", { class: "warnline", text: t("same_device") }));
    if (e.below_min && !old) box.appendChild(h("div", { class: "warnline", text: t("e_below_min", { min: rs(e.min_due), short: rs(e.min_short) }) }));
    if (e.status === "disputed" && last) {
      box.appendChild(h("div", { class: "versions" },
        h("div", { class: "version" }, h("b", { text: t("mine") }), entrySummary(e)),
        h("div", { class: "version theirs" }, h("b", { text: t("theirs") }), proposalText(e.kind, last.proposed) || "—", last.note ? h("div", { text: `“${last.note}”` }) : null)));
    }
    if (!old) {
      const acts = h("div", { class: "row mt" });
      if (e.status === "disputed" && last && last.proposed) acts.appendChild(h("button", { class: "btn small yes", type: "button", onclick: () => acceptDispute(e, c) }, t("accept_theirs")));
      acts.appendChild(h("button", { class: "btn small", type: "button", onclick: () => openEdit(e, c) }, t("edit")));
      acts.appendChild(h("button", { class: "btn small", type: "button", onclick: () => shareEntry(e, c) }, t(e.status === "not_sent" ? "send" : "resend")));
      acts.appendChild(cancelButton(e, c));
      box.appendChild(acts);
    }
    list.appendChild(box);
  }
  // which language this contractor's WhatsApp messages and pages are in
  const langRow = h("div", { class: "chips" });
  LANGS.forEach((l) => langRow.appendChild(h("button", { class: "chip" + ((c.lang || CURRENT_LANG) === l.code ? " on" : ""), type: "button", onclick: async () => {
    try { await api(`/api/contractors/${c.id}/lang`, { body: { lang: l.code } }); toast(t("lang_changed")); openContractor(c.id); } catch (err) { toast(err.message); }
  } }, l.native)));
  openSheet(withHon(c.name),
    h("div", { class: "card" },
      h("div", { class: "totals" },
        h("div", {}, t("t_work"), h("b", { text: t("t_days", { d: daysText(s.days) }) })),
        h("div", {}, t("t_tay"), h("b", { text: rsPaise(s.wages_paise) })),
        h("div", {}, t("t_got"), h("b", { text: rsPaise(s.advances_paise + s.payments_paise) })),
        h("div", {}, t(s.balance_paise >= 0 ? "t_due" : "t_over"), h("b", { text: rsPaise(Math.abs(s.balance_paise)) }))),
      s.min_short_paise ? h("div", { class: "warnline mt", text: t("min_short_total", { n: s.below_min, amt: rsPaise(s.min_short_paise) }) }) : null,
      h("div", { class: "row mt" },
        h("a", { class: "btn brand small", href: `/p/${c.proof_token}?lang=${CURRENT_LANG}`, target: "_blank", rel: "noopener" }, t("hisaab_pdf")),
        h("button", { class: "btn small", type: "button", onclick: () => { closeSheet(); askPhone(c); } }, c.phone ? `📞 ${c.phone}` : t("add_number"))),
      c.phone ? h("div", { class: "lbl", text: t("c_lang_label") }) : null, c.phone ? langRow : null),
    entries.length ? list : h("div", { class: "card muted", text: t("no_entries") }));
}

function cancelButton(e, c) {
  let armed = false;
  const b = h("button", { class: "btn small no", type: "button" }, t("remove"));
  b.addEventListener("click", async () => {
    if (!armed) { armed = true; b.textContent = t("remove_confirm"); setTimeout(() => { armed = false; b.textContent = t("remove"); }, 4000); return; }
    try {
      await api(`/api/entries/${e.id}/cancel`, { body: { client_id: uuid() } });
      toast(t("removed_toast"));
      loadHome(); openContractor(c.id);
    } catch (err) { toast(err.message); }
  });
  return b;
}

async function acceptDispute(e, c) {
  try {
    await api(`/api/entries/${e.id}/accept`, { body: { client_id: uuid() } });
    toast(t("accepted_toast"));
    loadHome(); openContractor(c.id);
  } catch (err) { toast(err.message); }
}

async function shareEntry(e, c) {
  try {
    const r = await api(`/api/entries/${e.id}/share`);
    if (r.needs_phone) { closeSheet(); askPhone(r.contractor); return; }
    openShareSheet(r, t("send_to", { name: withHon(c.name) }));
  } catch (err) { toast(err.message); }
}

function openEdit(e, c) {
  const todayIso = localIso(0);
  const form = h("form", { class: "card" });
  const dateInp = h("input", { class: "inp", type: "date", value: e.date, max: todayIso, required: true });
  form.appendChild(h("label", { class: "lbl", text: t("e_day") })); form.appendChild(dateInp);
  let mode = e.hours ? "hours" : e.day_part === "half" ? "half" : "full";
  const hoursInp = h("input", { class: "inp", type: "number", inputmode: "decimal", min: "0.5", max: "24", step: "0.5", value: e.hours || "" });
  const wageInp = h("input", { class: "inp", type: "number", inputmode: "numeric", min: "1", value: e.wage || "" });
  const advInp = h("input", { class: "inp", type: "number", inputmode: "numeric", min: "0", value: e.advance || 0 });
  const amtInp = h("input", { class: "inp", type: "number", inputmode: "numeric", min: "1", value: e.amount || "" });
  if (e.kind === "work") {
    const seg = h("div", { class: "seg" });
    const opts = [["hours", t("seg_hours")], ["full", t("seg_full")], ["half", t("seg_half")]];
    const paint = () => { [...seg.children].forEach((b, i) => b.classList.toggle("on", opts[i][0] === mode)); hoursInp.classList.toggle("hidden", mode !== "hours"); };
    opts.forEach(([k, label]) => seg.appendChild(h("button", { class: "btn small", type: "button", onclick: () => { mode = k; paint(); } }, label)));
    form.append(h("label", { class: "lbl", text: t("e_work") }), seg, hoursInp,
      h("label", { class: "lbl", text: t("e_wage_q") }), wageInp,
      h("label", { class: "lbl", text: t("e_adv") }), advInp);
    paint();
  } else {
    form.append(h("label", { class: "lbl", text: t("e_amt_q") }), amtInp);
  }
  form.appendChild(h("p", { class: "muted small", text: t("edit_note") }));
  form.appendChild(h("button", { class: "btn brand big", type: "submit", style: { width: "100%" } }, t("edit_submit")));
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const draft = { date: dateInp.value, site: e.site };
    if (e.kind === "work") {
      if (mode === "hours") draft.hours = Number(hoursInp.value); else draft.day_part = mode;
      draft.wage = Number(wageInp.value); draft.advance = Number(advInp.value || 0);
    } else draft.amount = Number(amtInp.value);
    try {
      const r = await api(`/api/entries/${e.id}/correct`, { body: { client_id: uuid(), draft } });
      loadHome();
      if (r.share) openShareSheet(r.share, t("fix_send_title"));
      else { toast(t("fix_saved")); openContractor(c.id); }
    } catch (err) { toast(err.message); }
  });
  openSheet(t("edit_title"), h("div", { class: "card" }, h("b", { text: t("before") }), `${e.date_label} · ${entrySummary(e)}`), form);
}

function openSettings() {
  const backup = `${location.origin}/?restore=${encodeURIComponent(app.token || "")}`;
  const verify = h("div", { class: "muted mt" });
  const langRow = h("div", { class: "langgrid" });
  LANGS.forEach((l) => langRow.appendChild(h("button", { class: "langbtn" + (l.code === CURRENT_LANG ? " on" : ""), type: "button",
    onclick: () => { chooseLang(l.code, false); closeSheet(); openSettings(); toast(t("lang_changed")); } },
    h("span", { class: "native", text: l.native }), h("span", { class: "eng", text: l.english }))));
  openSheet(t("settings"),
    h("div", { class: "card" }, h("h2", { text: t("s_lang") }), langRow),
    h("div", { class: "card" }, h("h2", { text: t("s_name") }), h("div", { class: "prompt", text: (app.home && app.home.worker.name) || "" })),
    h("div", { class: "card" },
      h("h2", { text: t("backup_t") }),
      h("p", { text: t("backup_p") }),
      h("a", { class: "btn wa", href: `https://wa.me/?text=${encodeURIComponent(t("backup_msg") + backup)}`, target: "_blank", rel: "noopener", style: { width: "100%" } }, t("backup_btn"))),
    h("div", { class: "card" },
      h("h2", { text: t("check_t") }),
      h("p", { class: "small", text: t("check_p") }),
      h("button", { class: "btn small", type: "button", onclick: async () => {
        try { const r = await api("/api/verify"); verify.textContent = r.ok ? t("check_ok") : t("check_bad", { id: r.broken_at }); }
        catch (e) { verify.textContent = e.message; }
      } }, t("check_btn")), verify),
    h("div", { class: "card small muted", text: t(app.config.stt ? "stt_server" : "stt_phone") }));
}

/* ------------------------------------------------------------ language */

/* apply a language everywhere on this screen; remember it on the phone and on the server */
function chooseLang(code, greet) {
  setLang(code);
  localStorage.setItem(LS.lang, CURRENT_LANG);
  applyStaticText();
  if (app.token) api("/api/me/lang", { body: { lang: CURRENT_LANG } }).catch(() => {});
  renderBanner();
  renderHome();
  if (greet) speak(`${greeting().speak}! ` + ts("example").speak);
}

/* the resting prompt on the home screen: time-of-day greeting with the worker's name, then an example */
function setIdlePrompt() {
  const name = app.home && app.home.worker ? app.home.worker.name : "";
  const g = greeting().say;
  $("prompt").textContent = (name ? `${g}, ${withHon(name)}! ` : `${g}! `) + t("example");
  app.idle = true;
}

/* text that lives in index.html */
function applyStaticText() {
  $("talkTitle").textContent = t(app.mode === "name" ? "title_start" : "title_talk");
  if (app.mode === "talk" && !app.dstate) setIdlePrompt();
  $("typeInput").placeholder = t(app.mode === "name" ? "ph_myname" : app.mode === "phone" ? "ph_phone" : "ph_default");
  $("listTitle").textContent = t("my_contractors");
  micIdle();
}

/* first screen: big buttons, each language written in its own script */
function showLanguagePicker() {
  app.mode = "lang";
  $("listSection").classList.add("hidden");
  document.querySelector(".miczone").classList.add("hidden");
  $("typebox").classList.add("hidden");
  $("talkTitle").textContent = "🗣 " + LANGS.map((l) => W[l.code] ? W[l.code].pick_title : "").filter(Boolean).slice(0, 3).join(" · ");
  $("prompt").textContent = "";
  $("heard").textContent = "";
  const grid = h("div", { class: "langgrid" });
  LANGS.forEach((l) => grid.appendChild(h("button", { class: "langbtn", type: "button", "data-lang": l.code, onclick: () => {
    document.querySelector(".miczone").classList.remove("hidden");
    $("typebox").classList.remove("hidden");
    app.mode = "talk";
    chooseLang(l.code, !!app.token);  // a new worker is greeted once, by the name question
    $("panel").textContent = "";
    if (!app.token) showOnboarding();
    else { $("listSection").classList.remove("hidden"); resetConvo(); setIdlePrompt(); loadHome(); }
  } }, h("span", { class: "native", text: l.native }), h("span", { class: "eng", text: l.english }))));
  $("panel").replaceChildren(grid);
}

/* ------------------------------------------------------------ onboarding */

function showOnboarding() {
  app.mode = "name";
  $("listSection").classList.add("hidden");
  $("who").textContent = "";
  $("panel").textContent = "";
  sayT("welcome", { g: greeting() }, "title_start");
  $("typeInput").placeholder = t("ph_myname");
  if (app.config.demo_token) {
    $("panel").appendChild(h("button", { class: "btn ghost mt", type: "button", style: { width: "100%" }, onclick: () => {
      location.href = `/?restore=${encodeURIComponent(app.config.demo_token)}`;
    } }, t("demo_btn")));
  }
  micIdle();
}

const NAME_FILLERS = ["mera", "naam", "hai", "main", "mai", "hoon", "hu", "i", "am", "my", "name", "is", "मेरा", "नाम", "है",
  "मैं", "हूँ", "నా", "పేరు", "నేను", "माझं", "माझे", "नाव", "आहे", "मी", "મારું", "નામ", "છે", "હું", "আমার", "নাম", "আমি"];

async function finishOnboarding(text) {
  const name = text.replace(/[^\p{L}\p{M}\s.]/gu, " ")
    .split(/\s+/).filter((w) => w && !NAME_FILLERS.includes(w.toLowerCase()))
    .slice(0, 3).join(" ");
  if (!name) return sayT("name_unclear");
  setBusy(true, t("starting"));
  try {
    const r = await api("/api/workers", { body: { name, lang: CURRENT_LANG } });
    app.token = r.token;
    localStorage.setItem(LS.token, r.token);
    app.mode = "talk";
    $("listSection").classList.remove("hidden");
    $("typeInput").placeholder = t("ph_default");
    $("heard").textContent = "";
    sayT("hello", { name: r.worker.name }, "title_talk");
    loadHome();
  } catch (e) {
    show(e instanceof NetError ? t("first_net") : e.message, "");
  } finally {
    setBusy(false);
  }
}

/* ------------------------------------------------------------ wiring */

function updateNet() {
  $("netPill").classList.toggle("hidden", navigator.onLine);
  renderBanner();
  if (navigator.onLine) { flushQueue(); loadHome(); }
}

function wire() {
  const mic = $("mic");
  mic.addEventListener("pointerdown", (e) => { e.preventDefault(); try { mic.setPointerCapture(e.pointerId); } catch (_) {} startRecording(); });
  mic.addEventListener("pointerup", (e) => { e.preventDefault(); stopRecording(); });
  mic.addEventListener("pointercancel", () => stopRecording());
  mic.addEventListener("contextmenu", (e) => e.preventDefault());
  // desktop demo: hold Space
  let spaceDown = false;
  document.addEventListener("keydown", (e) => {
    if (e.code === "Space" && !spaceDown && app.mode !== "lang" && !["INPUT", "TEXTAREA", "BUTTON", "A", "SELECT"].includes(document.activeElement.tagName) && $("sheet").classList.contains("hidden")) {
      e.preventDefault(); spaceDown = true; startRecording();
    }
  });
  document.addEventListener("keyup", (e) => { if (e.code === "Space" && spaceDown) { e.preventDefault(); spaceDown = false; stopRecording(); } });
  $("typebox").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = $("typeInput").value.trim();
    $("typeInput").value = "";
    if (v) handleText(v);
  });
  $("menuBtn").addEventListener("click", () => { if (app.token) openSettings(); else if (app.mode !== "lang") showLanguagePicker(); });
  window.addEventListener("online", updateNet);
  window.addEventListener("offline", updateNet);
  document.addEventListener("visibilitychange", () => {
    // release the microphone when the app goes to the background
    if (document.hidden && rec.stream && !rec.recorder) { rec.stream.getTracks().forEach((t) => t.stop()); rec.stream = null; }
  });
  setInterval(flushQueue, 30000);
}

async function start() {
  const params = new URLSearchParams(location.search);
  if (params.get("restore")) {
    localStorage.setItem(LS.token, params.get("restore"));
    app.token = params.get("restore");
    history.replaceState(null, "", "/");
  }
  wire();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  try { app.config = await api("/api/config"); } catch (_) { /* offline: keep defaults */ }
  const saved = localStorage.getItem(LS.lang);
  if (params.get("lang") && LANG_CODES.includes(params.get("lang"))) localStorage.setItem(LS.lang, params.get("lang"));
  setLang(localStorage.getItem(LS.lang) || "hi");
  updateNet();
  if (!localStorage.getItem(LS.lang) && !saved) return showLanguagePicker();  // very first open: pick a language
  applyStaticText();
  if (!app.token) return showOnboarding();
  try { app.home = JSON.parse(localStorage.getItem(LS.home) || "null"); } catch (_) { app.home = null; }
  renderHome();
  loadHome();
  flushQueue();
}

start();
