// DAISY dashboard - the ML page: the shadow model, what it uses, how it has done and its latest scores.
// Research, not a signal. Every number comes from the server (abg/stocks/ml_shadow.page); this file only draws.
import { $, api, esc, num, pct, move, shortDate, hero, section, table, kv, empty, pill } from "./ui.js";
import { hbars, onPage, anchor, wireJumps } from "./views2.js";

let after = null;
export function afterRender(view, box) { const f = after; after = null; if (f) f(box); }
const NA = "not in data";
const enc = encodeURIComponent;
const sp = (x, d = 1) => (x == null ? NA : (x > 0 ? "+" : "") + pct(x, d));      // plain text, for chart labels
const LABEL = `<p class="muted small">Research, not a signal. Research, not advice. The model runs in shadow: it changes no pitch, rule or post.</p>`;

// lines over time: [{name, cls, pts:[{d, v}]}]; `ref` draws a flat reference line (0, 0.5, 1 ...)
function lines(series, { label, fmt = (v) => num(v, 2), ref = null } = {}) {
  const all = series.flatMap((s) => s.pts.map((p) => p.v)).filter((v) => v != null);
  if (all.length < 2) return `<p class="muted small">Not in data yet: too few points to draw.</p>`;
  const W = 640, H = 220, L = 46, B = 18, T = 8;
  const lo = Math.min(...all, ref ?? Infinity), hi = Math.max(...all, ref ?? -Infinity), span = hi - lo || 1;
  const n = Math.max(...series.map((s) => s.pts.length));
  const x = (i) => L + (n <= 1 ? 0 : (i / (n - 1)) * (W - L - 4)), y = (v) => T + (1 - (v - lo) / span) * (H - T - B);
  const path = (s) => { let d = "", pen = false; s.pts.forEach((p, i) => { if (p.v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(p.v).toFixed(1)} `; pen = true; }); return d; };
  const first = series[0].pts[0], last = series[0].pts[series[0].pts.length - 1];
  const end = (s) => { const v = [...s.pts].reverse().find((p) => p.v != null); return v ? fmt(v.v) : NA; };
  return `<figure class="fan-wrap"><svg class="fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">
    <text x="${L - 6}" y="${T + 10}" class="fan-tag muted" text-anchor="end">${esc(fmt(hi))}</text><text x="${L - 6}" y="${H - B}" class="fan-tag muted" text-anchor="end">${esc(fmt(lo))}</text>
    <text x="${L}" y="${H - 3}" class="fan-tag muted">${esc(shortDate(first.d))}</text><text x="${W - 4}" y="${H - 3}" class="fan-tag muted" text-anchor="end">${esc(shortDate(last.d))}</text>
    ${ref != null ? `<line x1="${L}" x2="${W}" y1="${y(ref).toFixed(1)}" y2="${y(ref).toFixed(1)}" stroke="var(--stroke-strong)" stroke-width="1" stroke-dasharray="4 3"/>${y(ref) - T > 22 && H - B - y(ref) > 14 ? `<text x="${L - 6}" y="${(y(ref) + 4).toFixed(1)}" class="fan-tag muted" text-anchor="end">${esc(fmt(ref))}</text>` : ""}` : ""}
    ${series.map((s) => `<path d="${path(s)}" fill="none" class="bot-${s.cls}" stroke-width="2" vector-effect="non-scaling-stroke"/>`).join("")}</svg>
    <figcaption class="small">${series.map((s) => `<span class="bot-key bot-${s.cls}">${esc(s.name)}: ${esc(end(s))}</span>`).join(" ")}</figcaption></figure>`;
}

// upright bars, one per item: [{label, value}]
function vbars(items, { label, fmt = (v) => num(v, 2), every = 1, mark = null } = {}) {
  const vals = items.map((i) => i.value).filter((v) => v != null);
  if (!vals.length) return `<p class="muted small">Not in data.</p>`;
  const W = 640, H = 200, L = 46, B = 18, T = 8, lo = Math.min(0, ...vals), hi = Math.max(0, ...vals), span = hi - lo || 1;
  const bw = (W - L - 4) / items.length, y = (v) => T + (1 - (v - lo) / span) * (H - T - B);
  return `<figure class="fan-wrap"><svg class="fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}: ${esc(items.map((i) => `${i.label} ${i.value == null ? NA : fmt(i.value)}`).join(", "))}">
    <text x="${L - 6}" y="${T + 10}" class="fan-tag muted" text-anchor="end">${esc(fmt(hi))}</text><text x="${L - 6}" y="${H - B}" class="fan-tag muted" text-anchor="end">${esc(fmt(lo))}</text>
    ${items.map((it, i) => it.value == null ? "" : `<rect x="${(L + i * bw + bw * 0.12).toFixed(1)}" y="${Math.min(y(it.value), y(0)).toFixed(1)}" width="${(bw * 0.76).toFixed(1)}" height="${Math.max(1, Math.abs(y(it.value) - y(0))).toFixed(1)}" fill="${it.color || (mark != null && i >= mark ? "var(--accent)" : it.value < 0 ? "var(--down)" : "var(--accent-fill)")}"><title>${esc(it.label)}: ${esc(fmt(it.value))}</title></rect>`).join("")}
    <line x1="${L}" x2="${W}" y1="${y(0).toFixed(1)}" y2="${y(0).toFixed(1)}" stroke="var(--stroke-strong)" stroke-width="1"/>
    ${items.map((it, i) => (i % every === 0 ? `<text x="${(L + i * bw + bw / 2).toFixed(1)}" y="${H - 3}" class="fan-tag muted" text-anchor="middle">${esc(it.label)}</text>` : "")).join("")}</svg></figure>`;
}

function csv(name, heads, rows) {                           // hand the table over as a file: formatting only, no maths
  const cell = (v) => (v == null ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const blob = new Blob([[heads, ...rows].map((r) => r.map(cell).join(",")).join("\n")], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

const periodRow = (name, p) => (!p || !p.months ? [name, NA, "—", "—", "—", "—", "—", "—", "—", "—"] :
  [name, `${p.months} (${esc(String(p.from).slice(0, 7))} to ${esc(String(p.to).slice(0, 7))})`, num(p.ic, 3), num(p.ic_t, 2), pct(p.ic_hit, 0),
    p.vs_names_month == null ? NA : move(p.vs_names_month, 2), p.vs_names_t == null ? "—" : num(p.vs_names_t, 2), move(p.excess_month, 2), num(p.excess_t, 2), `${pct(p.top_ann)} vs ${pct(p.spy_ann)}`]);
const groups = (p, label) => (!p || !p.months ? empty("Not in data.") : hbars((p.groups || []).map((v, i) => ({ label: ["Lowest fifth", "2nd", "Middle", "4th", "Top fifth"][i], value: v })), { fmt: (v) => sp(v, 2), label }));

export async function ml() {
  const d = await api("/api/stocks/ml");
  const l = d.latest, v = (l || {}).version || {}, ev = (l || {}).evidence || {}, bt = d.backtest, rec = d.record || {}, live = d.live || {};
  const P = (bt || {}).periods || {}, split = (bt || {}).split_year || 2021;
  const months = (bt || {}).months || [], years = (bt || {}).years || [];
  const imp = (l || {}).importance || [];
  const runs = rec.scored_runs || [];
  after = (box) => {
    wireJumps(box);
    $("#ml-csv-months", box)?.addEventListener("click", () => csv("daisy-ml-history-months.csv", ["month_end", "names", "rank_correlation", "top_fifth_return", "spy_return", "excess", "top_fifth_growth", "spy_growth", "rolling_ic", "rolling_hit_rate"],
      months.map((m) => [m.d, m.n, m.ic, m.top, m.spy, m.excess, m.top_cum, m.spy_cum, m.ic_roll, m.hit_roll])));
    $("#ml-csv-scores", box)?.addEventListener("click", () => csv(`daisy-ml-scores-${(l || {}).as_of || ""}.csv`, ["symbol", "score", "percentile", "in_top_fifth"], (d.scores || []).map((s) => [s.symbol, s.score, s.pct, s.in_top ? 1 : 0])));
    const q = $("#ml-find", box);
    q?.addEventListener("input", () => { const t = q.value.trim().toUpperCase(); for (const tr of box.querySelectorAll("#ml-all tbody tr")) tr.hidden = !!t && !tr.dataset.s.includes(t); });
    $("#ml-try", box)?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const s = String(new FormData(e.target).get("symbol") || "").trim().toUpperCase(), out = $("#ml-try-out", box);
      if (!s) return;
      out.innerHTML = `<p class="muted">Scoring ${esc(s)}…</p>`;
      try { out.innerHTML = reading((await api(`/api/stocks/ml-shadow?symbol=${enc(s)}`)).name); } catch (err) { out.innerHTML = `<p class="warn">${esc(err.message)}</p>`; }
    });
  };
  const head = hero("The ML layer", "A model that ranks stocks, kept in shadow.",
    l ? `It scored ${l.universe} names on the ${shortDate(l.as_of)} close (model ${esc(v.id || "")}). It never creates, removes or sizes a pitch: every forecast is logged and judged against what happened first.` : (d.empty || "Not in data yet."),
    { short: true, extra: `<p class="small">${pill("research, not a signal")} <a class="link-caps" href="#/research">Back to Strategy and research</a></p>` });
  if (!l) return head + section("Not in data yet", empty(d.empty || "The shadow model has not run on this server.") + LABEL, { wide: true });

  const what = `${anchor("ml-what")}<p>On each run the model reads 15 price and volume inputs for every S&amp;P core stock that clears a $5 price and $20M-a-day floor, turns each input into a rank across those stocks, and predicts which names will rank highest on return over the next ${v.horizon_sessions || 21} sessions. The top fifth (about ${l.top_n} names) is its pick list.</p>
    ${kv([["Model", esc(v.model || NA)], ["Version", esc(v.id || NA)], ["Scoring day", esc(l.as_of)], ["Names scored", String(l.universe)], ["Training rows", (v.train_rows || 0).toLocaleString("en-US")], ["Trained from", esc(v.train_from || NA)], ["Settings", `<span class="small">${esc(v.params || NA)}</span>`]])}
    <h3 style="margin:20px 0 6px">What moves the scores most today</h3>
    ${imp.length ? hbars(imp.map((i) => ({ label: i.label, value: i.effect })), { fmt: (x) => num(x, 4), label: "Average change in a score when one input is set to the middle rank" }) + `<p class="muted small">The average change in a name's score when that input is set to the middle rank. A longer bar means the model leans on it more.</p>`
      : `<p class="muted small">Not in data until the next shadow run. The 15 inputs: ${esc((d.inputs || []).map((i) => i.label).join(", "))}.</p>`}`;

  const study = ev.ic != null ? `<p class="small"><b>The study's after-cost figures stay the headline</b> (${esc(ev.study || "")}): rank correlation ${num(ev.ic, 3)} (t ${num(ev.ic_t, 2)}); the top fifth beat SPY by ${pct(ev.top_quintile_alpha)} a year (t ${num(ev.alpha_t, 2)}, the bar is ${num(ev.bar_t, 2)}); after ${split}, t ${num(ev.alpha_t_after_2021, 2)}. Verdict: ${esc(ev.verdict || "")}.</p>` : "";
  const hist = !bt ? `${anchor("ml-hist")}${study}${empty("The month-by-month history is not in data until the next shadow run writes it.")}` :
    `${anchor("ml-hist")}<p>${pill("back-test, not live")} The same model, replayed: refit on the first session of each year using only months that had already finished, then scored on every month end of that year (${months.length} months from ${bt.first_test_year}). Returns are the next ${l.version.horizon_sessions || 21} sessions, equal weight, <b>before costs</b>.</p>${study}
    ${table("By period: forecasts against what happened", ["Period", "Months", "Rank correlation", "t", "Months above 0", "Top fifth vs the average name, a month", "t", "Top fifth vs SPY, a month", "t", "Annualised, top fifth vs SPY"],
      [periodRow("All", P.all), periodRow(`Before ${split}`, P.before_split), periodRow(`Since ${split}`, P.since_split)], { numeric: [2, 3, 4, 5, 6, 7, 8] })}
    <p class="small"><b>Read the "average name" column first.</b> ${esc(bt.fair_note || "The gap to SPY is flattered by survivorship; the fairer test is the top fifth against the average scored name.")}</p>
    <div class="two"><div><h3>Growth of $1</h3>${lines([{ name: "Top fifth", cls: "live", pts: months.map((m) => ({ d: m.d, v: m.top_cum })) }, { name: "SPY", cls: "ideal", pts: months.map((m) => ({ d: m.d, v: m.spy_cum })) }], { label: "Growth of one dollar, the model's top fifth against SPY, month by month", fmt: (x) => "$" + num(x, 1) })}</div>
      <div><h3>Top fifth minus the average name, by year</h3>${vbars(years.map((y) => ({ label: "’" + String(y.year).slice(2), value: y.vs_names != null ? y.vs_names : y.excess })), { label: "Top fifth return minus the average scored name, by year", fmt: (x) => sp(x, 0), every: Math.ceil(years.length / 14) })}</div></div>
    <div class="two"><div><h3>Rank correlation, rolling ${bt.roll} months</h3>${lines([{ name: `Rolling ${bt.roll}-month average`, cls: "real", pts: months.map((m) => ({ d: m.d, v: m.ic_roll })) }], { label: "Rolling rank correlation of forecast with outcome", fmt: (x) => num(x, 3), ref: 0 })}</div>
      <div><h3>How often the top fifth beat SPY, rolling ${bt.roll} months</h3>${lines([{ name: "Share of months", cls: "real", pts: months.map((m) => ({ d: m.d, v: m.hit_roll })) }], { label: "Rolling share of months the top fifth beat SPY", fmt: (x) => pct(x, 0), ref: 0.5 })}</div></div>
    <h3 style="margin:22px 0 6px">Does a higher score mean a higher return?</h3>
    <p class="small">Each month the names are split into five groups by score. If the model works, the bars rise from the lowest fifth to the top fifth. The value is each group's average return over the next month, minus the average of all scored names.</p>
    <div class="two"><div><h4>All months</h4>${groups(P.all, "Average next-month return by score group, all months")}</div><div><h4>Since ${split}</h4>${groups(P.since_split, `Average next-month return by score group, since ${split}`)}</div></div>
    ${table("By year", ["Year", "Months", "Rank correlation", "Top fifth", "Average name", "SPY", "Top fifth minus average name", "Top fifth minus SPY"], years.map((y) => [y.year, y.months, num(y.ic, 3), move(y.top), y.names == null ? NA : move(y.names), move(y.spy), y.vs_names == null ? NA : move(y.vs_names), move(y.excess)]), { numeric: [1, 2, 3, 4, 5, 6, 7] })}
    <p class="muted small">${esc(bt.year_note || "")}</p>
    <details><summary>Every month (${months.length} rows)</summary>${table("Month by month", ["Month end", "Names", "Rank correlation", "Top fifth", "SPY", "Excess"], [...months].reverse().map((m) => [esc(m.d), m.n, num(m.ic, 3), move(m.top), move(m.spy), move(m.excess)]), { numeric: [1, 2, 3, 4, 5] })}</details>
    <p><button class="btn small" id="ml-csv-months" type="button">Download the monthly table (CSV)</button></p>
    <p class="muted small">${esc(bt.caveat || "")}. ${esc(bt.method || "")}. Built ${esc(String(bt.made_at || "").slice(0, 10))}.</p>`;

  const liveRec = `${anchor("ml-live")}<p>From the day the model was frozen, each run's forecast is scored ${l.version.horizon_sessions || 21} sessions later: the top fifth's return against SPY, and the rank correlation. This is the record that counts.</p>`
    + (rec.months ? kv([["Months scored", String(rec.months)], ["Top fifth vs SPY, average", move(rec.avg_excess, 2)], ["Months it beat SPY", pct(rec.beat_spy, 0)], ["Rank correlation, average", num(rec.avg_ic, 3)]])
      + vbars(runs.map((r) => ({ label: String(r.as_of).slice(5), value: r.excess })), { label: "Top fifth minus SPY over the next 21 sessions, by scored run", fmt: (x) => sp(x, 1), every: Math.ceil(runs.length / 12) })
      + table("Scored runs", ["Scoring day", "Model", "Names", "Top fifth", "SPY", "Excess", "Rank correlation"], [...runs].reverse().map((r) => [esc(r.as_of), esc(r.version || ""), r.names, move(r.top_ret), move(r.spy_ret), move(r.excess), num(r.ic, 3)]), { numeric: [2, 3, 4, 5, 6] })
      : empty("Not in data yet: the first forecast was logged in December 2026 and is scored 21 sessions after it was made."))
    + `<p class="muted small">${esc(rec.note || "")}</p>`;

  const dist = d.distribution;
  const scores = d.scores || [];
  const now = `${anchor("ml-now")}<div class="two"><div><h3>Spread of today's scores</h3>${dist ? vbars(dist.counts.map((c, i) => ({ label: i === 0 ? num(dist.lo, 2) : i === dist.counts.length - 1 ? num(dist.hi, 2) : "", value: c })), { label: "How many names fall in each score band", fmt: (x) => num(x, 0), mark: dist.top_cut != null ? Math.floor((dist.top_cut - dist.lo) / dist.step) : null }) + `<p class="muted small">Names per score band, lowest score on the left. The brighter bars are the top fifth (a score of ${num(dist.top_cut, 3)} or more).</p>` : empty("Not in data.")}</div>
      <div><h3>Top of the list</h3>${table(`Top 10 of ${l.universe} on the ${shortDate(l.as_of)} close`, ["#", "Ticker", "Percentile", "What moves its score most"], scores.slice(0, 10).map((s, i) => [i + 1, `<a href="#/explore/${enc(s.symbol)}"><b>${esc(s.symbol)}</b></a>`, pct(s.pct, 0), esc(s.why || "—")]), { numeric: [0, 2] })}</div></div>
    <details><summary>Every scored name (${scores.length})</summary><p><label class="small">Find a ticker <input id="ml-find" maxlength="12" autocomplete="off"></label></p>
      <div class="table-wrap"><table id="ml-all"><caption>All scores on the ${esc(shortDate(l.as_of))} close, highest first</caption><thead><tr><th>#</th><th>Ticker</th><th class="num">Score</th><th class="num">Percentile</th><th>Group</th></tr></thead>
      <tbody>${scores.map((s, i) => `<tr data-s="${esc(s.symbol)}"><td>${i + 1}</td><td><a href="#/explore/${enc(s.symbol)}">${esc(s.symbol)}</a></td><td class="num">${num(s.score, 4)}</td><td class="num">${pct(s.pct, 0)}</td><td>${s.in_top ? "top fifth" : ""}</td></tr>`).join("")}</tbody></table></div></details>
    <p><button class="btn small" id="ml-csv-scores" type="button">Download today's scores (CSV)</button></p>`;

  const names = live.names || [];
  const beyond = `${anchor("ml-beyond")}<p>${esc(live.how || "")}</p>`
    + (live.ready ? `<form id="ml-try" class="bot-form"><label>Score any ticker now <input name="symbol" required maxlength="12" autocomplete="off"></label><button class="btn" type="submit">Score it</button></form><div id="ml-try-out"></div>` : `<p class="muted">${esc(live.note || NA)}</p>`)
    + (names.length ? table("Names scored live, newest first", ["Scoring day", "Ticker", "Percentile", "Next 21 sessions", "Flags"], names.map((n) => [esc(n.as_of), `<a href="#/explore/${enc(n.symbol)}">${esc(n.symbol)}</a>`, pct(n.pct, 0), n.fwd == null ? `<span class="muted">${NA} yet</span>` : move(n.fwd), `<span class="small">${esc((n.flags || []).join("; "))}</span>`]), { numeric: [2, 3] })
      : live.ready ? empty("No name outside the S&P core has been scored yet. Open one in Explore or a test pitch, or use the box above.") : "")
    + `<p class="muted small">These readings are out of sample by design and are kept apart from the record above. They are logged so we can see later whether the model says anything useful about names it never learned on.</p>`;

  return head
    + `<div class="grid">${onPage([["ml-what", "What it is"], ["ml-hist", "The history"], ["ml-live", "Live record"], ["ml-now", "Today's scores"], ["ml-beyond", "Beyond the S&P"]])}</div>`
    + section("What it is", what, { wide: true })
    + section("The history · back-test", hist, { wide: true, alt: true })
    + section("Live shadow record", liveRec, { wide: true })
    + section("Today's scores", now, { wide: true, alt: true })
    + section("Beyond the S&P · scored live", beyond, { wide: true })
    + section("Limits", `<ul class="feed"><li><b>Not proven.</b> The model is under the multiple-testing bar in the study and weaker since ${split}. It stays in shadow until the live record says otherwise.</li>
      <li><b>Survivorship.</b> It learned on today's S&amp;P members, so companies that left the index are missing. That flatters every number in the history.</li>
      <li><b>Before costs.</b> The month-by-month history ignores trading costs; the study's figures include them.</li>
      <li><b>Price and volume only.</b> It knows nothing about earnings, news or valuation.</li></ul>${LABEL}`, { alt: true });
}

// one name's reading, used by the box on this page
export function reading(m) {
  if (!m) return `<p class="muted">Not in data: the shadow model has not run on this server.</p>`;
  if (!m.scored) return `<p class="muted">${esc(m.why || "Not scored.")}</p>`;
  return `<p><b>${esc(m.symbol)}</b>: ${pct(m.pct, 0)} mark of the scored names on the ${esc(shortDate(m.as_of))} close${m.in_top ? ", in the top fifth" : ""}. ${(m.reasons || []).length ? `What moves its score most: ${m.reasons.map((r) => `${esc(r.label)} (${r.effect > 0 ? "helps" : "hurts"})`).join(", ")}.` : ""}</p>
    ${m.out_of_sample ? `<p class="small warn">Out of sample: ${esc((m.flags || []).join("; "))}.</p>` : ""}<p class="muted small">Research, not a signal. Model ${esc(m.version || "")}.</p>`;
}
