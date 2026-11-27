/* Contractor's page: one entry, two big buttons. No login, no install.
   Every answer can be changed later (a mistaken tap is not final); every change is kept in history.
   Language: what the worker chose for this contractor, unless the contractor picks another one here. */
"use strict";

const token = tokenFromPath();
const root = document.getElementById("root");
let data = null;

function workC(e) {
  if (e.hours) return tc("hours", { h: daysText(e.hours) });
  return tc(e.day_part === "half" ? "half" : "full");
}

function summaryC(e) {
  if (e.kind === "payment") return tc("you_paid", { amt: rs(e.amount) });
  return `${workC(e)} · ${tc("tay", { amt: rs(e.wage) })} · ` + (e.advance ? tc("adv", { amt: rs(e.advance) }) : tc("no_adv"));
}

function proposalC(kind, p) {
  if (!p) return "";
  if (kind === "payment") return p.amount !== undefined ? tc("paid", { amt: rs(p.amount) }) : "";
  if (p.wage === 0) return tc("did_not_work") + (p.advance ? " · " + tc("adv_given", { amt: rs(p.advance) }) : "");
  const parts = [];
  if (p.hours) parts.push(tc("hours", { h: daysText(p.hours) })); else if (p.day_part) parts.push(tc(p.day_part === "half" ? "half" : "full"));
  if (p.wage !== undefined) parts.push(tc("tay", { amt: rs(p.wage) }));
  if (p.advance !== undefined) parts.push(tc("adv", { amt: rs(p.advance) }));
  return parts.join(" · ");
}

function detailCard(e) {
  const rows = [
    [tc("k_day"), e.date_label],
    e.kind === "payment" ? [tc("k_money"), tc("you_paid", { amt: rs(e.amount) })] : [tc("k_work"), workC(e)],
    e.kind === "work" ? [tc("k_tay"), rs(e.wage)] : null,
    e.kind === "work" ? [tc("k_adv"), e.advance ? rs(e.advance) : tc("none")] : null,
    e.site ? [tc("k_site"), e.site] : null,
  ].filter(Boolean);
  const map = mapLink(e);
  return h("div", { class: "card" },
    h("h2", { text: tc("wrote", { w: data.worker_name }) }),
    data.original ? h("div", { class: "notice card small", text: tc("fix_before", { x: `${data.original.date_label} · ${summaryC({ kind: e.kind, ...data.original })}` }) }) : null,
    h("div", { class: "fields" }, rows.map(([k, v], i) => h("div", { class: "field" + (i === 0 || (i === rows.length - 1 && rows.length % 2 === 0) ? " wide" : "") },
      h("span", { class: "k", text: k }), h("span", { class: "v", text: v })))),
    h("div", { class: "muted small", text: tc("recorded", { t: localTime(e.recorded_at) }) }),
    map ? h("a", { class: "small", href: map, target: "_blank", rel: "noopener noreferrer", text: tc("map") }) : null);
}

function answerCard(e) {
  const last = e.responses.length ? e.responses[e.responses.length - 1] : null;
  if (!last) return null;
  const ok = last.response === "confirm";
  return h("div", { class: "card notice " + (ok ? "ok" : "bad") },
    h("div", { class: "prompt", text: tc(ok ? "said_yes" : "said_no") }),
    !ok && last.proposed ? h("div", { text: tc("your_version", { x: proposalC(e.kind, last.proposed) }) }) : null,
    !ok && last.note ? h("div", { text: `“${last.note}”` }) : null,
    h("div", { class: "muted small", text: localTime(last.at) }),
    e.responses.length > 1 ? h("div", { class: "muted small", text: tc("changed", { list: e.responses.map((r) => tc(r.response === "confirm" ? "a_yes" : "a_no")).join(" → ") }) }) : null,
    h("button", { class: "btn ghost mt", type: "button", style: { width: "100%" }, onclick: () => render(true) }, tc("change")));
}

function buttons() {
  return h("div", { class: "card" },
    h("div", { class: "prompt", text: tc("question") }),
    h("div", { class: "row" },
      h("button", { class: "btn yes big", type: "button", onclick: () => send("confirm") }, tc("btn_yes")),
      h("button", { class: "btn no big", type: "button", onclick: disputeForm }, tc("btn_no"))));
}

function disputeForm() {
  const e = data.entry;
  const form = h("form", { class: "card" });
  form.appendChild(h("div", { class: "prompt", text: tc("what_right") }));
  const wage = h("input", { class: "inp", type: "number", inputmode: "numeric", min: "0", value: e.wage });
  const adv = h("input", { class: "inp", type: "number", inputmode: "numeric", min: "0", value: e.advance });
  const hours = h("input", { class: "inp", type: "number", inputmode: "decimal", min: "0.5", max: "24", step: "0.5", value: e.hours || "" });
  const amount = h("input", { class: "inp", type: "number", inputmode: "numeric", min: "0", value: e.amount });
  const note = h("textarea", { class: "inp", maxlength: "500", placeholder: tc("note_ph") });
  let mode = e.hours ? "hours" : e.day_part === "half" ? "half" : "full";
  if (e.kind === "work") {
    const opts = [["hours", tc("seg_hours")], ["full", tc("seg_full")], ["half", tc("seg_half")], ["none", tc("seg_none")]];
    const seg = h("div", { class: "seg", style: { flexWrap: "wrap" } });
    const wageBox = h("div", {}, h("label", { class: "lbl", text: tc("q_wage") }), wage);
    const paint = () => {
      [...seg.children].forEach((b, i) => b.classList.toggle("on", opts[i][0] === mode));
      hours.classList.toggle("hidden", mode !== "hours");
      wageBox.classList.toggle("hidden", mode === "none");
    };
    opts.forEach(([k, label]) => seg.appendChild(h("button", { class: "btn small", type: "button", onclick: () => { mode = k; paint(); } }, label)));
    form.append(h("label", { class: "lbl", text: tc("q_work") }), seg, hours, wageBox, h("label", { class: "lbl", text: tc("q_adv") }), adv);
    paint();
  } else {
    form.append(h("label", { class: "lbl", text: tc("q_amt") }), amount);
  }
  form.append(h("label", { class: "lbl", text: tc("q_note") }), note,
    h("div", { class: "row mt" },
      h("button", { class: "btn ghost", type: "button", onclick: () => render(true) }, tc("back")),
      h("button", { class: "btn no", type: "submit" }, tc("submit"))));
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    let proposed;
    if (e.kind === "work") {
      proposed = { advance: Number(adv.value || 0) };
      if (mode === "none") proposed.wage = 0;
      else {
        proposed.wage = Number(wage.value || 0);
        if (mode === "hours") proposed.hours = Number(hours.value); else proposed.day_part = mode;
      }
    } else proposed = { amount: Number(amount.value || 0) };
    send("dispute", proposed, note.value.trim());
  });
  root.textContent = "";
  root.append(detailCard(e), form);
}

async function send(response, proposed, note) {
  try {
    await getJSON(`/api/c/${encodeURIComponent(token)}/respond`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Lang": CURRENT_LANG },
      body: JSON.stringify({ response, proposed: proposed || null, note: note || null }),
    });
    toast(tc(response === "confirm" ? "thanks" : "sent_reply"));
    await load();
  } catch (err) {
    if (err.data && err.data.new_token) { location.href = `/c/${err.data.new_token}`; return; }
    toast(err.message);
  }
}

function render(changing) {
  document.title = tc("title");
  root.textContent = "";
  const e = data.entry;
  if (data.cancelled) {
    root.append(detailCard(e), h("div", { class: "card notice", text: tc("cancelled") }));
  } else if (data.new_token) {
    root.append(detailCard(e), h("div", { class: "card notice" },
      h("div", { class: "prompt", text: tc("replaced") }),
      h("a", { class: "btn brand mt", style: { width: "100%" }, href: `/c/${data.new_token}` }, tc("see_new"))));
  } else {
    root.append(detailCard(e));
    const ans = answerCard(e);
    if (ans && !changing) root.append(ans); else root.append(buttons());
  }
  if (data.payroll_token) {
    root.append(h("a", { class: "btn ghost mt", style: { width: "100%" }, href: `/payroll/${data.payroll_token}` }, tc("payroll_link")));
  }
  root.append(h("p", { class: "muted small center mt", text: tc("footer") }));
}

async function load() {
  try {
    data = await getJSON(`/api/c/${encodeURIComponent(token)}`);
    setLang(contractorLang(data.lang));
    mountLangSelect(() => render(false));
    render(false);
  } catch (err) {
    setLang(contractorLang(null));
    root.textContent = "";
    root.append(h("div", { class: "card notice bad", text: err.status === 404 ? tc("bad_link") : err.message }));
  }
}

load();
