/* Shared helpers for every page. All text goes in through textContent, never innerHTML,
   so a contractor typing "<script>" in his note can't run code on the worker's phone. */
"use strict";

/* The server log prints http://0.0.0.0:8000, but browsers only allow the microphone on localhost
   or https. Opened at 0.0.0.0, move to the same page on localhost so the mic works. */
if (location.hostname === "0.0.0.0") {
  location.replace(location.href.replace("//0.0.0.0", "//localhost"));
}

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
      else el.setAttribute(k, v === true ? "" : String(v));
    }
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.appendChild(typeof kid === "string" || typeof kid === "number" ? document.createTextNode(String(kid)) : kid);
  }
  return el;
}

function indianGroup(n) {
  const neg = n < 0;
  let s = String(Math.abs(Math.trunc(n)));
  if (s.length > 3) {
    let head = s.slice(0, -3);
    const tail = s.slice(-3);
    const parts = [];
    while (head.length > 2) { parts.unshift(head.slice(-2)); head = head.slice(0, -2); }
    if (head) parts.unshift(head);
    s = parts.join(",") + "," + tail;
  }
  return (neg ? "-" : "") + s;
}

/* rupees may be fractional (paise); show paise only when present */
function rs(rupees) {
  const paise = Math.round(Number(rupees || 0) * 100);
  const sign = paise < 0 ? "-" : "";
  const abs = Math.abs(paise);
  const whole = Math.floor(abs / 100), rem = abs % 100;
  return sign + "₹" + indianGroup(whole) + (rem ? "." + String(rem).padStart(2, "0") : "");
}
function rsPaise(p) { return rs((p || 0) / 100); }

function daysText(x) { return Number.isInteger(x) ? String(x) : String(Number(x.toFixed(2))); }

function workText(e, hindi) {
  if (e.kind === "payment") return hindi ? "पैसे दिए" : "Paisa diya";
  if (e.kind === "void") return hindi ? "हटाया" : "Hataya";
  if (e.hours) return hindi ? `${daysText(e.hours)} घंटे` : `${daysText(e.hours)} ghante`;
  if (e.day_part === "half") return hindi ? "आधा दिन" : "Aadha din";
  return hindi ? "पूरा दिन" : "Pura din";
}

function localTime(iso) {
  try {
    return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
  } catch (_) { return iso; }
}

function mapLink(e) {
  if (e.lat === null || e.lat === undefined) return null;
  return `https://www.google.com/maps?q=${e.lat},${e.lon}`;
}

function toast(text, ms) {
  const old = document.querySelector(".toast");
  if (old) old.remove();
  const t = h("div", { class: "toast", role: "status", text });
  document.body.appendChild(t);
  setTimeout(() => t.remove(), ms || 3200);
}

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  let data = null;
  try { data = await r.json(); } catch (_) { data = null; }
  if (!r.ok) {
    const err = new Error((data && data.message) || "Kuch gadbad hui");
    err.status = r.status; err.data = data;
    throw err;
  }
  return data;
}

function tokenFromPath() {
  const parts = location.pathname.split("/").filter(Boolean);
  return parts[parts.length - 1] || "";
}
