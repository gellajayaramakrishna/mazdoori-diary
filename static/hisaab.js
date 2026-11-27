/* One-page printable proof sheet for one worker + one contractor.
   Labels are in the chosen language with English beside them, so a labour officer can read it too.
   "Save as PDF" from the browser print dialog turns it into a PDF. */
"use strict";

const token = tokenFromPath();
const root = document.getElementById("root");
let proof = null;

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

function render() {
  const d = proof;
  document.title = bi("pf_title");
  root.textContent = "";
  const s = d.summary;
  const link = location.href.split("?")[0];
  const parts = [
    h("div", { class: "row noprint", style: { marginBottom: "12px" } },
      h("button", { class: "btn brand", type: "button", onclick: () => window.print() }, "🖨 Print / PDF"),
      h("a", { class: "btn wa", href: `https://wa.me/?text=${encodeURIComponent(tc("pf_share", { w: d.worker.name, c: withHon(d.contractor.name), link }))}`, target: "_blank", rel: "noopener" }, "WhatsApp")),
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
    h("div", { class: "small mt", text: tc("pf_sub", { c: daysText(s.days_confirmed), w: daysText(s.days_waiting), d: s.disputed }) })];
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
      h("td", { class: "num", text: e.kind === "work" ? rs(e.wage) : "" }),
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
