/* One-page printable proof sheet for one worker + one contractor.
   Labels are in the chosen language with English beside them, so a labour officer can read it too.
   "Save as PDF" from the browser print dialog turns it into a PDF. */
"use strict";

const token = tokenFromPath();
const root = document.getElementById("root");
let proof = null;
let letterOpen = new URLSearchParams(location.search).get("letter") === "1";

const STATUS_PF = { confirmed: "st_confirmed", disputed: "st_disputed", no_reply: "st_pf_no_reply", sent: "st_sent",
  not_sent: "st_not_sent", cancelled: "st_cancelled", superseded: "st_superseded" };

function en(key, vars) { return fill(C.en[key], vars); }
/* "दिन / Days" (just "Days" when the page is already English) */
function bi(key, vars) { return CURRENT_LANG === "en" ? en(key, vars) : `${tc(key, vars)} / ${en(key, vars)}`; }

function workCell(e) {
  if (e.kind === "payment") return bi("pf_payment");
  if (e.kind === "void") return bi("pf_void");
  const w = e.hours ? tc("hours", { h: daysText(e.hours) }) : tc(e.day_part === "half" ? "half" : "full");
  return w + (e.site ? ` (${e.site})` : "");
}

function replyCell(e) {
  if (!e.responses.length) return "—";
  const last = e.responses[e.responses.length - 1];
  const parts = [];
  if (last.response === "confirm") parts.push(last.via === "accepted" ? tc("pf_accepted") : `${tc("a_yes")} (${localTime(last.at)})`);
  else {
    let v = tc("pf_wrong");
    const p = last.proposed || {};
    const bits = [];
    if (p.wage === 0) bits.push(tc("did_not_work"));
    else {
      if (p.hours) bits.push(tc("hours", { h: daysText(p.hours) })); else if (p.day_part) bits.push(tc(p.day_part === "half" ? "half" : "full"));
      if (p.wage !== undefined) bits.push(tc("tay", { amt: rs(p.wage) }));
    }
    if (p.advance !== undefined) bits.push(tc("adv", { amt: rs(p.advance) }));
    if (p.amount !== undefined) bits.push(tc("paid", { amt: rs(p.amount) }));
    if (bits.length) v += ": " + bits.join(", ");
    if (last.note) v += ` — “${last.note}”`;
    parts.push(v);
  }
  if (e.responses.length > 1) parts.push(tc("pf_times", { n: e.responses.length }));
  if (last.same_device) parts.push(tc("pf_same"));
  return parts.join(" ");
}

function enDate(iso) {
  const d = new Date(iso.length === 10 ? iso + "T00:00:00" : iso);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

/* A complaint to the labour officer, always in English (the language the office files in),
   filled from the same totals as the sheet below, which is attached to it when printed. */
function letter(d, link) {
  const s = d.summary;
  const active = d.entries.filter((e) => e.kind === "work" && e.status !== "superseded" && e.status !== "cancelled");
  const dates = active.map((e) => e.date).sort();
  const c = d.contractor;
  const who = c.name + (c.phone ? ` (phone +91 ${c.phone})` : "");
  const period = dates.length ? (dates[0] === dates[dates.length - 1] ? `on ${enDate(dates[0])}` :
    `between ${enDate(dates[0])} and ${enDate(dates[dates.length - 1])}`) : "";
  const due = s.balance_paise > 0;
  const asks = [];
  if (due) asks.push(`the balance due of ${rsPaise(s.balance_paise)}`);
  if (s.min_short_paise) asks.push(`the difference from the legal minimum wage (${rsPaise(s.min_short_paise)})`);
  const li = (text) => h("li", { text });
  return h("section", { class: "letter" },
    h("p", { class: "small muted noprint", text: tc("pf_letter_hint") }),
    h("p", {}, "To,", h("br"), "The Labour Officer / Assistant Labour Commissioner,", h("br"), "Office: ____________________________________"),
    h("p", {}, h("b", { text: `Subject: Complaint about unpaid wages: ${d.worker.name} against ${c.name}` })),
    h("p", { text: "Sir / Madam," }),
    h("p", { text: `I, ${d.worker.name}, worked for ${who}${period ? " " + period : ""}. ` +
      "I recorded each day of work by voice in Mazdoori Diary on the same day, with the time and location, " +
      "and every entry was sent to the contractor on WhatsApp to confirm or correct." }),
    h("ul", {},
      li(`Days worked: ${daysText(s.days)} (confirmed by the contractor: ${daysText(s.days_confirmed)}; ` +
         `awaiting reply: ${daysText(s.days_waiting)}; disputed: ${daysText(s.days_disputed)})`),
      li(`Wages agreed: ${rsPaise(s.wages_paise)}`),
      li(`Received so far (advances and payments): ${rsPaise(s.advances_paise + s.payments_paise)}`),
      li(due ? `Balance still due: ${rsPaise(s.balance_paise)}` : `Balance due: ${rsPaise(Math.max(0, s.balance_paise))}`),
      s.min_short_paise ? li(`On ${s.below_min} day(s) the agreed wage was below the legal minimum wage of ${rs(d.min_wage)} a day` +
        (d.min_wage_note ? ` (${d.min_wage_note})` : "") + `. Shortfall: ${rsPaise(s.min_short_paise)}.`) : null),
    h("p", { text: `The day-by-day record is attached. It can also be checked online at ${link}. ` +
      (d.chain_ok ? "Record check: no tampering found (every entry is linked to the one before it)."
        : "Record check: the record shows a break; please see the attached sheet.") }),
    h("p", { text: asks.length ? `I request you to help me recover ${asks.join(" and ")}.` : "I request you to look into this matter." }),
    h("p", {}, "Yours faithfully,", h("br"), `Name: ${d.worker.name}`, h("br"),
      "Signature / thumb impression: ____________________", h("br"), "Phone: ____________________", h("br"),
      `Date: ${enDate(new Date().toISOString().slice(0, 10))}`));
}

function render() {
  const d = proof;
  document.title = bi("pf_title");
  root.textContent = "";
  const s = d.summary;
  const link = location.href.split("?")[0];
  const parts = [
    h("div", { class: "row noprint", style: { marginBottom: "12px" } },
      h("button", { class: "btn brand", type: "button", onclick: () => window.print() }, "🖨 Print / PDF"),
      h("a", { class: "btn wa", href: `https://wa.me/?text=${encodeURIComponent(tc("pf_share", { w: d.worker.name, c: withHon(d.contractor.name), link }))}`, target: "_blank", rel: "noopener" }, "WhatsApp"),
      h("button", { class: "btn" + (letterOpen ? " on" : ""), type: "button", id: "letterBtn", "aria-pressed": String(letterOpen),
        onclick: () => { letterOpen = !letterOpen; render(); if (letterOpen) window.scrollTo({ top: 0, behavior: "smooth" }); } }, tc("pf_letter"))),
    letterOpen ? letter(d, link) : null,
    h("h1", { text: bi("pf_title") }),
    h("div", {}, h("b", { text: bi("pf_worker") + ": " }), d.worker.name),
    h("div", {}, h("b", { text: bi("pf_contractor") + ": " }), `${d.contractor.name}` + (d.contractor.phone ? ` · +91 ${d.contractor.phone}` : "")),
    d.phone_history.length > 1 ? h("div", { class: "small muted", text: bi("pf_phone_changed") + ": " + d.phone_history.map((p) => `${p.old_phone || "—"} → ${p.new_phone} (${localTime(p.created_at)})`).join("; ") }) : null,
    h("div", { class: "small muted", text: `${bi("pf_prepared")}: ${localTime(d.prepared_at)}` }),
    h("div", { class: "small", style: { color: d.chain_ok ? "var(--ok)" : "var(--bad)", fontWeight: "700" }, text: tc(d.chain_ok ? "pf_ok" : "pf_bad") }),
    h("div", { class: "totals" },
      h("div", {}, bi("pf_days"), h("b", { text: daysText(s.days) })),
      h("div", {}, bi("pf_wages"), h("b", { text: rsPaise(s.wages_paise) })),
      h("div", {}, bi("pf_got"), h("b", { text: rsPaise(s.advances_paise + s.payments_paise) })),
      h("div", {}, bi(s.balance_paise >= 0 ? "pf_due" : "pf_over"), h("b", { text: rsPaise(Math.abs(s.balance_paise)) }))),
    h("div", { class: "small mt", text: tc("pf_sub", { c: daysText(s.days_confirmed), w: daysText(s.days_waiting), d: s.disputed }) }),
    s.min_short_paise ? h("div", { class: "small mt", style: { color: "var(--bad)", fontWeight: "700" },
      text: tc("pf_min_line", { n: s.below_min, rate: rs(d.min_wage), amt: rsPaise(s.min_short_paise) }) +
        (CURRENT_LANG !== "en" ? " / " + en("pf_min_line", { n: s.below_min, rate: rs(d.min_wage), amt: rsPaise(s.min_short_paise) }) : "") }) : null];
  root.append(...parts.filter(Boolean));

  const heads = ["#", bi("th_date"), bi("th_work"), bi("th_tay"), bi("th_adv"), bi("th_paid"), bi("th_status"), bi("th_reply"),
    bi("th_gps"), bi("th_rec"), bi("th_code")];
  const table = h("table", { class: "ledger" }, h("thead", {}, h("tr", {}, heads.map((x) => h("th", { text: x })))));
  const tbody = h("tbody");
  for (const e of d.entries) {
    const old = e.status === "superseded" || e.status === "cancelled";
    const map = mapLink(e);
    tbody.append(h("tr", { class: old ? "old" : "" },
      h("td", { text: String(e.id) + (e.corrects_id ? ` (${tc("pf_fix", { id: e.corrects_id })})` : "") }),
      h("td", { text: e.date_label }),
      h("td", { text: workCell(e) }),
      h("td", { class: "num" + (e.below_min && !old ? " low" : ""), title: e.below_min && !old ? bi("pf_min_mark") : null,
        text: e.kind === "work" ? rs(e.wage) + (e.below_min && !old ? " ⚠" : "") : "" }),
      h("td", { class: "num", text: e.kind === "work" && e.advance ? rs(e.advance) : "" }),
      h("td", { class: "num", text: e.kind === "payment" ? rs(e.amount) : "" }),
      h("td", { text: tc(STATUS_PF[e.status] || "st_sent") + (e.superseded_by ? ` → #${e.superseded_by}` : "") }),
      h("td", { text: replyCell(e) }),
      h("td", {}, map ? h("a", { href: map, target: "_blank", rel: "noopener noreferrer", text: `${e.lat.toFixed(4)}, ${e.lon.toFixed(4)}` }) : "—"),
      h("td", { text: localTime(e.recorded_at) }),
      h("td", { text: e.hash })));
  }
  table.append(tbody);
  root.append(h("div", { class: "tablewrap" }, table), h("p", { class: "small muted mt", text: tc("pf_note") }));
  if (CURRENT_LANG !== "en") root.append(h("p", { class: "small muted", text: en("pf_note") }));
}

(async () => {
  try {
    proof = await getJSON(`/api/proof/${encodeURIComponent(token)}`);
    // the proof sheet follows the worker's language unless the link asks for another one
    const q = new URLSearchParams(location.search).get("lang");
    setLang(q && LANG_CODES.includes(q) ? q : proof.lang);
    mountLangSelect(render);
    render();
  } catch (err) {
    setLang(contractorLang(null));
    root.textContent = err.status === 404 ? tc("bad_link") : err.message;
  }
})();
