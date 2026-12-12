// DAISY dashboard - research bot pages (Phase 6 scaffold, test site): the strategy list, the layered strategy
// card, the paper and live trackers side by side, and the live-trade form (admins only).
// Research, not a signal. Research, not advice.
import { $, api, post, esc, state, toast, num, pct, hero, section, table, kv, empty } from "./ui.js";

let after = null;
export function afterRender(view, box) { const f = after; after = null; if (f) f(box); }
const isAdmin = () => state.role === "admin";
const R = (x, d = 2) => (x == null ? "not in data" : `${x >= 0 ? "+" : ""}${num(x, d)}R`);
const LABEL = `<p class="muted small">Research, not a signal. Research, not advice. Past results do not predict the next trade.</p>`;
const enc = encodeURIComponent;
const big = (v) => (v == null ? "not in data" : typeof v === "number" && Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : String(v));

// several cumulative-R lines on one chart: [{name, cls, pts:[{t, r}]}]
function curves(lines, label) {
  const all = lines.flatMap((l) => l.pts.map((p) => p.r));
  if (all.length < 2) return `<p class="muted small">Not enough closed trades to draw yet.</p>`;
  const W = 640, H = 200, lo = Math.min(0, ...all), hi = Math.max(0, ...all), n = Math.max(...lines.map((l) => l.pts.length));
  const x = (i, m) => (m <= 1 ? 0 : (i / (m - 1)) * W), y = (v) => H - 8 - ((v - lo) / (hi - lo || 1)) * (H - 16);
  const path = (l) => l.pts.map((p, i) => `${i ? "L" : "M"}${x(i, l.pts.length).toFixed(1)},${y(p.r).toFixed(1)}`).join(" ");
  return `<figure class="fan-wrap"><svg class="fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">
    <line x1="0" x2="${W}" y1="${y(0).toFixed(1)}" y2="${y(0).toFixed(1)}" stroke="var(--stroke-strong)" stroke-width="1"/>
    ${lines.filter((l) => l.pts.length > 1).map((l) => `<path d="${path(l)}" fill="none" class="bot-${l.cls}" stroke-width="2" vector-effect="non-scaling-stroke"/>`).join("")}</svg>
    <figcaption class="small">${lines.map((l) => `<span class="bot-key bot-${l.cls}">${esc(l.name)}${l.pts.length ? ` ${R(l.pts[l.pts.length - 1].r, 1)}` : " (none yet)"}</span>`).join(" ")} · cumulative R, ${n} points max</figcaption></figure>`;
}

const rail = (g) => `<ol class="bot-rail">${g.map((x) => `<li class="${x.pass ? "bot-pass" : "bot-fail"}"><b>${x.pass ? "Pass" : "Fail"}</b> ${esc(x.words)} <span class="muted">(${esc(big(x.value))}; needs ${esc(big(x.needs))})</span></li>`).join("")}</ol>`;

const sh = (x) => (x == null ? "not in data" : num(x, 2));
const TABS = [["", "All strategies"], ["day", "Day desk"], ["swing", "Swing desk"]];
const tabs = (cur) => `<p class="bot-tabs" role="tablist">${TABS.map(([k, n]) => `<a class="pill${k === cur ? " on" : ""}" role="tab" aria-selected="${k === cur}" href="#/bots${k ? "/" + k : ""}">${n}</a>`).join(" ")} <a class="pill" role="tab" aria-selected="false" href="#/lab/futures">Futures</a> <a class="pill${cur === "lab" ? " on" : ""}" role="tab" aria-selected="${cur === "lab"}" href="#/lab">Lab</a></p>`;
export { tabs as botTabs };

function bookTable(books, goal) {
  const rows = [];
  for (const b of books) {
    if (!b.ran) { rows.push([esc(b.name), "all", "registered, not run yet", "not in data", "not in data", "not in data"]); continue; }
    for (const a of b.arms) rows.push([esc(b.name), esc(a.arm), esc(a.verdict || "not in data") + (a.of ? ` (${a.passed} of ${a.of} bars)` : ""), sh(a.sharpe),
      a.max_dd == null ? "not in data" : pct(a.max_dd, 1), a.gap_to_goal == null ? "not in data" : num(a.gap_to_goal, 2)]);
  }
  return rows.length ? table("Research books and their tests", ["Book", "Arm", "Verdict", "Sharpe after costs", "Worst drop", `Gap to the ${num(goal, 1)} goal`], rows, { numeric: [3, 4, 5] })
    : empty("No research book is registered for this desk yet.");
}

// ---- desk visuals: every number comes from the server; these only draw it
const cap = (t) => `<figcaption class="small muted">${t}</figcaption>`;
function sharpeBars(books, goal) {
  const arms = books.flatMap((b) => b.arms.filter((a) => a.sharpe != null).map((a) => ({ name: `${b.name}: ${a.arm}`, v: a.sharpe, pass: a.verdict === "passes" })));
  if (!arms.length) return `<p class="muted small">No book has a measured Sharpe yet, so there is nothing to draw.</p>`;
  const W = 640, row = 26, H = arms.length * row + 30, x0 = 250, hi = Math.max(goal * 1.1, ...arms.map((a) => a.v)), lo = Math.min(0, ...arms.map((a) => a.v));
  const x = (v) => x0 + ((v - lo) / (hi - lo)) * (W - x0 - 50);
  return `<figure class="fan-wrap"><svg class="fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="Sharpe of each tested book against the goal">
    ${arms.map((a, i) => `<text x="0" y="${i * row + 17}" class="fan-tag">${esc(a.name.slice(0, 40))}</text>
      <rect x="${Math.min(x(0), x(a.v)).toFixed(1)}" y="${i * row + 6}" width="${Math.abs(x(a.v) - x(0)).toFixed(1)}" height="14" class="${a.pass ? "desk-bar-pass" : "desk-bar"}"><title>${esc(a.name)}: Sharpe ${num(a.v, 2)}, ${num(Math.abs(goal - a.v), 2)} ${a.v >= goal ? "above" : "below"} the goal of ${num(goal, 1)}. ${a.pass ? "Passed its bars." : "Did not pass its bars."}</title></rect>
      <text x="${(Math.max(x(a.v), x(0)) + 6).toFixed(1)}" y="${i * row + 17}" class="fan-tag">${num(a.v, 2)}</text>`).join("")}
    <line x1="${x(0)}" x2="${x(0)}" y1="0" y2="${H - 24}" stroke="var(--stroke-strong)"/>
    <line x1="${x(goal)}" x2="${x(goal)}" y1="0" y2="${H - 24}" stroke="var(--accent)" stroke-dasharray="4 3"/>
    <text x="${x(goal)}" y="${H - 8}" text-anchor="middle" class="fan-tag">goal ${num(goal, 1)}</text></svg>
    ${cap("How to read it: each bar is one tested book's Sharpe after costs. The dashed line is the goal for the whole terminal, which several books together must reach.")}</figure>`;
}
// hover data for a chart: wire() below reads it, draws a guide line and writes the values under the cursor
const hov = (series, unit) => ` data-hover="${esc(JSON.stringify({ unit, s: series }))}"`;
export function growthLines(books) {
  const lines = books.flatMap((b) => Object.entries(b.curves || {}).map(([arm, pts]) => ({ name: `${b.name}: ${arm}`, pts })));
  if (!lines.length) return "";
  const W = 640, H = 220, all = lines.flatMap((l) => l.pts.map((p) => p[1])), lo = Math.min(1, ...all), hi = Math.max(1, ...all);
  const y = (v) => H - 8 - ((v - lo) / (hi - lo || 1)) * (H - 16), cls = ["bot-real", "bot-live", "bot-ideal"];
  return `<figure class="fan-wrap desk-live"${hov(lines.map((l) => ({ n: l.name, x: l.pts.map((p) => p[0]), v: l.pts.map((p) => p[1]) })), "x")}><svg class="fan" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Growth of 1 for each tested book">
    <line x1="0" x2="${W}" y1="${y(1)}" y2="${y(1)}" stroke="var(--stroke-strong)"/>
    ${lines.map((l, k) => `<path data-s="${k}" d="${l.pts.map((p, i) => `${i ? "L" : "M"}${((i / Math.max(1, l.pts.length - 1)) * W).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ")}" fill="none" class="${cls[k % 3]}" stroke-width="2" vector-effect="non-scaling-stroke"/>`).join("")}</svg>
    <p class="desk-read small" aria-live="polite">Move over the chart to read each line's value on a date.${lines.length > 1 ? " Click a name to hide or show its line." : ""}</p>
    <figcaption class="small">${lines.map((l, k) => `<button type="button" class="bot-key desk-key ${cls[k % 3]}" data-s="${k}" aria-pressed="true">${esc(l.name)} ${num(l.pts[l.pts.length - 1][1], 2)}x</button>`).join(" ")}</figcaption>
    ${cap("How to read it: 1 put into each book at its start, after costs. Each line starts when that book's own data starts, so the lines do not share a start date.")}</figure>`;
}
function checkChips(books) {
  const rows = books.flatMap((b) => b.arms.filter((a) => a.checks).map((a) => `<li><b>${esc(b.name)}: ${esc(a.arm)}</b> ${Object.entries(a.checks).map(([k, ok]) => `<span class="pill ${ok ? "desk-ok" : "desk-no"}">${ok ? "Pass" : "Fail"} · ${esc(k.replace(/_/g, " "))}</span>`).join(" ")}</li>`));
  return rows.length ? `<ul class="desk-checks">${rows.join("")}</ul><p class="small muted">How to read it: every chip is one pass bar set before the run. A book needs all of them.</p>` : "";
}
function heat(books) {
  const b = books.find((x) => x.corr);
  if (!b) return "";
  const ks = Object.keys(b.corr), n = ks.length, c = 54, x0 = 90, W = x0 + n * c, H = 24 + n * c;
  const cell = (v) => (v == null ? "var(--stroke)" : v >= 0 ? `color-mix(in srgb, var(--down) ${Math.round(Math.abs(v) * 80)}%, transparent)` : `color-mix(in srgb, var(--up) ${Math.round(Math.abs(v) * 80)}%, transparent)`);
  return `<figure class="fan-wrap desk-heat"><svg class="fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="Correlation between books">
    ${ks.map((k, j) => `<text x="${x0 + j * c + c / 2}" y="14" text-anchor="middle" class="fan-tag">${esc(k.slice(0, 8))}</text><text x="0" y="${24 + j * c + c / 2 + 4}" class="fan-tag">${esc(k.slice(0, 12))}</text>`).join("")}
    ${ks.map((r, i) => ks.map((k, j) => { const v = (b.corr[k] || {})[r]; return `<rect x="${x0 + j * c}" y="${24 + i * c}" width="${c - 2}" height="${c - 2}" fill="${cell(v)}"><title>${esc(r)} and ${esc(k)}: ${v == null ? "not in data" : num(v, 2)}</title></rect><text x="${x0 + j * c + c / 2}" y="${24 + i * c + c / 2 + 4}" text-anchor="middle" class="fan-tag">${v == null ? "" : num(v, 2)}</text>`; }).join("")).join("")}</svg>
    ${cap("How to read it: how much each pair of books moved together month by month, from -1 to 1. Books near 0 or below help each other; books near 1 are the same bet twice.")}</figure>`;
}
function gauge(k) {
  return `<figure class="fan-wrap desk-gauge"><svg class="fan" viewBox="0 0 640 44" role="img" aria-label="Loss limit gauge">
    <rect x="0" y="10" width="640" height="14" rx="7" fill="none" stroke="var(--stroke-strong)"/>
    <text x="320" y="40" text-anchor="middle" class="fan-tag muted">${k.armed && k.loss_limit != null ? "loss used today against the limit" : "no loss limit yet: nothing is armed, so there is nothing to stop"}</text></svg></figure>`;
}
function labBars(lab) {
  const rows = lab.batches.flatMap((b) => (b.rows || []).map((r) => ({ ...r, batch: b.batch }))).filter((r) => r.of);
  if (!rows.length) return "";
  const W = 640, row = 24, H = rows.length * row + 8, x0 = 230;
  return `<figure class="fan-wrap"><svg class="fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="Pass bars met by each day-strategy variant">
    ${rows.map((r, i) => `<text x="0" y="${i * row + 16}" class="fan-tag">${esc(String(r.variant).slice(0, 34))}</text>
      <rect x="${x0}" y="${i * row + 5}" width="${W - x0 - 90}" height="14" fill="none" stroke="var(--stroke-strong)"/>
      <rect x="${x0}" y="${i * row + 5}" width="${((r.passed / r.of) * (W - x0 - 90)).toFixed(1)}" height="14" class="${r.passed === r.of ? "desk-bar-pass" : "desk-bar"}"/>
      <text x="${W - 84}" y="${i * row + 16}" class="fan-tag">${r.passed} of ${r.of}${r.mean_r == null ? "" : `, ${R(r.mean_r, 3)}`}</text>`).join("")}</svg>
    ${cap("How to read it: each row is one variant the lab tested. The bar fills as it meets more of the fixed pass bars; a variant needs a full bar before it can paper trade. The number after it is the average result per trade after costs.")}</figure>`;
}

const pc = (x, d = 1) => (x == null ? "not in data" : `${(x * 100).toFixed(d)}%`);
export function fanChart(b, months) {
  const f = b.fan;
  if (!f) return `<p class="muted small">The Monte Carlo fan needs this book's stored back-test days: not in data.</p>`;
  const n = Math.min(f.months, months || f.months), cut = (a) => a.slice(0, n + 1), q = { p5: cut(f.p5), p25: cut(f.p25), p50: cut(f.p50), p75: cut(f.p75), p95: cut(f.p95) };
  const W = 640, H = 220, lo = Math.min(1, ...q.p5), hi = Math.max(1, ...q.p95);
  const x = (i) => (i / n) * W, y = (v) => H - 8 - ((v - lo) / (hi - lo || 1)) * (H - 16);
  const band = (a, c) => a.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ") + " " + c.map((v, i) => `L${x(n - i).toFixed(1)},${y(c[n - i]).toFixed(1)}`).join(" ") + " Z";
  const line = (a) => a.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const mo = q.p50.map((_, i) => (i ? `month ${i}` : "today")), span = n === 12 ? "a year" : `${n} months`;
  return `<figure class="fan-wrap desk-live"${hov([["Weak (1 in 20)", q.p5], ["Middle", q.p50], ["Strong (1 in 20)", q.p95]].map(([nm, v]) => ({ n: nm, x: mo, v })), "x")}><svg class="fan" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Monte Carlo fan over ${span} for ${esc(b.name)}">
    <path d="${band(q.p95, q.p5)}" class="desk-fan-wide"/><path d="${band(q.p75, q.p25)}" class="desk-fan-mid"/>
    <line x1="0" x2="${W}" y1="${y(1).toFixed(1)}" y2="${y(1).toFixed(1)}" stroke="var(--stroke-strong)" stroke-dasharray="4 4"/>
    <path d="${line(q.p50)}" fill="none" class="bot-real" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <p class="desk-read small" aria-live="polite">Move over the chart to read the weak, middle and strong paths at each month.</p>
    <figcaption class="small"><span class="bot-key bot-real">Middle path ${num(q.p50[n], 2)}x after ${span}</span> · 9 in 10 paths end between ${num(q.p5[n], 2)}x and ${num(q.p95[n], 2)}x${n === f.months ? ` · a losing year in ${pc(f.losing_year, 0)} of paths` : ""}</figcaption>
    ${cap(`How to read it: 1 put in today, ${span} ahead. The dark band holds half of ${f.paths.toLocaleString("en-US")} possible paths, the light band 9 in 10, and the line is the middle one. The paths are reshuffled from this book's own past, so this is an estimate from history, not a forecast.`)}</figure>`;
}
// the kept-book charts: a picker for the book and for how far ahead the fan looks; wire() redraws on a click
let kept = [], keptPick = { id: null, months: 12 };
function keptCharts() {
  const b = kept.find((k) => k.id === keptPick.id) || kept.find((k) => k.fan) || kept[0];
  if (!b) return "";
  const pill = (attr, val, on, text) => `<button type="button" class="pill${on ? " on" : ""}" data-${attr}="${esc(val)}" aria-pressed="${on}">${esc(text)}</button>`;
  return `<p class="bot-tabs">${kept.map((k) => pill("kept", k.id, k.id === b.id, k.name)).join("")}</p>
    <p class="bot-tabs">${[[3, "3 months"], [6, "6 months"], [12, "1 year"]].map(([m, t]) => pill("months", m, m === keptPick.months, t)).join("")}</p>
    ${fanChart(b, keptPick.months)}${b.curve ? growthLines([{ name: b.name, curves: { "back-test": b.curve } }]) : ""}`;
}
export function wire(box) {
  box.addEventListener("click", (e) => {
    const k = e.target.closest("[data-kept],[data-months]"), key = e.target.closest(".desk-key");
    if (k) {
      if (k.dataset.kept) keptPick.id = k.dataset.kept; else keptPick.months = Number(k.dataset.months);
      const host = $("#kept-charts", box); if (host) host.innerHTML = keptCharts();
    } else if (key) {
      const fig = key.closest("figure"), path = fig.querySelector(`path[data-s="${key.dataset.s}"]`), off = key.getAttribute("aria-pressed") === "true";
      key.setAttribute("aria-pressed", String(!off)); key.classList.toggle("desk-off", off); if (path) path.style.display = off ? "none" : "";
    }
  });
  const move = (e) => {
    const svg = e.target.closest ? e.target.closest("figure.desk-live svg") : null;
    if (!svg) return;
    const fig = svg.closest("figure"), d = fig._hov || (fig._hov = JSON.parse(fig.dataset.hover)), r = svg.getBoundingClientRect();
    const pt = e.touches ? e.touches[0] : e, fr = Math.max(0, Math.min(1, (pt.clientX - r.left) / r.width)), W = svg.viewBox.baseVal.width, H = svg.viewBox.baseVal.height;
    let g = svg.querySelector(".desk-guide");
    if (!g) { g = document.createElementNS("http://www.w3.org/2000/svg", "line"); g.setAttribute("class", "desk-guide"); g.setAttribute("y1", 0); g.setAttribute("y2", H); svg.appendChild(g); }
    g.setAttribute("x1", fr * W); g.setAttribute("x2", fr * W);
    const shown = d.s.filter((_, k) => { const key = fig.querySelector(`.desk-key[data-s="${k}"]`); return !key || key.getAttribute("aria-pressed") === "true"; });
    const read = fig.querySelector(".desk-read");
    if (read) read.innerHTML = shown.map((l) => { const i = Math.round(fr * (l.v.length - 1)); return `<b>${esc(l.n)}</b> ${esc(String(l.x[i]))}: ${num(l.v[i], 2)}${esc(d.unit)}`; }).join(" · ") || "Every line is hidden. Click a name to show it.";
  };
  box.addEventListener("mousemove", move); box.addEventListener("touchstart", move, { passive: true }); box.addEventListener("touchmove", move, { passive: true });
}
// the internal paper accounts (scripts/paper_orders.py): what following each kept book would have meant in orders
const money = (x) => (x == null ? "not in data" : `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
function paperAccounts(ks) {
  const as = ks.filter((b) => b.orders);
  if (!as.length) return `<p class="small muted"><b>Paper accounts:</b> not in data yet. They fill in after the next paper run.</p>`;
  const rows = as.map((b) => { const o = b.orders, lt = o.loss_test, follow = o.positions == null, pos = follow ? "follows its tracked return" : (o.positions || []).map((p) => `${p.shares < 0 ? "short " : ""}${num(Math.abs(p.shares), 1)} ${esc(p.symbol)} (${pc(p.weight, 0)})`).join(", ");
    return [`<a href="#/bot/paper/${enc(b.id)}"><b>${esc(b.name)}</b></a><br><span class="small muted">open its page</span>`, `<span data-live-val="${esc(b.id)}" class="muted small">waiting</span>`, `<span data-live-today="${esc(b.id)}" class="muted small">waiting</span>`, money(o.equity), `<span class="${o.pnl >= 0 ? "up" : "down"}">${o.pnl >= 0 ? "+" : "−"}${money(Math.abs(o.pnl))}</span>`, pos || "all cash", follow ? `<span class="muted small">not listed</span>` : money(o.cash), follow ? `<span class="muted small">not listed</span>` : String(o.n_orders),
      o.log ? `${o.log.sessions_logged_ahead} of ${o.log.sessions_tracked} sessions` : "not in data",
      lt && lt.limit != null ? `<span class="${lt.status === "tripped" ? "warn" : ""}">${lt.status === "tripped" ? "tripped" : `${pc(lt.share_of_limit, 0)} of its limit`}</span>` : "not in data"]; });
  const flags = as.flatMap((b) => (b.orders.flags || []).map((f) => `<p class="warn"><b>${esc(b.name)}:</b> ${esc(f)}.</p>`)).join("");
  const l0 = as.map((b) => b.orders.loss_test).find((x) => x && x.limit != null);
  const ords = as.flatMap((b) => b.orders.orders.map((o) => ({ ...o, book: b.name }))).sort((a, b) => (a.day < b.day ? 1 : -1)).slice(0, 12)
    .map((o) => [esc(o.day), esc(o.book), esc(o.side), `${num(o.shares, 1)} ${esc(o.symbol)}`, `$${num(o.price, 2)}`, money(o.notional), `$${num(o.cost_est, 2)}`, esc(o.status)]);
  return `<h3>Paper accounts</h3><p><b>Each kept book runs a $${Number(as[0].orders.start_equity).toLocaleString("en-US")} paper account inside DAISY.</b> These are the orders a desk would have placed to follow the rule, filled at that day's close like the back-test. <b>Nothing is sent to a broker.</b></p>`
    + table("Paper accounts", ["Book", "Value now (live)", "Today (live)", "Value at last close", "Gain or loss since start", "Holding now", "Cash", "Orders so far", "Decisions logged ahead", "Loss test"], rows, { numeric: [1, 2, 3, 4, 6, 7] }) + flags
    + `<p class="small" id="paper-live-note"><span class="muted">Live values load in a moment and refresh each minute while this page is open.</span></p>`
    + `<p class="small muted"><b>Decisions logged ahead</b> counts sessions whose holding was written to a timestamped, append-only log before its trade; the rest were rebuilt afterwards. ${l0 ? `<b>Loss test</b> (untested as a rule): adds up each day's shortfall against half the back-test Sharpe. A healthy book trips about ${pc(l0.false_alarm_3y, 0)} of the time in three years; a book with no edge is caught ${pc(l0.catches_if_true_sharpe_0["1y"], 0)} of the time in one year and ${pc(l0.catches_if_true_sharpe_0["3y"], 0)} in three.` : ""}</p>`
    + (ords.length ? table("Latest paper orders", ["Close", "Book", "Side", "Size", "Fill price", "Amount", "Est. cost", "Status"], ords, { numeric: [4, 5, 6] }) : `<p class="small muted">No paper orders yet: every kept book is in cash until its month-end window.</p>`)
    + `<p class="small muted">As of the ${esc(as[0].orders.as_of || "not in data")} close, tracked from ${esc(as[0].orders.track_from || "not in data")}. Gaps under ${pc((as.find((b) => b.orders.min_order_pct != null) || as[0]).orders.min_order_pct, 1)} of the account are left as drift. A short position counts as negative, so cash can read above the account value.</p>`;
}
// a line of dollars: [[label, value], ...] against a base (the dashed line)
function moneyLine(pts, base, label, note) {
  if (!pts || pts.length < 2) return `<p class="muted small">${esc(label)}: not enough points to draw yet.</p>`;
  const W = 640, H = 200, vals = pts.map((q) => q[1]), lo = Math.min(base, ...vals), hi = Math.max(base, ...vals), pad = (hi - lo || 1) * 0.08;
  const y = (v) => H - 8 - ((v - (lo - pad)) / ((hi + pad) - (lo - pad))) * (H - 16), last = vals[vals.length - 1];
  return `<figure class="fan-wrap"><svg class="fan" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="width:100%;height:220px" role="img" aria-label="${esc(label)}">
    <line x1="0" x2="${W}" y1="${y(base).toFixed(1)}" y2="${y(base).toFixed(1)}" stroke="var(--stroke-strong)" stroke-dasharray="4 4"/>
    <path d="${pts.map((q, i) => `${i ? "L" : "M"}${((i / (pts.length - 1)) * W).toFixed(1)},${y(q[1]).toFixed(1)}`).join(" ")}" fill="none" class="${last >= base ? "bot-real" : "bot-live"}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <figcaption class="small"><b>${esc(label)}.</b> ${esc(pts[0][0])} ${money(pts[0][1])} to ${esc(pts[pts.length - 1][0])} <b>${money(last)}</b>. Dashed line: ${money(base)}. ${esc(note || "")}</figcaption></figure>`;
}
const signed = (x) => `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : "−"}${money(Math.abs(x))}</span>`;
// the paper accounts marked to live prices: display only, refreshed each minute while the page stays open
let liveRun = 0;
async function paperLive(box, mine) {
  if (mine !== liveRun || !document.body.contains(box) || document.hidden) return;
  let d;
  try { d = await api("/api/research-bot/paper/live"); } catch { return; }
  if (mine !== liveRun) return;
  const note = $("#paper-live-note", box);
  if (!d.available) { if (note) note.innerHTML = `<span class="muted">Live values: not in data (${esc(d.why || "no feed")}). The table shows the last close.</span>`; return; }
  for (const [id, m] of Object.entries(d.books)) {
    const v = box.querySelector(`[data-live-val="${id}"]`), t = box.querySelector(`[data-live-today="${id}"]`), ln = box.querySelector(`[data-live-line="${id}"]`);
    if (v) { v.className = "num"; v.innerHTML = m.available ? `<b>${money(m.value)}</b>` : `<span class="muted small">not in data</span>`; }
    if (v && !m.available) v.title = m.why || "";
    if (t) { t.className = "num"; t.innerHTML = m.available ? (m.in_cash ? `<span class="muted small">all cash</span>` : `${signed(m.today)} <span class="small">(${pc(m.today_pct, 2)})</span>`) : `<span class="muted small" title="${esc(m.why || "")}">not in data</span>`; }
    if (ln) ln.innerHTML = !m.available ? `<p class="muted small">Live line: not in data (${esc(m.why || "no live trade yet today")}).</p>`
      : m.in_cash ? `<p class="muted">All cash today, so the value does not move until the next month-end window.</p>`
        : `<p><span class="live-dot"></span><b>${money(m.value)}</b> now, ${signed(m.today)} today (${pc(m.today_pct, 2)}) · live from ${esc(d.source)} at ${esc(d.as_of)} ET${m.priced != null ? ` · live prices for ${pc(m.priced, 0)} of its ${m.names} holdings, the rest counted as flat` : ""}${m.delayed ? ` (${pc(m.delayed, 0)} from SIP bars 16 minutes delayed)` : ""}${m.why_partial && m.priced == null ? ` · ${esc(m.why_partial)}` : ""}</p>` + (m.priced != null ? "" : moneyLine(m.line, m.close_value, "Today, every 5 minutes", "Holdings are from the last close; the account trades only at the close."));
  }
  if (note) note.innerHTML = `<span class="live-dot"></span><b>Live</b> from ${esc(d.source)} at ${esc(d.as_of)} ET, refreshed each minute. <span class="muted">Display only: the accounts trade at the close by the tested rules, and today's value marks the shares already held to the latest price.</span>`;
}
function wirePaperLive(box) {
  const mine = ++liveRun;
  if (!box.querySelector("[data-live-val],[data-live-line]")) return;
  paperLive(box, mine);
  const id = setInterval(() => { if (mine !== liveRun || !document.body.contains(box)) return clearInterval(id); paperLive(box, mine); }, 60000);
}
// where a mix's edge comes from: each part's share of return and risk, each year against SPY, and the hard stretches
function edgeSection(b, e) {
  if (!e) return "";
  const me = e.key || b.id, f = (x, d = 2) => (x == null ? "not in data" : num(x, d)), p = (x, d = 1) => (x == null ? "not in data" : pc(x, d)), bl = e.blend || {}, vs = bl.vs_spy || {};
  const parts = Object.entries(e.parts).map(([k, v]) => [`<b>${esc(k)}</b>`, p(v.avg_weight, 0), p(v.share_of_excess_return, 0), p(v.share_of_risk, 0), f(v.own_sharpe), f(v.corr_spy), f(v.alpha_t_vs_spy)]);
  const years = Object.entries(e.years || {}).map(([y, r]) => { const a = r[me], s0 = r.SPY; return [esc(y), a == null ? "not in data" : `<span class="${a >= 0 ? "up" : "down"}">${pc(a, 1)}</span>`, p(s0), a == null || s0 == null ? "not in data" : a > s0 ? `<span class="up">ahead</span>` : `<span class="down">behind</span>`]; });
  const names = { covid_2020: "Covid crash, 2020", year_2022: "2022, stocks and bonds both fell", q4_2018: "Late 2018 sell-off" };
  const stress = Object.entries(e.stress || {}).map(([k, r]) => [esc(names[k] || k), p((r[me] || {}).return), p((r[me] || {}).worst_drop), p((r.SPY || {}).return), p((r.SPY || {}).worst_drop)]);
  return section("Where the edge comes from", `<p><b>${e.book ? `${esc(e.book)}. ` : ""}Back-test, ${esc(Array.isArray(e.window) ? e.window.join(" to ") : String(e.window || "its test window"))}.</b> Sharpe ${f(bl.sharpe)} at ${p(bl.cagr)} a year, against SPY's ${f(bl.spy_sharpe)} at ${p(bl.spy_cagr)}. Against SPY it earned ${p(vs.alpha_pa)} a year that SPY does not explain (t ${f(vs.alpha_t)}), with a beta of ${f(vs.beta)}.</p>`
    + table("What each part adds", ["Part", "Average weight", "Share of return over T-bills", "Share of risk", "Its own Sharpe", "Moves with SPY", "t against SPY"], parts, { numeric: [1, 2, 3, 4, 5, 6] })
    + `<p class="small muted">How to read it: a part with a small share of risk and a real share of return is doing the diversifying. "Moves with SPY" is correlation: 0 means unrelated, 1 means identical.</p>`
    + (years.length ? table(`Each year against SPY (ahead in ${e.years_blend_beats_spy ?? "not in data"} of ${years.length})`, ["Year", esc(b.name), "SPY", ""], years, { numeric: [1, 2] }) : "")
    + (stress.length ? table("Hard stretches", ["Stretch", `${esc(b.name)}: return`, "its worst drop", "SPY: return", "SPY's worst drop"], stress, { numeric: [1, 2, 3, 4] }) : "")
    + `<p class="warn small"><b>Read with this beside it.</b> Everything above is the back-test. ${esc(e.holdout_note || "")}${b.holdout && b.holdout.ran ? `: Sharpe ${sh(b.holdout.sharpe)} against SPY ${sh(b.holdout.spy_sharpe)}.` : "."}</p>`, { wide: true });
}
// one kept paper book in full, like a thesis page
async function paperPage(id) {
  const d = await api(`/api/research-bot/paper/book/${enc(id)}`), b = d.book, o = d.account, t = b.backtest, lab = d.lab, lt = o && o.loss_test, lg = o && o.log;
  let html = hero("Paper book", esc(b.name), esc(b.words), { short: true, extra: `<p class="small"><b>${esc(b.label)}</b> <a href="#/bots/swing">Back to the Swing desk</a></p>` });
  if (o) {
    const follow = o.positions == null, pos = follow ? "not listed share by share: the account follows the book's tracked daily return" : (o.positions || []).map((q) => `${q.shares < 0 ? "short " : ""}${num(Math.abs(q.shares), 1)} ${esc(q.symbol)} at $${num(q.price, 2)} (${pc(q.weight, 0)})`).join(", ") || "all cash";
    html += section("The money", `<p><b>A $${Number(o.start_equity).toLocaleString("en-US")} paper account that follows this book's rule.</b> Nothing is sent to a broker.</p>`
      + `<div data-live-line="${esc(b.id)}"><p class="muted small">Live value loads in a moment.</p></div>`
      + kv([["Value at the last close", `${money(o.equity)} (${esc(o.as_of || "not in data")})`], ["Gain or loss since the start", signed(o.pnl)], ["Holding now", pos], ["Cash", follow ? "not listed" : money(o.cash)], ["Tracked from", esc(o.track_from || "not in data")]])
      + moneyLine(o.curve, o.start_equity, "Each day's closing value", "After costs.")
      + (o.flags || []).map((f) => `<p class="warn">${esc(f)}.</p>`).join(""), { wide: true });
  } else html += section("The money", empty("No paper account for this book yet. The three ETF books get one after the next paper run; the stock-pool books are left out because they did not hold up on the final exam."), { wide: true });
  if (lab) {
    const r = lab.test.rating, rc = lab.test.recent || {};
    html += section("Rating", `<p><span class="lab-grade lab-${esc(r.grade)}">${esc(r.grade)}</span> <b>${num(r.score, 0)} of 100</b>, rated on its Sharpe ${esc(r.basis || "full history")} against a goal of ${num(lab.goals.sharpe, 2)}.</p>
      <ul class="lab-parts">${r.parts.map((q) => `<li><span>${esc(q.what)}</span><span class="lab-meter"><i style="width:${Math.round((q.points / q.of) * 100)}%"></i></span><span class="num">${num(q.points, 0)} of ${q.of}</span></li>`).join("")}</ul>
      ${r.capped_by_holdout ? `<p class="warn small">Capped at D: ${r.weak_parts.length ? `its part${r.weak_parts.length > 1 ? "s" : ""} ${esc(r.weak_parts.join(", "))} did badly in the final exam` : "its final exam failed"}.</p>` : ""}
      <p class="small muted">Since 2020, walk-forward: ${rc.recent_wf_sharpe != null ? `${num(rc.recent_wf_sharpe, 2)} against SPY ${rc.spy_recent_sharpe != null ? num(rc.spy_recent_sharpe, 2) : "not in data"}` : "not in data"}. The rating is a reading aid, not a pass bar. <a href="#/lab">Open the Lab</a></p>`)
      + section("Why it worked, or did not", lab.why && lab.why.length ? `<ul class="feed">${lab.why.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : empty("Not in data."), { alt: true });
  }
  const h = b.holdout;
  html += section("Back-test and exams", kv([["Back-test Sharpe", sh(t.sharpe)], ["SPY, same years", sh(t.spy_same_window)], ["Return a year", pc(t.cagr)], ["Worst drop", pc(t.max_dd)],
    ["Both halves", Array.isArray(t.halves_sharpe) ? t.halves_sharpe.map((x) => num(x, 2)).join(" / ") : "not in data"], ["Back-test bars", t.verdict ? esc(t.verdict) : "not in data"],
    ["Final exam on unseen data", h ? (h.ran ? `${esc(h.verdict || "not in data")}: Sharpe ${sh(h.sharpe)} against SPY ${sh(h.spy_sharpe)}` : "not run") : seenText(b) ? `${b.seen_in_holdout.own ? "seen as a part of the five-book mix" : "not examined as a mix; its parts were seen"}: Sharpe ${seenText(b)}` : "not taken"],
    ["Paper record so far", b.paper ? `${b.paper.sessions} sessions, ${pc(b.paper.total_return, 2)}, status ${esc(b.paper.status || "not in data")}` : "not started"]]), { wide: true });
  html += edgeSection(b, d.edge);
  if (d.paper_clean) { const c = d.paper_clean; html += section("Clean-pool paper record", kv([["Tier", esc(c.tier || "not in data")], ["Tracked from", esc(c.track_from || "not in data")],
    ["Sessions so far", c.sessions == null ? "not in data" : String(c.sessions)], ["Return so far", pc(c.total_return, 2)], ["Status", esc(c.status || "not in data")]])
    + `<p class="small muted">The same rule on the stock pool with funds, preferreds and bonds removed. A few sessions say almost nothing.</p>`, { alt: true }); }
  const sw = d.sharpe_windows, wcell = (r) => (r && r.sharpe != null ? `${num(r.sharpe, 2)}${r.std_error != null ? ` <span class="muted small">±${num(r.std_error, 2)}</span>` : ""}` : `<span class="muted small">${esc((r && r.note) || "not in data")}</span>`);
  const wk = ["this_year", "last_year", "five_years", "ten_years"];
  html += section("Sharpe by window", sw ? table("Sharpe by window, with its give-or-take", ["", "This year", "Last year", "5 years", "10 years"],
    [[`<b>${esc(b.name)}</b>`, ...wk.map((k) => wcell(sw.windows[k]))], ["SPY", ...wk.map((k) => wcell((sw.spy_windows || {})[k]))]], { numeric: [1, 2, 3, 4] })
    + `${seenText(b) ? `<p class="warn small"><b>Read with this beside it.</b> These are back-test numbers. On unseen data from ${esc(b.seen_in_holdout.from || "July 2025")} to ${esc(b.seen_in_holdout.to || "November 2026")}, Sharpe: ${seenText(b)}.</p>` : ""}<p class="small muted">${esc(sw.note || "")}. Days from ${esc(sw.holdout_from || "the holdout start")} on are sealed and never read here.</p>` : empty("Not in data yet for this book."), { alt: true });
  if (o) {
    const ords = (o.orders || []).slice().reverse().map((q) => [esc(q.day), esc(q.side), `${num(q.shares, 1)} ${esc(q.symbol)}`, `$${num(q.price, 2)}`, money(q.notional), `$${num(q.cost_est, 2)}`, esc(q.status)]);
    html += section("Paper orders", (ords.length ? table("Every paper order, newest first", ["Close", "Side", "Size", "Fill price", "Amount", "Est. cost", "Status"], ords, { numeric: [3, 4, 5] }) : empty(o.positions == null ? "This account follows the book's tracked daily return, so it has no single orders to list." : "No paper orders yet: this book is in cash until its month-end window."))
      + `<p class="small muted">Filled at that day's close, as the back-test trades. Paper only.</p>`, { wide: true })
      + section("Checks on the record", kv([["Decisions logged before their trade", lg ? `${lg.sessions_logged_ahead} of ${lg.sessions_tracked} sessions (the rest were rebuilt afterwards)` : "not in data"],
        ["Log agrees with the rebuilt record", lg ? (lg.mismatches.length ? `no: ${lg.mismatches.length} session(s) differ` : lg.sessions_logged_ahead ? "yes" : "nothing to compare yet") : "not in data"],
        ["Log untouched (hash chain)", lg ? (lg.chain_ok ? "yes" : "no: broken") : "not in data"],
        ["Running loss test (untested as a rule)", lt && lt.limit != null ? `${lt.status === "tripped" ? "tripped" : "ok"}: ${pc(lt.share_of_limit, 0)} of its limit after ${lt.sessions} sessions` : "not in data"],
        ["What the loss test expects", lt && lt.limit != null ? `a Sharpe of ${num(lt.expects_sharpe, 2)}, half the back-test's` : "not in data"],
        ["How often it catches a book with no edge", lt && lt.limit != null ? `${pc(lt.catches_if_true_sharpe_0["1y"], 0)} within a year, ${pc(lt.catches_if_true_sharpe_0["3y"], 0)} within three` : "not in data"]]), { alt: true });
  }
  html += section("One year ahead, from its own back-test", fanChart(b, 12) + (b.curve ? growthLines([{ name: b.name, curves: { "back-test": b.curve } }]) : ""), { wide: true }) + LABEL;
  after = (box) => { wire(box); wirePaperLive(box); };
  return html;
}
// what the one final-exam look already showed about the kept books that were inside it as parts
const seenText = (b) => { const z = b.seen_in_holdout; if (!z || !z.ran) return ""; return Object.entries(z.parts).map(([k, v]) => `${esc(k)} ${v == null ? "not in data" : num(v, 2)}`).join(", ") + ` against SPY ${z.spy_sharpe == null ? "not in data" : num(z.spy_sharpe, 2)}`; };
function seenLine(ks) {
  const m = ks.find((b) => b.id === "blend_flow_long" && b.seen_in_holdout && b.seen_in_holdout.ran);
  if (!m) return "";
  const lt = m.orders && m.orders.loss_test && m.orders.loss_test.limit != null ? m.orders.loss_test : null;
  return `<p class="warn"><b>Already seen on unseen data (${esc(m.seen_in_holdout.from || "July 2025")} to ${esc(m.seen_in_holdout.to || "November 2026")}), Sharpe:</b> ${seenText(m)}. The month-end flow mix was not examined as a mix, but these are two of its three parts. Read every back-test Sharpe below with that beside it.</p>`
    + (lt ? `<p class="small"><b>How long paper takes to judge:</b> if the month-end flow mix truly had no edge, its loss test would catch that ${pc(lt.catches_if_true_sharpe_0["1y"], 0)} of the time within a year and ${pc(lt.catches_if_true_sharpe_0["3y"], 0)} within three. These are candidates being watched, not strategies shown to work.</p>` : "");
}
function keptSection(d) {
  const ks = d.kept || [];
  if (!ks.length) return "";
  const rows = ks.map((b) => { const t = b.backtest, p = b.paper; return [`<b>${esc(b.name)}</b><br><span class="small muted">${esc(b.words)}</span>`, sh(t.sharpe), sh(t.spy_same_window), pc(t.cagr), pfText(b.pf), pc(t.max_dd),
    t.above_floor == null ? "not in data" : t.above_floor ? "above" : "below", t.verdict ? esc(t.verdict) : "not in data", p ? `${p.sessions} sessions, ${pc(p.total_return, 2)}` : "not started", p ? esc(p.status || "") : "not in data"]; });
  const w = ks.map((b) => b.next_window).find(Boolean);
  kept = ks; if (!ks.some((b) => b.id === keptPick.id)) keptPick.id = (ks.find((b) => b.fan) || ks[0]).id;
  return section("Kept books (paper only)", `<p><b>Kept on paper, not traded.</b> The floor for keeping a new book is a back-test Sharpe of ${num(d.keep_floor, 1)}. The books below were kept by name when the floor was ${num(Math.min(...ks.map((b) => b.backtest.kept_under_floor ?? d.keep_floor)), 1)}, or are parts of one that was. Unless a row says it passed, a book failed its own pass bars. <b>None of these has passed a final exam.</b> The five-book mix failed its one look at unseen data, and the two month-end books were inside that look as parts.</p>` + seenLine(ks)
    + `<p class="small"><b>Charts.</b> Pick a book and how far ahead to look.</p><div id="kept-charts">${keptCharts()}</div>`
    + table("Kept books", ["Book", "Back-test Sharpe", "SPY, same years", "Return a year", "Profit factor", "Worst drop", `Floor of ${num(d.keep_floor, 1)}`, "Back-test bars", "Paper record so far", "Status"], rows, { numeric: [1, 2, 3, 4, 5] })
    + `<p class="small muted">Profit factor: winning days divided by losing days, from each book's stored daily back-test returns after costs. Above 1.0 it made more than it lost. It is shown beside Sharpe and is not a pass rule.</p>`
    + ks.filter((b) => b.holdout).map((b) => { const h = b.holdout; return `<p><b>${esc(b.name)}, final exam (one look, ${esc(h.from || "July 2025")} to ${esc(h.to || "November 2026")}):</b> ${h.ran ? `${esc(h.verdict || "not in data")}. Sharpe ${sh(h.sharpe)} against SPY ${sh(h.spy_sharpe)}, worst drop ${pc(h.max_dd)}. About 17 months, so this is support or a warning, not proof.` : "not run yet."}</p>`; }).join("")
    + paperAccounts(ks)
    + (w ? `<p class="small muted">Next paper window (${esc(w.month || "")}): signal at the ${esc(w.signal_close || "not in data")} close, in at the ${esc(w.entry_close || "not in data")} close, out at the ${esc(w.exit_close || "not in data")} close.</p>` : "")
    + `<p class="small muted">A paper record of a few weeks says almost nothing. Each book has a stop rule in its tracker and flags itself here if it trips.</p>`, { wide: true });
}

// registered batches whose result file names this desk (intraday batches on the Day desk); numbers as their script stored them
// daily profit factor from the stored series (winning days / losing days, after costs), since 2020 when the series reaches back
const pfText = (p) => { const v = p ? (p.recent != null ? p.recent : p.full) : null; return v == null ? "not in data" : `${num(v, 2)}${p.spy_daily != null ? ` <span class="muted small">SPY ${num(p.spy_daily, 2)}</span>` : ""}`; };
function deskTests(k) {
  const ts = k.tests || [];
  if (!ts.length) return "";
  const nd = (x, f) => (x == null ? "not in data" : f(x));
  const rows = ts.map((t) => [esc(t.name.replace(/_/g, " ")) + `<br><span class="small muted">${esc(t.batch)}</span>`, nd(t.recent_wf_sharpe, (x) => num(x, 2)), nd(t.spy_recent_sharpe, (x) => num(x, 2)),
    nd(t.recent_cagr, (x) => pc(x, 1)), pfText(t.pf), nd(t.max_dd, (x) => pc(x, 1)), `${nd(t.alpha_t, (x) => num(x, 2))} <span class="muted small">needs ${nd(t.t_bar, (x) => num(x, 2))}</span>`,
    t.tier === "passes" ? `<span class="pill desk-ok">passes</span>` : esc(t.tier ? `${t.tier}, not a pass` : "not in data")]);
  return section("Intraday tests", table("Registered intraday batches, best first", ["Book", "Sharpe since 2020", "SPY, same days", "Return a year", "Profit factor", "Worst drop", "Evidence", "Verdict"], rows, { numeric: [1, 2, 3, 4, 5] })
    + `<p class="small muted">Each book was registered before it ran and counts in the trial ledger. Scores are after trading costs. Open the Lab for each one's card.</p>`, { wide: true });
}
// a desk page (Toluwani's yes, Dec 7 2026): how the desk works, one status line with a light, the paper accounts against
// SPY, what happens next, then the Lab's own cards for this style. The older tables sit in a closed Archive. Every
// number and sentence comes from /api/research-bot/desks (board) and /api/research-bot/lab; nothing is computed here.
const LIGHTS = { pass: ["var(--up)", "On paper and ahead of SPY"], watch: ["#e8a33d", "On paper, not ahead of SPY"], none: ["var(--muted)", "Nothing on paper"] };
const sgn = (x, d = 2) => (x == null ? `<span class="muted">not in data</span>` : `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%</span>`);
const usd = (x) => (x == null ? "not in data" : `$${Math.round(x).toLocaleString("en-US")}`);
function howBox(b, which) {
  const steps = ["What it trades", "Rules first", "Back-test and grade", "Paper account", "Armed only after that"];
  return `<ol class="desk-how">${b.how.map((t, i) => `<li><span class="desk-how-n">${i + 1}</span><b>${steps[i] || ""}</b><span class="small">${esc(t)}</span></li>`).join("")}</ol>
    <p class="small muted">Words used on this page (move over one for its meaning): ${Object.entries(b.words).map(([k, v]) => `<span class="term" title="${esc(v)}">${esc(k)}</span>`).join(" · ")}.
    ${which === "day" ? "Day trades held for minutes on futures are on the Lab's Futures tab." : "Trades that open and close the same day are on the Day desk."}</p>`;
}
function paperCards(b, X) {
  if (!b.paper.length) return empty("No paper account of this style yet. A strategy gets one when it is approved for paper in the Lab.");
  return `<div class="cards">${b.paper.map((a) => { const s = [{ name: a.name, color: "#4e9af1", pts: a.curve }];
    if (a.spy_curve && a.spy_curve.length) s.push({ name: "SPY, same days", color: "var(--muted)", dash: true, pts: a.spy_curve });
    return `<article class="card sm desk-acct"><div class="card-top"><h3 style="margin:0">${esc(a.name)}</h3><span class="pill">${esc(a.stopped ? "stopped" : a.where)}</span></div>
      <p class="desk-acct-v"><b class="num">${usd(a.equity)}</b> <span class="small">${sgn(a.total_return)} since ${esc(a.track_from || "not in data")}</span></p>
      <p class="small" style="margin:0">SPY, same days: ${sgn(a.spy_return)} · ahead of SPY by ${sgn(a.vs_spy)} · last session ${sgn(a.last_day_change)}</p>
      ${a.curve && a.curve.length > 1 ? X.ichart(`desk-${a.id}`, s, { unit: "$", base: 100000, label: `${a.name} paper account value against SPY` }) : `<p class="muted small">The chart starts after its second session on paper.</p>`}
      <p class="small muted" style="margin:0">${a.sessions} session${a.sessions === 1 ? "" : "s"} on paper, last close ${esc(a.as_of || "not in data")}. Starts at $100,000.</p></article>`; }).join("")}</div>
    ${b.caution ? `<p class="small muted">${esc(b.caution)}</p>` : ""}<p class="small"><a class="link-caps" href="#/lab/paper">Holdings and the Alpaca plan are on the Lab's Paper trading tab →</a> · <a class="link-caps" href="#/lab/orders">Every order: the Order log →</a></p>`;
}
function deskCards(b, lab, X) {
  const by = Object.fromEntries(lab.tests.map((t) => [t.id, t])), W = lab.group_words || {}, M = lab.group_meaning || {};
  const grp = (g, title, note, skip = []) => { const xs = b.ids[g].filter((id) => !skip.includes(id)).map((id) => by[id]).filter(Boolean);
    if (!xs.length) return `<p class="small muted" style="margin:6px 0"><b>${esc(title)}:</b> none on this desk.</p>`;
    return `<section class="lab-group lab-group-${g}"><header class="lab-group-head"><h3>${esc(title)} <span class="lab-count">${xs.length}</span></h3><p class="muted small">${esc(note)}</p></header>${xs.length ? `<div class="cards">${xs.map((t) => X.card(t, true)).join("")}</div>` : `<p class="muted">None.</p>`}</section>`; };
  if (!b.counts.tested) return empty("No result of this style is in the Lab yet.");
  return grp("paper", "On paper now", "Approved for paper trading. The card shows its back-test; the account above shows what it has done since.")
    + grp("proven", W.proven || "Proven on the back-test", M.proven || "", b.ids.paper) + grp("hindsight", W.hindsight || "Passed, but picked with hindsight", M.hindsight || "", b.ids.paper)
    + grp("promising", W.promising || "Promising, not passing", M.promising || "", b.ids.paper)
    + `<p class="small"><b>${b.counts.failed}</b> more failed and are not shown here. <a class="link-caps" href="#/lab">See all ${b.counts.tested} in the Lab, with search and filters →</a></p>`;
}
// market trend scanner (Toluwani, Dec 12 2026): display only, read from /api/research-bot/market-scan; no book trades on it
const KIND = { breakout: "Breakout", volume: "Unusual volume", sector: "Sector move", breadth: "Breadth shift" };
function scanSection(m) {
  if (!m || !m.scan) return m && m.on ? section("Market scanner", empty("Switched on; the first reading comes 5 minutes after the open."), { wide: true }) : "";
  const s = m.scan, mx = Math.max(0.5, ...s.sectors.map((r) => Math.abs(r.rel_pct)));
  const bars = s.sectors.map((r) => `<div style="display:flex;gap:8px;align-items:center;font-size:.85rem"><span style="width:44px">${esc(r.sym)}</span>
    <span style="flex:1;position:relative;height:12px"><i style="position:absolute;top:0;height:12px;border-radius:2px;${r.rel_pct >= 0 ? "left:50%" : "right:50%"};width:${(Math.abs(r.rel_pct) / mx) * 50}%;background:${r.rel_pct >= 0 ? "var(--up)" : "var(--down)"}"></i></span>
    <span class="num" style="width:88px;text-align:right">${r.rel_pct > 0 ? "+" : ""}${num(r.rel_pct, 2)}%${r.z != null && Math.abs(r.z) >= 2 ? " ⚑" : ""}</span></div>`).join("");
  const pts = s.breadth.map((v, i) => (v == null ? null : [i * 4, 60 - v * 60])).filter(Boolean);
  const line = pts.length > 1 ? `<svg viewBox="0 0 312 64" style="width:100%;max-width:520px;height:90px" role="img" aria-label="Share of S&P 500 stocks above VWAP through the day"><line x1="0" x2="312" y1="30" y2="30" stroke="var(--muted)" stroke-dasharray="2 3"/><polyline fill="none" stroke="#4e9af1" stroke-width="2" points="${pts.map((p) => p.join(",")).join(" ")}"/></svg>` : `<p class="muted small">Not in data yet.</p>`;
  const last = s.breadth.filter((v) => v != null).slice(-1)[0];
  const rows = s.flags.slice(0, 40).map((f) => [esc(f.time), `<b>${esc(f.sym)}</b>`, esc(KIND[f.kind] || f.kind), f.dir > 0 ? `<span class="up">up</span>` : `<span class="down">down</span>`,
    f.move_pct == null ? esc(f.detail || "") : `${f.move_pct > 0 ? "+" : ""}${num(f.move_pct, 2)}% since open`, f.rel_vol == null ? "" : `${num(f.rel_vol, 1)}x`]);
  return section("Market scanner", `<p class="small"><span class="pill">${esc(m.status)}</span> As of ${esc(s.bar_end)} ET, ${s.names} names, every 5 minutes. Context for your own decisions: paper books stay rule-decided and a trade you make off a flag does not count on their record.</p>
    <div style="display:grid;grid-template-columns:minmax(260px,1fr) minmax(260px,1.4fr);gap:24px"><div><h3>Sectors against SPY since the open</h3>${bars || `<p class="muted small">Not in data.</p>`}<p class="small muted">⚑ = flagged: at least 2 standard deviations from that sector's usual gap to SPY at this time of day.</p></div>
    <div><h3>Breadth: share of S&P 500 stocks above today's VWAP${last != null ? ` (now ${Math.round(last * 100)}%)` : ""}</h3>${line}<p class="small muted">Dashed line = 50%. A jump or drop of 25 points within 30 minutes is flagged.</p></div></div>
    ${rows.length ? table("Flags today, newest first", ["Time", "Name", "Flag", "Direction", "Move", "Volume vs usual"], rows) : `<p class="muted small">No flags yet today.</p>`}
    <p class="small muted">${esc(s.data)}.${s.errors && s.errors.length ? ` Feed errors this read: ${esc(s.errors.join(", "))}.` : ""}</p>`, { wide: true });
}
function deskView(d, which, lab, X) {
  const k = d[which], pt = k.paper_today, old = d.lab, b = k.board, L = LIGHTS[b.light] || LIGHTS.none;
  const today = kv([["Paper signals today", String(pt.signals)], ["Paper trades closed today", String(pt.closed)],
    ["Paper result today, after costs", pt.r == null ? "not in data" : R(pt.r)], ["Loss limit", k.loss_limit == null ? "not set: nothing is armed" : String(k.loss_limit)],
    ["Kill switch", esc(k.kill_switch)], ["Tests passing every bar", k.passing_tests.length ? esc(k.passing_tests.join("; ")) : "none"]]);
  const srows = k.strategies.map((i) => [`<a href="#/bot/strategy/${enc(i.id)}/${i.version}">${esc(i.name)}</a>`, `v${i.version}`, esc(i.status)]);
  let arch = `<h3>Rule strategies in the old tracker</h3>` + (srows.length ? table("Strategies on this desk", ["Name", "Version", "Status"], srows) : `<p class="muted small">None of this style.</p>`) + deskTests(k);
  if (which === "day") {
    const lrows = old.batches.map((x) => [`Batch ${esc(x.batch)}`, String(x.variants), x.passing.length ? esc(x.passing.join(", ")) : "none",
      x.best ? `${esc(x.best.variant)}: ${x.best.passed} of ${x.best.of} bars, ${R(x.best.mean_r, 3)} a trade` : "not in data"]);
    arch += `<h3>The first day-strategy search</h3>` + labBars(old) + (lrows.length ? table("Edge-search batches", ["Batch", "Variants", "Passing every bar", "Best"], lrows, { numeric: [1] }) : `<p class="muted small">No batch of that search ran on this server.</p>`)
      + `<p class="small muted">${old.ledger_trials} trials counted in that search's own ledger. The holdout has been opened for: ${old.holdout_used.length ? esc(old.holdout_used.join(", ")) : "nothing"}.</p>`;
  } else {
    arch += keptSection(d) + section("Research books", sharpeBars(k.books, d.goal_sharpe) + growthLines(k.books) + checkChips(k.books) + heat(k.books) + bookTable(k.books, d.goal_sharpe) + `<p class="small muted">Each book was registered before it ran. A book joins the terminal only after it passes alone; the goal is a combined Sharpe of ${num(d.goal_sharpe, 1)} after costs.</p>`, { wide: true });
  }
  return section("How this desk works", howBox(b, which), { wide: true })
    + section("Where it stands", `<p class="desk-line"><span class="lab-light" title="${esc(L[1])}"><i style="background:${L[0]}"></i>${esc(L[1])}</span></p><p style="font-size:1.05rem;max-width:860px"><b>${esc(b.line)}</b></p>
      <h3>Next up</h3><ul class="desk-next">${b.next.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <details class="lab-goals-wrap"><summary><b>Today's tracker numbers</b> <span class="muted small">${k.armed ? "Armed." : "Not armed."} ${esc(k.state)}</span></summary>${today}${gauge(k)}<p class="small muted">As of ${esc(pt.day)}. Paper only: no order is ever placed.</p></details>`, { wide: true })
    + (which === "day" ? scanSection(X.scan) : "")
    + section("Paper accounts against SPY", paperCards(b, X), { wide: true })
    + section(which === "day" ? "Day strategies from the Lab" : "Swing strategies from the Lab", deskCards(b, lab, X) + (which === "day" ? `<p class="small"><a class="link-caps" href="#/lab/futures">Futures day trades are on the Lab's Futures tab →</a></p>` : ""), { wide: true })
    + `<details class="desk-archive"><summary><b>Archive</b> <span class="muted small">${which === "day" ? "The old tracker, the registered intraday tables and the first day-strategy search" : "The four older kept mixes, the old research books and the old tracker"}. Kept for the record; open to see them.</span></summary>${arch}</details>`
    + LABEL;
}

export async function bots([tab] = []) {
  const cur = ["day", "swing"].includes(tab) ? tab : "";
  const head = hero("Bots", cur === "day" ? "Day desk." : cur === "swing" ? "Swing desk." : "Strategies under test.",
    cur === "day" ? "Strategies that open and close inside one trading day. This page shows how the desk works, what is on paper now and how it is doing against SPY, and every day strategy worth watching. Paper only: no real money (orders, when on, go to an Alpaca paper account)."
      : cur === "swing" ? "Strategies that hold for days to weeks. This page shows how the desk works, what is on paper now and how it is doing against SPY, and every swing strategy worth watching. Paper only: nothing here places an order."
      : "Every strategy and mix keeps two records: the bot's own paper tracker, which nobody edits, and the trades members actually took. A strategy stays research until it passes every bar and then 20 to 30 days of paper trading.", { short: true, extra: tabs(cur) });
  if (cur) {
    const [d, lab, LJ, IC, scan] = await Promise.all([api("/api/research-bot/desks"), api("/api/research-bot/lab"), import("./lab.js"), import("./ichart.js"),
      cur === "day" ? api("/api/research-bot/market-scan").catch(() => null) : null]);
    LJ.labStyles(); LJ.useData(lab);
    after = (box) => { wire(box); wirePaperLive(box); IC.wireIcharts(box); };
    return head + deskView(d, cur, lab, { card: LJ.card, ichart: IC.ichart, scan });
  }
  const d = await api("/api/research-bot/strategies");
  const rows = d.items.map((i) => [`<a href="#/bot/${enc(i.kind)}/${enc(i.id)}/${i.version}">${esc(i.name)}</a>`, esc(i.kind === "mix" ? "mix" : i.style),
    `v${i.version}`, esc(i.status), String(i.signals), String(i.live_trades)]);
  const lr = d.last_run;
  return head
    + section("Strategies and mixes", (rows.length ? table("Strategies and mixes on the test site", ["Name", "Style", "Version", "Status", "Signals", "Live trades"], rows, { numeric: [4, 5] }) : empty("No rule strategy is in this site's tracker yet. The kept mixes and their paper accounts are on the Swing desk, and every test is in the Lab."))
      + (lr ? `<p class="small muted">Last run: ${esc(lr.orb ? lr.orb.verdict : "")}</p>` : "") + LABEL, { wide: true });
}

export async function bot([kind, id, rawVer]) {
  if (kind === "paper") return paperPage(String(id || "").split("?")[0]);
  const ver = String(rawVer || "").split("?")[0];
  const [t, card] = await Promise.all([api(`/api/research-bot/tracker/${enc(kind)}/${enc(id)}/${enc(ver)}`),
    api(`/api/research-bot/report/${enc(id)}`).catch(() => null)]);
  const o = t.owner, sb = t.side_by_side, f = card ? card.funnel : null;
  let html = hero(kind === "mix" ? "Mix" : `${o.style} strategy`, esc(o.name), card ? esc(card["1_verdict"]) : "No tester report for this one yet: not in data.",
    { short: true, extra: card && card.sample ? `<p class="small warn"><b>Sample data.</b> ${esc(card.sample)}</p>` : "" });
  if (card) {
    const pj = card["4_projections"], how = card["3_how"];
    html += section("The verdict", `${f ? `<p class="bot-funnel"><b>${f.signals}</b> signals → <b>${f.filled}</b> filled → <b>${f.closed}</b> closed · passed <b>${card.passed} of ${card.of}</b> bars</p>` : ""}${rail(card["7_full"].gate_rail)}`, { wide: true })
      + section("Why it might work", `<p>${esc(card["2_why"].hypothesis)}</p><p><b>Who is on the other side:</b> ${esc(card["2_why"].other_side)}.</p>`)
      + section("How to trade it", kv(Object.entries(how).map(([k, v]) => [esc(k.replace(/_/g, " ")), esc(typeof v === "object" ? JSON.stringify(v) : String(v))])), { alt: true })
      + section("Projections", pj.available ? table("Bootstrapped results, in R (10th / 50th / 90th percentile)", ["", "10th", "50th", "90th"],
        ["per_trade", "per_week", "per_month"].map((k) => [esc(k.replace("_", " ")), R(pj[k].p10), R(pj[k].p50), R(pj[k].p90)]), { numeric: [1, 2, 3] })
        + `<p class="small">Win rate ${pct(pj.win_rate, 0)} · ${o.style === "day" ? `${num(pj.trades_per_day, 1)} trades a day` : `${num(pj.trades_per_week, 1)} trades a week`} · worst drawdown in a year: ${R(pj.worst_dd_year_r.p50, 1)} typical, ${R(pj.worst_dd_year_r.p10, 1)} in a bad year.</p>` : empty("Not enough closed trades to project."))
      + section("Monte Carlo: one year", (() => { const mc = card["4b_monte_carlo"] || {}; if (!mc.available) return empty(mc.why || "Not in data.");
          const cs = ["upside", "base", "stress"].filter((c) => mc[c] && mc[c].p_positive_year != null);
          return table(`${mc.sims.toLocaleString("en-US")} simulated years of ${mc.trades_per_year} trades, redrawn from the out-of-sample trades`, ["Case", "Positive year", "+10R or more", "Year (10th / 50th / 90th)", "Worst drawdown (typical / bad)", "Longest losing streak"],
            cs.map((c) => { const v = mc[c]; return [esc(c === "upside" ? "best months only" : c), pct(v.p_positive_year, 0), pct(v.p_plus_10r, 0), `${R(v.year_r.p10, 1)} / ${R(v.year_r.p50, 1)} / ${R(v.year_r.p90, 1)}`, `${R(v.worst_dd_r.p50, 1)} / ${R(v.worst_dd_r.p10, 1)}`, `${v.longest_losing_streak.p50} (90th: ${v.longest_losing_streak.p90})`]; }), { numeric: [1, 2] })
            + `<p class="small muted">"Best months only" draws from the best third of months and stress from the worst third: they show the spread, not a chance. Read the base row for the odds. At ${num(mc.risk_per_trade_pct, 1)}% of the account risked per trade, the base year's middle case is ${pct((mc.base?.year_pct_at_risk?.p50 ?? 0) / 100, 1)}. ${esc(mc.note)}</p>`; })(), { alt: true })
      + section("Pros and cons", `<div class="two"><div><h3>For</h3><ul class="small">${card["5_pros_cons"].pros.map((x) => `<li>${esc(x)}</li>`).join("") || "<li>None yet.</li>"}</ul></div><div><h3>Against</h3><ul class="small">${card["5_pros_cons"].cons.map((x) => `<li>${esc(x)}</li>`).join("") || "<li>None.</li>"}</ul></div></div>`, { alt: true })
      + section("Trading style", kv(Object.entries(card["6_style"]).map(([k, v]) => [esc(k), esc(String(v))])))
      + section("Full statistics", `<details><summary>Every number from the tester</summary><pre class="small bot-pre">${esc(JSON.stringify({ realistic: card["7_full"].realistic, ideal: card["7_full"].ideal, random_baseline: card["7_full"].random_baseline, shuffled: card["7_full"].shuffled, deflated_sharpe: card["7_full"].deflated_sharpe, walk_forward: card["7_full"].walk_forward, splits: card["7_full"].splits, exits: card["7_full"].exits, costs: card["7_full"].costs, data: card.data_window || card["7_full"].data_used }, null, 1))}</pre></details>`, { alt: true });
  }
  html += section("Paper and live, side by side", `${kv([["Signals sent", String(sb.sent)], ["Taken by members", `${sb.taken}${sb.take_rate != null ? ` (${pct(sb.take_rate, 0)})` : ""}`],
      ["Missed", String(sb.missed)], ["Own ideas (no signal)", String(sb.own_ideas)],
      ["Average entry gap", sb.avg_entry_gap.usd == null ? "not in data" : `$${num(sb.avg_entry_gap.usd, 3)} · ${pct(sb.avg_entry_gap.pct, 2)} · ${R(sb.avg_entry_gap.r)}`],
      ["Average exit gap", sb.avg_exit_gap.usd == null ? "not in data" : `$${num(sb.avg_exit_gap.usd, 3)} · ${pct(sb.avg_exit_gap.pct, 2)} · ${R(sb.avg_exit_gap.r)}`]])}
      <p class="small muted">${esc(sb.note)}.</p>
      ${curves([{ name: "Ideal paper", cls: "ideal", pts: sb.curves.ideal }, { name: "Realistic paper", cls: "real", pts: sb.curves.realistic }, { name: "Live", cls: "live", pts: sb.curves.live }], "Cumulative R: ideal paper, realistic paper and live")}`, { wide: true })
    + section("Paper tracker", t.signals.length ? table(`Latest ${Math.min(25, t.signals.length)} of ${t.signals_total} signals (written by the bot; nobody edits it)`, ["When", "Name", "Signal price", "Stop", "Ideal R", "Realistic R", "Exit"],
      t.signals.slice().reverse().slice(0, 25).map((s) => [esc(String(s.ts).replace("T", " ").slice(0, 16)), esc(s.symbol), num(s.price, 2), s.stop == null ? "none" : num(s.stop, 2), R(s.ideal_r), R(s.real_r), esc(s.real_reason || s.fill_status || "open")]),
      { numeric: [2, 3, 4, 5] }) : empty("No signals yet."), { wide: true, alt: true })
    + section("Live tracker", (t.live.length ? table("Trades members took", ["Entry", "Name", "Signal", "Entry price", "Size", "Exit price", "Notes"],
      t.live.map((x) => [esc(x.entry_ts), esc(x.symbol), x.signal_id ? `#${x.signal_id}` : "own idea", num(x.entry_price, 2), num(x.size, 0), x.exit_price == null ? "open" : num(x.exit_price, 2), esc(x.notes || "")]), { numeric: [3, 4, 5] }) : empty("No live trades logged yet."))
      + (isAdmin() ? `<form id="lt-form" class="bot-form"><h3>Log a trade</h3>
        <label>Signal number (blank for your own idea) <input name="signal_id" inputmode="numeric"></label>
        <label>Name <input name="symbol" required maxlength="12"></label>
        <label>Side <select name="side"><option value="long">Long</option><option value="short">Short</option></select></label>
        <label>Entry time <input name="entry_ts" type="datetime-local" required></label>
        <label>Entry price <input name="entry_price" type="number" step="any" min="0" required></label>
        <label>Size (shares) <input name="size" type="number" step="any" min="0" required></label>
        <label>Exit time <input name="exit_ts" type="datetime-local"></label>
        <label>Exit price <input name="exit_price" type="number" step="any" min="0"></label>
        <label>Notes <input name="notes" maxlength="500"></label>
        <button class="btn" type="submit">Save trade</button></form>` : `<p class="small muted">Only admins can log or edit trades.</p>`) + LABEL);
  after = (box) => {
    const fm = $("#lt-form", box);
    fm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = Object.fromEntries([...new FormData(fm).entries()].filter(([, v]) => v !== ""));
      try { await post(`/api/research-bot/live/${enc(kind)}/${enc(id)}/${enc(ver)}`, body); toast("Trade saved."); location.hash = `#/bot/${enc(kind)}/${enc(id)}/${ver}?r=${Date.now()}`; }
      catch (err) { toast(err.message); }
    });
  };
  return html;
}
