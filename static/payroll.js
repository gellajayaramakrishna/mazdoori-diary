/* Contractor's weekly payroll: every worker who logged work with his phone number,
   days and money for the week, with one-tap "all correct" for entries still waiting. */
"use strict";

const token = tokenFromPath();
const root = document.getElementById("root");
let week = new URLSearchParams(location.search).get("week") || "";
let data = null;

const STATUS_C = { confirmed: "st_confirmed", disputed: "st_disputed", no_reply: "st_no_reply", sent: "st_sent",
  not_sent: "st_not_sent", cancelled: "st_cancelled", superseded: "st_superseded" };

function shiftWeek(iso, days) {
  const d = new Date(iso + "T00:00:00");
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function label(iso) {
  return new Date(iso + "T00:00:00").toLocaleDateString(langMeta().tts, { day: "numeric", month: "short" });
}

function entryLine(e) {
  const work = e.hours ? tc("hours", { h: daysText(e.hours) }) : tc(e.day_part === "half" ? "half" : "full");
  const what = e.kind === "payment" ? tc("you_paid", { amt: rs(e.amount) }) :
    `${work} · ${rs(e.wage)}` + (e.advance ? ` · ${tc("adv", { amt: rs(e.advance) })}` : "");
  const old = e.status === "superseded" || e.status === "cancelled";
  return h("div", { class: "entry" + (old ? " old" : "") },
    h("div", { class: "line1" }, h("span", { text: `${e.date_label} · ${what}` }), h("span", { class: "badge " + e.color, text: tc(STATUS_C[e.status] || "st_sent") })),
    old ? null : h("a", { class: "small", href: `/c/${e.token}`, text: tc(e.status === "confirmed" || e.status === "disputed" ? "see_change" : "answer_it") }));
}

async function confirmAll(w) {
  try {
    const r = await getJSON(`/api/payroll/${encodeURIComponent(token)}/confirm`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ contractor_id: w.contractor_id, week: data.week_start }),
    });
    toast(tc("n_confirmed", { n: r.confirmed }));
    load();
  } catch (err) { toast(err.message); }
}

function render() {
  document.title = tc("pr_title");
  const titleEl = document.querySelector(".top .logo");
  if (titleEl) titleEl.textContent = tc("pr_title");
  root.textContent = "";
  root.append(h("div", { class: "card" },
    h("div", { class: "row noprint" },
      h("button", { class: "btn small", type: "button", onclick: () => { week = shiftWeek(data.week_start, -7); load(); } }, tc("prev")),
      h("button", { class: "btn small", type: "button", onclick: () => { week = shiftWeek(data.week_start, 7); load(); } }, tc("next"))),
    h("div", { class: "prompt mt", text: tc("pr_range", { who: data.contractor_name ? withHon(data.contractor_name) : tc("your"), a: label(data.week_start), b: label(data.week_end) }) }),
    h("div", { class: "totals" },
      h("div", {}, tc("workers"), h("b", { text: String(data.workers.filter((w) => w.week.days || w.week.payments_paise).length) })),
      h("div", {}, tc("week_wages"), h("b", { text: rsPaise(data.week_wages_paise) })),
      h("div", {}, tc("total_due"), h("b", { text: rsPaise(data.total_due_paise) })),
      h("div", {}, tc("number"), h("b", { text: `••••${data.phone_last4}` })))));
  if (!data.workers.length) {
    root.append(h("div", { class: "card muted", text: tc("no_week") }));
    return;
  }
  for (const w of data.workers) {
    const s = w.week, o = w.overall;
    const waiting = w.entries.filter((e) => ["sent", "no_reply", "not_sent"].includes(e.status)).length;
    root.append(h("div", { class: "card" },
      h("div", { class: "line1", style: { display: "flex", justifyContent: "space-between" } },
        h("span", { class: "prompt", text: w.worker.name }),
        h("span", { class: "prompt", text: rsPaise(Math.max(o.balance_paise, 0)) })),
      h("div", { class: "muted", text: tc("week_line", { d: daysText(s.days), w: rsPaise(s.wages_paise), p: rsPaise(s.advances_paise + s.payments_paise), due: rsPaise(o.balance_paise) }) }),
      h("div", { class: "dots mt" }, w.entries.filter((e) => e.color !== "none").map((e) => h("span", { class: "dot " + e.color }))),
      h("div", { class: "mt" }, w.entries.map(entryLine)),
      waiting ? h("button", { class: "btn yes mt noprint", type: "button", style: { width: "100%" }, onclick: () => confirmAll(w) }, tc("all_ok", { n: waiting })) : null,
      waiting ? h("div", { class: "muted small noprint", text: tc("all_ok_note") }) : null));
  }
}

async function load() {
  try {
    data = await getJSON(`/api/payroll/${encodeURIComponent(token)}` + (week ? `?week=${encodeURIComponent(week)}` : ""));
    if (!document.querySelector(".langsel")) { setLang(contractorLang(data.lang)); mountLangSelect(render); }
    render();
  } catch (err) {
    setLang(contractorLang(null));
    root.textContent = "";
    root.append(h("div", { class: "card notice bad", text: err.status === 404 ? tc("bad_link") : err.message }));
  }
}

document.getElementById("printBtn").addEventListener("click", () => window.print());
load();
