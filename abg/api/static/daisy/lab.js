// DAISY dashboard - the Lab: every stored test with a rating against goals the reader sets, a plain-words
// explanation, projections, and a queue of test ideas that wait for an admin's yes. The goals change the view only.
// Every number comes from /api/research-bot/lab (computed in Python). Research, not a signal. Research, not advice.
import { $, api, post, esc, state, toast, num, pct, hero, section, table, empty, pill } from "./ui.js";
import { growthLines, fanChart, wire, botTabs } from "./bots.js";
import { paperSection, loadPaper } from "./papertrack.js";
import { orderSection, loadOrders } from "./orderlog.js";
import { ichart, wireIcharts } from "./ichart.js";
import { runningSection, loadRunning } from "./running.js";
import { opsSection, loadOps, opsClick } from "./opsdeck.js";
import { lessonsSection, loadLessons, loadPaperLearn, paperLearnSection } from "./lessons.js";

let after = null;
// styles for the futures tab and the Explained panel load with the Lab, so the dashboard's first load stays small
export function labStyles() {
  if (document.getElementById("labx-css")) return;
  const l = document.createElement("link");
  l.id = "labx-css"; l.rel = "stylesheet"; l.href = new URL("./labx.css", import.meta.url).href;
  document.head.appendChild(l);
}
export function afterRender(view, box) { const f = after; after = null; if (f) f(box); }
const isAdmin = () => state.role === "admin";
const nd = (x, f) => (x == null ? "not in data" : f(x));
const G = { sharpe: 1.2, max_dd: -0.2, beat_spy: true }, DEF = { ...G };
let data = null, timer = 0;
const picked = null;                                     // the picked test now opens on its own page (#/labtest/<id>)
const q = () => `/api/research-bot/lab?sharpe=${G.sharpe}&max_dd=${G.max_dd}&beat_spy=${G.beat_spy}${picked ? `&detail=${encodeURIComponent(picked)}` : ""}`;
const grade = (r) => `<span class="lab-grade lab-${esc(r.grade)}" title="Score ${num(r.score, 0)} of 100${r.capped_by_holdout ? ", capped because its final exam failed" : ""}">${esc(r.grade)}</span>`;
const yes = (v) => (v == null ? `<span class="muted">not in data</span>` : v ? `<span class="up">yes</span>` : `<span class="down">no</span>`);

function goalsBox() {
  return `<form id="lab-goals" class="lab-goals" onsubmit="return false">
    <div><label for="lg-s">Sharpe goal <b id="lg-s-v">${num(G.sharpe, 2)}</b></label><input id="lg-s" type="range" min="0.5" max="2" step="0.05" value="${G.sharpe}"></div>
    <div><label for="lg-d">Worst drop allowed <b id="lg-d-v">${pct(-G.max_dd, 0)}</b></label><input id="lg-d" type="range" min="5" max="50" step="1" value="${Math.round(-G.max_dd * 100)}"></div>
    <div><label style="display:inline-flex;gap:8px;align-items:center;color:inherit"><input id="lg-b" type="checkbox"${G.beat_spy ? " checked" : ""}> Must beat SPY over the same years</label></div>
    <div><button class="btn small" type="button" id="lg-reset">Back to the registered goals</button></div></form>
    <p class="muted small">Moving a goal re-rates and re-orders the tests below. It never changes a test's registered verdict or its pass bars.</p>`;
}
const TIP = {
  pf: "Profit factor: what the winning months made divided by what the losing months lost, after costs. Above 1.0 it made more than it lost. The goal, beside Sharpe 1.2: at least 2.0 by month and above SPY's, a return a year above SPY's, and a worst drop within 20%.",
  sharpe: "Sharpe: return above cash for each unit of risk taken. SPY is about 0.5 to 0.7 over long periods. The goal here is 1.2 after costs.",
  wf: "Walk-forward: the rule is set using only earlier data, then scored on the years that follow, so the score is not fitted to the years it is scored on.",
  bar: "Evidence bar: how strong a result must be before luck is an unlikely explanation. It rises with every idea tried, because trying many ideas makes a lucky one likely.",
  dd: "Worst drop: the largest fall from a high to a later low in the back-test.",
};
const term = (k, text) => `<span class="term" title="${esc(TIP[k])}">${esc(text)}</span>`;
function plainBox(d) {
  const p = (tab === "futures" ? d.futures || {} : d).plain, b = p && p.best;
  if (!p) return "";
  const top = Math.max(p.goal, b && b.sharpe != null ? b.sharpe : 0, b && b.spy != null ? b.spy : 0) * 1.1 || 1;
  const row = (label, v, note) => `<li><span>${label}</span><span class="lab-meter"><i style="width:${v == null ? 0 : Math.max(0, Math.round((v / top) * 100))}%"></i></span><span class="num">${v == null ? "not in data" : num(v, 2)}${note ? ` <span class="muted small">${esc(note)}</span>` : ""}</span></li>`;
  return `<p style="font-size:1.05rem"><b>${esc(p.line)}</b></p>`
    + (b ? `<ul class="lab-parts" style="max-width:720px">${row(`Best candidate: ${esc(b.name)}`, b.sharpe, b.basis)}${row(`The ${term("sharpe", "Sharpe")} goal`, p.goal, "")}${row("SPY, same period", b.spy, "")}</ul>
      <p class="small"><b>Two goal lines:</b> ${term("sharpe", "Sharpe")} of ${num(p.goal, 1)}, and the ${term("pf", "profit factor")} goal (${esc(p.pf_goal_words || "")}).${p.reach_both_goals && p.reach_both_goals.length ? ` Reaching both on the back-test: ${p.reach_both_goals.map(esc).join(", ")}.` : ""}</p>
      <p class="muted small">The best candidate is not a pass: see its card for why. A back-test Sharpe is an estimate, not a promise.</p>` : "");
}
function summary(d) {
  const s = (tab === "futures" ? d.futures || {} : d).summary, st = (k, v, sub) => `<div class="stat"><span class="caps muted">${k}</span><span class="v num">${v}</span><span class="muted small">${sub}</span></div>`;
  if (!s) return "";
  return plainBox(d) + `<div class="stats">${st("Results listed", String(s.tests), s.ledger_trials ? `of at least ${s.ledger_trials} trials counted${tab === "futures" ? ", stocks and futures together" : "; see the note below"}` : "each registered before it ran")}${st("Passed their own bars", String(s.passed_registered), "the registered verdict")}
    ${st("Meet your goals", String(s.meet_goals), `Sharpe ${num(d.goals.sharpe, 2)}, drop within ${pct(-d.goals.max_dd, 0)}${d.goals.beat_spy ? ", beats SPY" : ""}`)}
    ${st("Close", String(s.close), "Sharpe 0.8 or better, short of your goals")}</div>`;
}
// protocol v3.1: the walk-forward Sharpe since 2020, with its give-or-take and SPY over the same days; never computed here
const recentCell = (r) => (r && r.recent_wf_sharpe != null ? `<b>${num(r.recent_wf_sharpe, 2)}</b>${r.recent_wf_se != null ? ` <span class="muted small">±${num(r.recent_wf_se, 2)}</span>` : ""}<br><span class="muted small">SPY ${r.spy_recent_sharpe != null ? num(r.spy_recent_sharpe, 2) : "not in data"}</span>` : `<span class="muted small">not in data</span>`);
const BADGE = { pass: ["Pass", "var(--up)"], candidate: ["Candidate", "var(--warn)"], closed: ["Closed", "var(--muted)"] };
const money = (x) => `$${Number(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
function paperLine(t, bare = false) {
  const c = t.card, u = c.under_test, r = c.paper;
  let out = "";
  if (u) out += `<p class="small"><b>Under test on paper</b> since ${esc(u.since)}, from ${money(u.start_equity)}: ${u.value != null ? `<b>${money(u.value)}</b> (${pct(u.total_return, 2)}) after ${u.sessions} session${u.sessions === 1 ? "" : "s"}, as of ${esc(u.as_of)}` : u.tracked ? "no session yet. The first one arrives with the next nightly paper run" : "not in data. The nightly paper tracker does not follow this book yet, so it has to be added before a record starts"}. Paper only: no order is placed.</p>`;
  else if (r) out += `<p class="small muted">Paper record since ${esc(r.track_from || "not in data")}: ${r.sessions == null ? "not in data" : `${r.sessions} sessions`}, ${r.total_return == null ? "return not in data" : pct(r.total_return, 2)}. A few sessions say almost nothing.</p>`;
  if (c.can_approve && isAdmin() && !bare) out += `<div><button class="btn small" type="button" data-paper="${esc(t.id)}">Approve for paper</button><p class="muted small" style="margin:6px 0 0">Starts a ${money(d0().paper_log.start_equity)} paper account labelled under test. Never an order.</p></div>`;
  return out;
}
const d0 = () => data;
export function useData(d) { if (!data) data = d; }       // the desk pages draw Lab cards before the Lab page has loaded
// "profit x": the growth multiple a month and a year (not the profit factor); lines 1.10x realistic, 1.2x stretch
const xm = (x) => `${num(x, 3)}x`;
const pxCell = (p) => (p == null ? "not in data" : `<span title="${esc(p.basis)}. Realistic line 1.10x a month, stretch 1.2x."><b>${xm(p.monthly)}</b>/mo${p.yearly == null ? "" : ` <span class="muted">${num(p.yearly, 2)}x/yr</span>`}</span>${p.meets_stretch ? ` <span class="pill desk-ok">stretch met</span>` : p.meets_realistic ? ` <span class="pill">realistic met</span>` : ""}`);
const line = (k, v) => `<div style="display:flex;justify-content:space-between;gap:12px;padding:3px 0;border-top:var(--hair) solid var(--stroke)"><span class="muted">${k}</span><span class="num" style="text-align:right;white-space:nowrap">${v}</span></div>`;
// profit factor from the stored daily returns (computed on the server): since 2020 first, whole history beside it
const pfDay = (p) => (p ? (p.recent != null ? p.recent : p.full) : null);
const pfCell = (t) => { const g = t.pf_goal || {}; return g.monthly == null ? "not in data" : `<b>${num(g.monthly, 2)}</b> <span class="muted">SPY ${nd(g.spy_monthly, (x) => num(x, 2))}</span> ${g.meets ? `<span class="pill desk-ok">goal met</span>` : ""}`; };
const PFW = { monthly_at_least_2: "under 2.0", above_spy_profit_factor: "not above SPY's", return_above_spy: "return under SPY's", drop_within_20: "drop deeper than 20%" };
const goalCell = (g) => (g.meets ? `<span class="pill desk-ok">meets</span>` : esc([...g.fails.map((k) => PFW[k]), ...(g.not_in_data.length ? ["SPY comparison not in data"] : [])].join(", ")));
function regrade(d) {
  const g = d.pf_regrade, by = Object.fromEntries(d.tests.map((t) => [t.id, t]));
  if (!g || !g.order.length) return empty("No stored daily series on this server, so profit factor is not in data.");
  const row = (id) => { const t = by[id], p = t.pf, q = t.pf_goal, mv = t.sharpe_rank - t.pf_rank; return [`${t.pf_rank}`, `<b>${open(t, t.card.plain_name)}</b><br><span class="small muted">${esc(t.batch)}</span>`, `<b>${num(q.monthly, 2)}</b>`, nd(q.spy_monthly, (x) => num(x, 2)), nd(pfDay(p), (x) => num(x, 2)),
    nd(t.headline, (x) => num(x, 2)), nd(fullS(t), (x) => num(x, 2)), `${nd(t.cagr, (x) => pct(x, 1))} <span class="muted small">SPY ${nd(t.spy_cagr, (x) => pct(x, 1))}</span>`, nd(t.max_dd, (x) => pct(x, 1)), goalCell(q), `${t.sharpe_rank}${mv ? ` <span class="muted small">${mv > 0 ? "up" : "down"} ${Math.abs(mv)}</span>` : ""}`, esc(t.verdict)]; };
  const head = ["Rank", "Strategy", "Profit factor, by month", "SPY, same days", "By day", "Sharpe 2020-now", "Sharpe 2016-now", "Return a year", "Worst drop", "Profit factor goal", "Rank by Sharpe", "Verdict"];
  const opt = { numeric: [0, 2, 3, 4, 5, 6, 7, 8, 10] };
  const top = g.order.slice(0, 12).map(row), rest = g.order.slice(12).map(row), both = g.meets_with_sharpe_goal.map((id) => esc(by[id].card.plain_name));
  return `<p><b>The profit factor goal, beside Sharpe ${num(d.goals.sharpe, 1)}:</b> ${esc(g.rule_words)}. ${g.meets.length} of ${g.with_series} results with a stored series meet it, and ${both.length} of those also reach Sharpe ${num(d.goals.sharpe, 1)}${both.length ? `: ${both.join(", ")}` : ""}. Reaching both goal lines is not a pass: the evidence bar, the cost and regime checks and paper trading still apply.</p>`
    + table("Strategies ranked by profit factor", head, top, opt)
    + (rest.length ? `<details><summary><b>The other ${rest.length}</b></summary>${table("The rest, ranked by profit factor", head, rest, opt)}</details>` : "")
    + `<p class="small muted">${esc(g.note)} "By month" is the same sum over calendar months, since 2020 where the series reaches back. ${g.without_series ? `${g.without_series} older results have no stored series and read "not in data". ` : ""}A book can rank high here with a tiny return, which is why the goal also asks for a return above SPY's. "Up" or "down" is how far the rank moves against the rank by Sharpe.</p>`;
}
const open = (t, text) => `<a class="lab-open" href="#/labtest/${encodeURIComponent(t.id)}">${esc(text)}</a>`;
const pillFor = (t) => { const c = t.card, b = BADGE[c.badge] || BADGE.closed;
  return `<span class="pill" style="border-color:${b[1]};color:${b[1]}">${t.owner_veto ? "Passes (owner veto, hindsight)" : c.group === "hindsight" ? "Hindsight" : t.soft_drop && t.soft_drop.startsWith("passes (soft drop)") ? "Passes (soft drop)" : t.verdict === "passes" && c.badge === "candidate" ? "Passed, under goal" : b[0]}</span>`; };
const paperBadge = (c) => `<span class="lab-paper lab-paper-${esc(c.paper_stopped ? "stopped" : c.paper_status || "none")}">${esc(c.paper_words || "Not on paper")}</span>`;
// admin buttons: hide or show, stop or resume paper, approve for paper (each one log line on the server; never an order)
function actions(t, big = false) {
  if (!isAdmin()) return "";
  const c = t.card, cls = big ? "btn" : "btn small", b = [];
  if (c.can_stop) b.push(`<button class="${cls}" type="button" data-stop="${esc(t.id)}">Stop paper trading</button>`);
  if (c.can_resume) b.push(`<button class="${cls}" type="button" data-resume="${esc(t.id)}">Resume paper trading</button>`);
  b.push(c.hidden ? `<button class="${cls}" type="button" data-show="${esc(t.id)}">Show in the Lab again</button>` : `<button class="${cls} quiet" type="button" data-hide="${esc(t.id)}">Hide from the Lab</button>`);
  return `<div class="lab-actions">${b.join("")}</div>`;
}
// verdict light and the one-year Monte Carlo band (5th to 95th percentile of $100,000, median line), drawn inline
const LIGHT = { green: "var(--up)", amber: "var(--warn)", red: "var(--down)" };
const light = (c) => (c.light ? `<span class="lab-light" title="${esc(c.light.words)}"><i style="background:${LIGHT[c.light.color] || "var(--muted)"}"></i>${esc(c.light.words)}</span>` : "");
function fanMini(f) {
  if (!f || !f.p50) return "";
  const W = 220, H = 54, all = [...f.p5, ...f.p95], lo = Math.min(...all, 1), hi = Math.max(...all, 1), n = f.p50.length - 1;
  const x = (i) => (i / n) * W, y = (v) => H - 4 - ((v - lo) / (hi - lo || 1)) * (H - 8);
  const band = f.p95.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).concat(f.p5.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse()).join(" ");
  const mid = f.p50.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const end = (a) => money(a[a.length - 1] * 100000);
  return `<figure class="lab-fan" title="${f.paths} one-year paths drawn from its own back-test days: an estimate from the past, not a forecast">
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="One-year range"><line x1="0" x2="${W}" y1="${y(1).toFixed(1)}" y2="${y(1).toFixed(1)}" stroke="var(--stroke)" stroke-dasharray="3 3"/><polygon points="${band}" fill="#4e9af1" opacity=".18"/><polyline points="${mid}" fill="none" stroke="#4e9af1" stroke-width="1.6"/></svg>
    <figcaption class="small muted">$100k in a year: ${end(f.p5)} to ${end(f.p95)}, middle ${end(f.p50)} · ${pct(f.losing_year, 0)} of paths lose money</figcaption></figure>`;
}
const variantBtn = (t, big = false) => `<button class="${big ? "btn" : "btn small"} quiet" type="button" data-variant="${esc(t.id)}" data-variant-name="${esc(t.card.plain_name)}">Make a variant</button>`;
// "Explained": the family's write-up from docs/lab_explained.json (what, why, rules, result, what to watch, lesson)
const EX = [["what", "What it does"], ["why", "Why it might work"], ["rules", "The exact rules"], ["result", "What the result showed"], ["watch", "What to look for"], ["lesson", "Lesson for next time"]];
function explainedBox(t, open = false) {
  const x = t.explained;
  if (!x) return `<details class="lab-ex"><summary>Explained</summary><p class="small muted">Not written yet. The thread that ran this test adds its explanation from the research record (docs/29).</p></details>`;
  const part = (v) => (Array.isArray(v) ? `<ul>${v.map((y) => `<li>${esc(y)}</li>`).join("")}</ul>` : `<p>${esc(v)}</p>`);
  return `<details class="lab-ex"${open ? " open" : ""}><summary>Explained${open ? `: ${esc(x.title)}` : ""}${x.untested ? ' <span class="pill">untested engine</span>' : ""}</summary>
    ${open ? "" : `<p class="small"><b>${esc(x.title)}</b></p>`}${x.variant ? `<p class="small"><b>This version:</b> ${esc(x.variant)}</p>` : ""}
    ${x.summary ? `<div class="lab-ex-sum lab-ex-${x.worked === true ? "yes" : x.worked === false ? "no" : "mixed"}"><h4>${x.worked === true ? "Why it worked" : x.worked === false ? "Why it did not work" : "Why it worked, or did not"}</h4><div class="small">${part(x.summary)}</div></div>` : ""}
    ${EX.filter(([k]) => x[k]).map(([k, h]) => `<h4>${h}</h4><div class="small">${part(x[k])}</div>`).join("")}
    <p class="small muted">${x.by ? `Written by the ${esc(x.by)}` : "Written from the research record"}${x.updated ? `, ${esc(x.updated)}` : ""}. An explanation, not a signal.</p></details>`;
}
// stocks and futures are listed apart: d.tests is the stock list, d.fut the futures list
function split(d) { d.all = d.tests; d.fut = d.tests.filter((t) => t.asset === "futures"); d.tests = d.tests.filter((t) => t.asset !== "futures"); return d; }
const futPill = `<span class="pill lab-fut">futures</span>`;
// holding style of a futures test (scalp = an average hold of about 5 minutes or less), computed in Python
const FH = { show: "all" };
const holdPill = (t) => { const h = t.hold; if (!h || !h.style) return "";
  return `<span class="pill lab-hold lab-hold-${esc(h.style)}" title="${h.avg_hold_min != null ? `Average hold ${num(h.avg_hold_min, 1)} minutes (measured)` : "As its write-up labels it; the average hold is not in data"}">${esc(h.style)}</span>`; };
function futLines(t) {
  const f = t.futures;
  if (t.asset !== "futures") return "";
  if (!f) return `<p class="small muted" style="margin:0">${esc(t.asset_note || "Points and dollars per contract: not in data for this result.")}</p>`;
  const bits = [f.instrument && `<b>${esc(f.instrument)}</b>`, f.points_per_trade != null && `${num(f.points_per_trade, 2)} points a trade`, f.usd_per_contract_per_trade != null && `$${num(f.usd_per_contract_per_trade, 0)} a contract a trade after costs`,
    f.cost_per_contract_usd != null && `costs $${num(f.cost_per_contract_usd, 2)} a contract`, f.trades != null && `${num(f.trades, 0)} trades`, f.sessions != null && `${num(f.sessions, 0)} sessions`,
    f.win_rate != null && `wins ${pct(f.win_rate, 0)}`, f.avg_hold_min != null && `average hold ${num(f.avg_hold_min, 1)} min`, f.pf_per_trade != null && `profit factor per trade ${num(f.pf_per_trade, 2)}`,
    f.benchmark && `benchmark: ${esc(f.benchmark)}${f.benchmark_sharpe != null ? ` (Sharpe ${num(f.benchmark_sharpe, 2)})` : ""}`].filter(Boolean);
  return `<p class="small" style="margin:0">${bits.join(" · ")}</p>${t.asset_note ? `<p class="small muted" style="margin:0">${esc(t.asset_note)}</p>` : ""}`;
}
// what sits under the futures cards: how futures results are measured, and the futures ideas waiting in the queue
function futBox(d) {
  const f = d.futures || {};
  const ideas = (f.ideas || []).map((r) => `<li><b>${esc(r.title || "Untitled idea")}</b> <span class="pill">${esc(r.status || "")}</span>${r.batch ? ` <span class="small muted">${esc(r.batch)}</span>` : ""}<br><span class="small">${esc((r.next || {}).words || "")}</span></li>`).join("");
  return `<details class="lab-goals-wrap"><summary><b>How futures results are measured</b> <span class="muted small">${esc(f.line || "No futures result yet.")}</span></summary>
    <ul class="small lab-fut-units">${(f.units || []).map((u) => `<li>${esc(u)}</li>`).join("")}</ul>
    ${(d.fut || []).length && !f.with_units ? `<p class="small muted">Points and dollars per contract: not in data yet. No stored futures result carries those figures.</p>` : ""}</details>
    <h3>Futures ideas in the Lab's queue</h3>${ideas ? `<ul class="lab-fut-ideas">${ideas}</ul>` : `<p class="muted small">None yet. Add one on the Ask the Lab tab.</p>`}
    <p class="muted small">Stock strategies are on the Stock strategies tab. Nothing on this page places an order.</p>`;
}
const fullS = (t) => (t.recent || {}).full_wf_sharpe;             // walk-forward Sharpe over the whole sample (2016 or the first day on); display only
const nd2 = (x) => (x == null ? "not in data" : num(x, 2));
export function card(t, bare = false) {      // bare: the desk pages show the same card without the Lab's admin buttons
  const c = t.card, b = BADGE[c.badge] || BADGE.closed, rec = t.recent && t.recent.recent_wf_sharpe != null;
  const spyS = rec ? t.recent.spy_recent_sharpe : t.spy_sharpe, spy = (v, f) => (v == null ? "" : ` <span class="muted">SPY ${f(v)}</span>`);
  const rows = [];
  if (t.headline != null) rows.push(line(rec ? `${term("sharpe", "Sharpe")} ${term("wf", "2020-now")}` : `${term("sharpe", "Sharpe")} (full history)`, `<b>${num(t.headline, 2)}</b>${spy(spyS, (x) => num(x, 2))}`));
  rows.push(line(`${term("sharpe", "Sharpe")} 2016-now`, fullS(t) == null ? `<span class="muted">not in data</span>` : `<b>${num(fullS(t), 2)}</b>`));
  if (t.spread) rows.push(line("Sharpe with real spreads", `<b>${t.spread.recent == null ? "not in data" : num(t.spread.recent, 2)}</b> <span class="muted">2020-now · ${t.spread.full == null ? "not in data" : num(t.spread.full, 2)} 2016-now</span>`));
  if (t.requoted) rows.push(line("Regraded, real price filter", `Sharpe <b>${nd2(t.requoted.new.recent)}</b> <span class="muted">was ${nd2(t.requoted.old.recent)}</span> · <b>${esc(t.requoted.new.grade)}</b> <span class="muted">was ${esc(t.requoted.old.grade)}</span>`));
  if (t.cagr != null) rows.push(line("Return a year", `${pct(t.cagr, 1)}${spy(t.spy_cagr, (x) => pct(x, 1))}`));
  if ((t.pf_goal || {}).monthly != null) rows.push(line(`${term("pf", "Profit factor")} (by month)`, pfCell(t)));
  rows.push(line("Profit x", pxCell(t.profit_x)));
  if (t.max_dd != null) rows.push(line(term("dd", "Worst drop"), pct(t.max_dd, 1)));
  const v2 = t.rules_v2;
  if (v2) rows.push(line("Drop range and regimes", `${v2.dd_boot_median == null ? "" : `typical ${pct(v2.dd_boot_median, 1)}, worst 5% ${pct(v2.dd_boot_p95, 1)}: `}<b>${esc(v2.dd_tier || "not in data")}</b>${v2.dd_tier_old && v2.dd_tier_old !== v2.dd_tier ? ` <span class="muted">(was ${esc(v2.dd_tier_old)})</span>` : ""} · regimes <b>${v2.regime == null ? "not in data" : v2.regime ? "robust" : "not robust"}</b>${v2.regime_old != null && v2.regime_old !== v2.regime ? ` <span class="muted">(old check: ${v2.regime_old ? "robust" : "not robust"})</span>` : ""}`));
  if (t.t != null) rows.push(line(term("bar", "Evidence bar"), `${num(t.t, 2)}${t.t_bar != null ? ` <span class="muted">needs ${num(t.t_bar, 2)}</span>` : ""}`));
  return `<article class="card sm lab-card" style="border-left:3px solid ${b[1]}" data-card="${esc(t.id)}">
    <div class="card-top"><h3 style="margin:0">${open(t, c.plain_name)}</h3><span>${t.asset === "futures" ? futPill + holdPill(t) : ""}${pillFor(t)}</span></div>
    <p class="small muted" style="margin:0">${esc(t.name)} · ${esc(t.batch)}</p>
    <p style="margin:2px 0 0">${light(c)} ${paperBadge(c)}</p>
    <div class="small">${rows.join("")}</div>${fanMini(c.fan_1y)}
    <p class="small" style="margin:0">${esc(c.why_not)}</p>${futLines(t)}${paperLine(t, bare)}${explainedBox(t)}
    <p class="small" style="margin:0;display:flex;gap:10px;align-items:center;flex-wrap:wrap"><a class="link-caps" href="#/labtest/${encodeURIComponent(t.id)}">Open full page →</a>${bare ? "" : variantBtn(t)}</p>${bare ? "" : actions(t)}</article>`;
}
// search, sort and filter (kept while the page refreshes)
const saved = (k) => { try { return localStorage.getItem(k) || "default"; } catch (e) { return "default"; } };   // remembered sort per tab (a convenience only)
const F = { q: "", sort: saved("lab-sort"), show: "all" }, FF = { q: "", sort: saved("lab-sort-futures"), show: "all" };
// the Futures tab is the same page over the futures results, with its own search, sort and filter
const flt = () => (tab === "futures" ? FF : F);
const cur = (d) => (tab === "futures" ? { ...d, tests: d.fut || [], groups: { proven: [], hindsight: [], promising: [], failed: [], hidden: [], ...((d.futures || {}).groups || {}) } } : d);
const styleOf = (t) => (t.hold && t.hold.style) || "not labelled";
function holdChips(d) {
  const f = d.futures || {}, st = f.styles || {}, n = (d.fut || []).filter((t) => !t.card.hidden).length;
  return `<div class="lab-chips" role="group" aria-label="Show by holding style"><button type="button" class="lab-chip${FH.show === "all" ? " on" : ""}" data-fut-hold="all" aria-pressed="${FH.show === "all"}">Any hold <span class="lab-count">${n}</span></button>`
    + Object.keys(st).filter((k) => st[k] || k === "scalp").map((k) => `<button type="button" class="lab-chip${FH.show === k ? " on" : ""}" data-fut-hold="${esc(k)}" aria-pressed="${FH.show === k}">${esc(k[0].toUpperCase() + k.slice(1))} <span class="lab-count">${num(st[k], 0)}</span></button>`).join("")
    + `<span class="small muted" style="align-self:center">Scalp: an average hold of about ${num(f.scalp_minutes, 0)} minutes or less.</span></div>`;
}
const SORTS = { default: "Suggested order", tier: "Pass tier and rating", sharpe: "Sharpe 2020-now", full: "Sharpe 2016-now", ret: "Return a year", px: "Profit x a month", pf: "Profit factor", dd: "Smallest worst drop", recent: "Newest first" };
const SHOWS = { all: "All", paper: "On paper", proven: "Proven", hindsight: "Hindsight", promising: "Promising", failed: "Failed", hidden: "Hidden" };
const key = { tier: (t) => (t.rating ? (4 - "ABCDF".indexOf(t.rating.grade)) * 1000 + t.rating.score : null), px: (t) => (t.profit_x || {}).monthly, sharpe: (t) => t.headline, full: (t) => fullS(t), pf: (t) => (t.pf_goal || {}).monthly, ret: (t) => t.cagr, dd: (t) => t.max_dd, recent: (t) => Date.parse(t.ran || "") || null };
const onPaper = (ts) => { const xs = ts.filter((t) => t.card.paper_status !== "none" && !t.card.hidden), books = new Set(xs.map((t) => t.card.paper_id)).size;
  return `${xs.length} card${xs.length === 1 ? "" : "s"}, ${books} book${books === 1 ? "" : "s"}`; };   // one book can have a card in every batch that re-tested it
function toolbar(d) {
  const fut = tab === "futures", F = flt(), all = d; d = cur(d);
  const n = (k) => (k === "all" ? d.tests.length - d.groups.hidden.length : k === "paper" ? onPaper(d.tests) : (d.groups[k] || []).length);
  return `<div class="lab-tools"><input type="search" id="lab-q" placeholder="Search by name, batch or idea" value="${esc(F.q)}" aria-label="Search the strategies">
    <label class="lab-sort">Sort <select id="lab-sort">${Object.entries(SORTS).map(([k, v]) => `<option value="${k}"${F.sort === k ? " selected" : ""}>${v}</option>`).join("")}</select></label></div>
    <div class="lab-chips" role="group" aria-label="Show">${Object.entries(SHOWS).filter(([k]) => k !== "hidden" || n("hidden")).map(([k, v]) => `<button type="button" class="lab-chip${F.show === k ? " on" : ""}" data-show-only="${k}" aria-pressed="${F.show === k}">${v} <span class="lab-count">${n(k)}</span></button>`).join("")}</div>${fut && d.tests.length ? holdChips(all) : ""}`;
}
function labCards(d) {
  const fut = tab === "futures", F = flt(), hold = fut && FH.show !== "all"; d = cur(d);
  if (!d.tests.length) return empty(fut ? "No futures strategy has been tested yet. Results appear here, apart from the stock list, as soon as a futures batch runs." : "No test result file is on this server yet.");
  if (!d.groups) return "";
  const by = Object.fromEntries(d.tests.map((t) => [t.id, t]));
  const grp = (g) => (d.groups[g] || []).map((id) => by[id]).filter(Boolean);
  const words = (t) => `${t.name} ${t.batch} ${t.card.plain_name} ${t.card.why_not}`.toLowerCase();
  const plainView = !F.q && F.sort === "default" && F.show === "all" && !hold;
  if (!plainView) {
    let xs = F.show === "all" ? d.tests.filter((t) => !t.card.hidden) : F.show === "paper" ? d.tests.filter((t) => t.card.paper_status !== "none" && !t.card.hidden) : grp(F.show);
    if (hold) xs = xs.filter((t) => styleOf(t) === FH.show);
    if (F.q) { const w = F.q.toLowerCase().split(/\s+/).filter(Boolean); xs = xs.filter((t) => w.every((x) => words(t).includes(x))); }
    if (F.sort !== "default") { const k = key[F.sort], s = -1;   // high first: the smallest fall for worst drop, the newest for dates
      xs = [...xs].sort((a, b) => { const x = k(a), y = k(b); return x == null ? 1 : y == null ? -1 : s * (x - y); }); }
    else { const order = ["proven", "hindsight", "promising", "failed", "hidden"].flatMap((g) => d.groups[g] || []); xs = [...xs].sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id)); }
    return `<p class="small muted" aria-live="polite">${xs.length} strateg${xs.length === 1 ? "y" : "ies"} shown${F.q ? ` for "${esc(F.q)}"` : ""}.${F.sort !== "default" ? ` Sorted by ${esc(SORTS[F.sort].toLowerCase())}; ones without that number go last.` : ""}</p>`
      + (xs.length ? `<div class="cards">${xs.map(card).join("")}</div>` : `<p class="muted">Nothing matches. Clear the search or pick All${fut ? " and Any hold" : ""}.</p>`);
  }
  const block = (g, note) => { const xs = grp(g); return `<section class="lab-group lab-group-${g}"><header class="lab-group-head"><h3>${esc(d.group_words[g])} <span class="lab-count">${xs.length}</span></h3><p class="muted small">${note}</p></header>${xs.length ? `<div class="cards">${xs.map(card).join("")}</div>` : `<p class="muted">None.</p>`}</section>`; };
  const shut = grp("failed"), M = d.group_meaning || {};
  return block("proven", M.proven || "") + block("hindsight", M.hindsight || "") + block("promising", M.promising || "")
    + `<details class="lab-group lab-group-failed"><summary class="lab-group-head"><h3>${esc(d.group_words.failed)} <span class="lab-count">${shut.length}</span></h3><p class="muted small">${esc(M.failed || "")} Open to see them.</p></summary><div class="cards">${shut.map(card).join("")}</div></details>`
    + (d.groups.hidden.length ? `<details class="lab-group lab-group-hidden"><summary class="lab-group-head"><h3>${esc(d.group_words.hidden)} <span class="lab-count">${d.groups.hidden.length}</span></h3><p class="muted small">${esc(M.hidden || "")}</p></summary><div class="cards">${grp("hidden").map(card).join("")}</div></details>` : "")
    + `<p class="muted small">Click a name to open its full page. Move over an underlined word for what it means.${d.paper_log && !d.paper_log.chain_ok ? ` <span class="warn">The under-test paper log failed its integrity check.</span>` : ""}</p>`;
}
function results(d) {
  if (!d.tests.length) return empty("No test result file is on this server yet.");
  const rows = d.tests.map((t) => [String(t.rank), grade(t.rating), `${open(t, t.name)}<br><span class="small muted">${esc(t.batch)} · ran ${esc(t.ran)}</span>`,
    recentCell(t.recent), nd(fullS(t), (x) => num(x, 2)), nd(t.sharpe, (x) => num(x, 2)), nd(t.spy_sharpe, (x) => num(x, 2)), nd(t.cagr, (x) => pct(x, 1)), nd(t.max_dd, (x) => pct(x, 1)),
    t.odds ? pct(t.odds.p_goal, 0) : "not in data", esc(t.verdict || "not in data"), t.rating.meets_all ? `<span class="pill desk-ok">meets your goals</span>` : `<span class="pill">short</span>`,
    t.holdout === "spent" ? pill("final exam spent") : t.holdout === "parts spent" ? pill(t.rating.weak_parts.length ? "parts failed the final exam" : "parts in the final exam") : t.twin_caveat ? `<span class="small" title="${esc(t.twin_caveat)}">sealed, kin failed</span>` : `<span class="muted small">sealed</span>`]);
  return table("Every stored test, best rating first", ["#", "Rating", "Test", "Sharpe 2020-now (walk-forward)", "Sharpe 2016-now", "Full-history Sharpe (as scored)", "SPY, same years", "Return a year", "Worst drop", "Odds of the goal", "Registered verdict", "Your goals", "Final exam"], rows, { numeric: [0, 3, 4, 5, 6, 7, 8, 9] })
    + `<p class="muted small">Click a test's name to open its page. The rating (A to F) is a reading aid, untested as a predictor.</p>`;
}
function explainBlock(d, t) {
  const o = d.detail, r = t.rating, od = t.odds;
  const bars = r.parts.map((p) => `<li><span>${esc(p.what)}</span><span class="lab-meter"><i style="width:${Math.round((p.points / p.of) * 100)}%"></i></span><span class="num">${num(p.points, 0)} of ${p.of}</span></li>`).join("");
  return `<div class="present-grid"><div><h3>Why it worked, or did not</h3><ul class="feed">${o.why.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
      <div><h3>Rating ${grade(r)} ${num(r.score, 0)} of 100</h3><p class="small muted">Rated on its Sharpe ${esc(r.basis || "full history")}${t.tier ? `. Tier from its own test: <b>${esc(t.tier)}</b>` : ""}. A reading aid, untested as a predictor.</p><ul class="lab-parts">${bars}</ul>
        ${r.missing.length ? `<p class="muted small">Not in data, so scored 0: ${esc(r.missing.join(", "))}.</p>` : ""}${r.capped_by_holdout ? `<p class="warn small">Capped at D: ${r.weak_parts.length ? `its part${r.weak_parts.length > 1 ? "s" : ""} ${esc(r.weak_parts.join(", "))} did badly in the final exam on unseen data` : "its final exam on unseen data failed"}.</p>` : ""}${r.capped_by_goals ? `<p class="muted small">Held at B: an A is only for a test that meets every goal you set.</p>` : ""}
        <p class="small">Against your goals: Sharpe ${yes(r.meets.sharpe)}, worst drop ${yes(r.meets.max_dd)}, beats SPY ${yes(r.meets.beat_spy)}.</p></div></div>
    <h3>Projection</h3>${od ? `<p>Measured Sharpe ${num(t.sharpe, 2)}, give or take ${num(od.std_error, 2)}: the true figure is probably between ${num(od.range_95[0], 2)} and ${num(od.range_95[1], 2)}. Rough odds that it is really at least ${num(d.goals.sharpe, 2)}: <b>${pct(od.p_goal, 0)}</b>. Odds that it is above zero: ${pct(od.p_positive, 0)}. <span class="muted small">These use this one back-test and ignore how many ideas were tried, so they read too high for the best ones.</span></p>` : `<p class="muted">Odds: not in data (the test stores no length of history).</p>`}
    ${projection(t, o)}
    ${o.curve ? histChart(t, o) : ""}`;
}
// futures compare with NQ buy and hold first (his ask, Dec 8 2026); SPY stays as a faint line because the pass rules use it
function histChart(t, o) {
  const fut = t.asset === "futures", bench = fut ? "NQ buy and hold" : "SPY";
  const s = [{ name: t.name.replace(/_/g, " "), color: "#4e9af1", pts: o.curve }];
  if (fut && o.nq_curve) s.push({ name: "NQ buy and hold", color: "var(--ema50)", pts: o.nq_curve });
  if (o.spy_curve) s.push(fut ? { name: "SPY (faint)", color: "var(--muted)", dash: true, width: 1, pts: o.spy_curve } : { name: "SPY", color: "var(--muted)", dash: true, pts: o.spy_curve });
  return `<h3>Back-test history</h3><p class="small muted">Growth of $1 by month after costs, with ${fut ? "NQ buy and hold (and SPY faint)" : "SPY"} over the same months. Zoom with the buttons; a zoomed stretch restarts at $1.</p>`
    + ichart(`hist-${t.id}`, s, { unit: "x", base: 1, rebase: true, label: `${t.name} back-test growth with ${bench}`, ranges: [{ label: "Since 2020", from: "2020-01" }, { label: "Since 2023", from: "2023-01" }] })
    + (fut && !o.nq_curve ? `<p class="muted small">NQ buy and hold over the same months: not in data on this server yet.</p>` : "")
    + (o.spy_curve ? "" : `<p class="muted small">SPY over the same months: not in data on this server.</p>`);
}
function projection(t, o) {
  const f = o.fan;
  if (!f) return `<p class="muted small">Projection chart: not in data (this test stored no daily series on the server).</p>`;
  const M = (i) => `Month ${String(i).padStart(2, "0")}`, usd = (a) => a.map((v, i) => [M(i), Math.round(v * 100000)]);
  const band = (lo, hi) => lo.map((v, i) => [M(i), Math.round(v * 100000), Math.round(hi[i] * 100000)]);
  const s = [{ name: "9 in 10 back-test paths", color: "#4e9af1", band: band(f.p5, f.p95), opacity: 0.12 },
    { name: "Half of back-test paths", color: "#4e9af1", band: band(f.p25, f.p75), opacity: 0.22 },
    { name: "Back-test middle path", color: "#4e9af1", pts: usd(f.p50) }];
  if (f.realistic_p50) s.push({ name: `Realistic middle path (${Math.round(f.realistic_keep * 100)}% of the edge kept)`, color: "#e8a33d", width: 2.5, pts: usd(f.realistic_p50) });
  if (f.spy_p50) s.push({ name: "SPY middle path", color: "var(--muted)", dash: true, pts: usd(f.spy_p50) }, { name: "SPY, 9 in 10 paths", color: "var(--muted)", band: band(f.spy_p5, f.spy_p95), opacity: 0.08 });
  const end = (a) => (a ? `$${Math.round(a[a.length - 1] * 100000).toLocaleString("en-US")}` : "not in data");
  return `<p class="small">$100,000 over the next 12 months, from ${f.paths.toLocaleString("en-US")} paths drawn from its own back-test days. The middle path ends near <b>${end(f.p50)}</b>. The realistic line keeps ${Math.round((f.realistic_keep || 0) * 100)}% of the edge, as our own past tests did out of sample, and ends near <b>${end(f.realistic_p50)}</b>. SPY's middle path ends near <b>${end(f.spy_p50)}</b>.</p>`
    + ichart(`proj-${t.id}`, s, { unit: "$", base: 100000, label: `${t.name} projection with a realistic line and SPY` })
    + `<p class="muted small">Estimates from the past, not forecasts. ${f.spy_p50 ? "" : "SPY's paths are not in data on this server. "}A losing year shows up in ${Math.round((f.losing_year || 0) * 100)}% of back-test paths.</p>`;
}
const ASK = { parent: null, parentName: "", text: "" };
function draftBox(x) {
  if (!x) return "";
  return `<div class="lab-draft"><p><b>Looks like:</b> ${esc(x.family_words)}</p><p class="small"><b>Data:</b> ${esc(x.data)}${x.not_in_data.length ? `. <span class="down">Not in data: ${x.not_in_data.map(esc).join(", ")}</span>` : ""}</p>
    <p class="small"><b>Ledger:</b> ${x.trials} trial${x.trials === 1 ? "" : "s"}, ${nd(x.ledger_before, String)} to ${nd(x.ledger_after, String)}. Evidence bar ${nd(x.bar_now, (v) => num(v, 3))} now, ${nd(x.bar_after, (v) => num(v, 3))} after.</p><p class="small muted">${esc(x.note)}</p></div>`;
}
// Build from a summary, a document or a trade log: read into an editable card, compare for free, queue one build
const BLD = { out: null, busy: false };
const sh = (v) => nd(v, (x) => num(x, 2));
function cmpRows(rows) {
  return rows.map((r) => [esc(r.name), sh(r.sharpe), nd(r.cagr, (x) => pct(x, 1)), nd(r.spy_cagr, (x) => pct(x, 1)), nd(r.pf_monthly, (x) => num(x, 2)), nd(r.max_dd, (x) => pct(x, 0)), esc(r.verdict || "")]);
}
function paramInput(k, v, rg) {
  const id = `lbp-${k}`;
  const field = rg.choices
    ? `<select id="${id}" data-param="${esc(k)}">${rg.choices.map((c) => `<option value="${esc(String(c))}"${String(c) === String(v) ? " selected" : ""}>${esc(String(c))}</option>`).join("")}</select>`
    : `<input id="${id}" data-param="${esc(k)}" type="number" min="${rg.min}" max="${rg.max}" step="1" value="${esc(String(v))}" style="width:7em">`;
  return `<div><label for="${id}">${esc(k.replace(/_/g, " "))}${rg.choices ? "" : ` <span class="muted small">${rg.min} to ${rg.max}</span>`}</label>${field}</div>`;
}
function loggedBox(c) {
  const ex = (a) => a.map((r) => `<li>line ${r.line}: ${esc(r.ticker)} ${esc(r.date || "no date")}: ${esc(r.why)}</li>`).join("");
  const usd = /dollars/.test(c.unit), u = (v) => nd(v, (x) => usd ? `${x < 0 ? "-" : ""}$${Math.abs(Math.round(x)).toLocaleString("en-US")}` : /points/.test(c.unit) ? num(x, 1) : pct(x, 2));
  const o = c.overall || {}, g = c.gross || {};
  const row = (b, money) => [esc(b.name), String(b.trades ?? ""), nd(b.hit_rate, (x) => pct(x, 0)), nd(b.profit_factor, (x) => num(x, 2)), money(b.avg_win), money(b.avg_loss), money(b.net), money(b.worst_drop), nd(b.top10_share, (x) => x > 1 ? "more than all" : pct(x, 0))];
  const heads = ["", "Trades", "Hit rate", "PF", "Avg win", "Avg loss", "Net", "Worst drop", "Top 10 share"];
  const costs = Object.entries(c.costs || {}).filter(([k]) => k !== "bps_a_side").map(([k, v]) => `${esc(k)} ${num(v.points_round_trip, 2)} points ($${num(v.usd_round_trip, 2)})`).join(", ");
  const rc = c.rough_check || {};
  return `<div class="lab-draft"><p><b>Track record check, scored as logged.</b> <span class="down">${esc(c.label)}</span></p>
    <p class="small">${c.trades} trades read, ${c.used} scored on the log's own prices${c.skipped ? `, ${c.skipped} skipped (no exit and no points)` : ""}${c.undated ? `, ${c.undated} without a date (in the totals only)` : ""}. Unit: <b>${esc(c.unit)}</b>${c.futures && c.futures.length ? `, futures ${c.futures.map(esc).join(", ")}` : ""}.</p>
    <div class="nw-chips">
      <span class="nw-chip"><b>${nd(o.profit_factor, (x) => num(x, 2))}</b> profit factor after costs</span>
      <span class="nw-chip"><b>${nd(g.profit_factor, (x) => num(x, 2))}</b> before costs</span>
      <span class="nw-chip"><b>${u(o.net)}</b> net after costs</span>
      <span class="nw-chip"><b>${nd(o.hit_rate, (x) => pct(x, 0))}</b> winners (${nd(g.hit_rate, (x) => pct(x, 0))} before costs)</span>
      <span class="nw-chip"><b>${u(o.worst_drop)}</b> worst drop</span>
      <span class="nw-chip"><b>${o.green_days ?? "?"} of ${o.days ?? "?"}</b> days green</span>
      ${c.benchmark_same_span ? `<span class="nw-chip"><b>${pct(c.benchmark_same_span.ret, 1)}</b> ${esc(c.benchmark_same_span.symbol)}, same dates</span>` : ""}</div>
    ${(c.by_instrument || []).length > 1 ? table("By instrument (points after costs)", heads, c.by_instrument.map((b) => row(b, (v) => nd(v, (x) => num(x, 1)))), { numeric: [1, 2, 3, 4, 5, 6, 7, 8] }) : ""}
    ${(c.by_caller || []).length ? table(`By caller (${c.unit})`, heads, c.by_caller.map((b) => row(b, u)), { numeric: [1, 2, 3, 4, 5, 6, 7, 8] }) : ""}
    <p class="small muted">PF is profit factor after costs. Top 10 share is how much of the net came from the ten best trades.</p>
    <p class="small"><b>Costs assumed:</b> ${costs || "10 bp a side"} a round trip (one tick of slippage each side plus commission).${c.points_differ ? ` ${c.points_differ} trades list points that differ from exit minus entry (partial exits or adds): the points column is used as written.` : ""}</p>
    <p class="small"><b>Rough check:</b> ${rc.checked ? `${rc.checked} prices checked against the matching ETF, ${rc.n_flagged} far off.` : "not run (no ETF prices for these days)."} <span class="muted">${esc(rc.note || "")}</span></p>
    ${(rc.flagged || []).length ? `<details><summary class="small">Far-off prices (${rc.n_flagged})</summary><ul class="small">${ex(rc.flagged)}</ul></details>` : ""}
    ${(c.examples_skipped || []).length ? `<details><summary class="small">Skipped (${c.skipped})</summary><ul class="small">${ex(c.examples_skipped)}</ul></details>` : ""}
    ${(c.warnings || []).length ? `<details><summary class="small">Reader notes (${c.warnings.length})</summary><p class="small muted">${c.warnings.slice(0, 20).map(esc).join("; ")}</p></details>` : ""}
    <p class="small muted">${esc(c.note)}</p>
    ${c.daily_part ? `<h4>Stock trades in the same log, replayed on daily prices</h4>${logBox(c.daily_part, true)}` : ""}
    <p><button class="btn small" type="button" id="lb-rule">Turn it into a rule to test</button> <span class="small muted">Write the rule the trades follow; the Lab reads it into a card, and it is tested like any other idea, before its result is known.</span></p></div>`;
}
function logBox(c, inner) {
  if (c.mode === "as_logged") return loggedBox(c);
  const ex = (a) => a.map((r) => `<li>line ${r.line}: ${esc(r.ticker)} ${esc(r.date || "no date")}: ${esc(r.why)}</li>`).join("");
  return `<div class="lab-draft"><p><b>Track record check.</b> <span class="down">${esc(c.label)}</span></p>
    <p class="small">${c.trades} trades read, ${c.used} replayed on our prices with ${num(c.cost_bps_a_side, 0)} bp a side of costs. ${c.unmatched} not matched to our data, ${c.impossible_fills} with an impossible fill (a price outside that day's range).</p>
    ${c.used ? table("Track record check", ["Hit rate", "Profit factor", "Average trade", "Compounded", "SPY, same dates", "Worst drop", "Dates"],
      [[nd(c.hit_rate, (x) => pct(x, 0)), nd(c.profit_factor, (x) => num(x, 2)), nd(c.avg_trade, (x) => pct(x, 2)), nd(c.compounded, (x) => pct(x, 1)), nd(c.spy_same_span, (x) => pct(x, 1)), nd(c.worst_drop, (x) => pct(x, 1)), c.span ? `${esc(c.span[0])} to ${esc(c.span[1])}` : "not in data"]]) : ""}
    ${c.examples_unmatched.length ? `<details><summary class="small">Not matched (${c.unmatched})</summary><ul class="small">${ex(c.examples_unmatched)}</ul></details>` : ""}
    ${c.examples_impossible.length ? `<details><summary class="small">Impossible fills (${c.impossible_fills})</summary><ul class="small">${ex(c.examples_impossible)}</ul></details>` : ""}
    ${(c.warnings || []).length ? `<p class="small muted">${c.warnings.slice(0, 5).map(esc).join("; ")}</p>` : ""}
    <p class="small muted">${esc(c.note)}</p>
    ${inner ? "" : `<p><button class="btn small" type="button" id="lb-rule">Turn it into a rule to test</button> <span class="small muted">Write the rule the trades follow; the Lab reads it into a card, and it is tested like any other idea, before its result is known.</span></p>`}</div>`;
}
const fileList = (fs) => fs.length ? `<ul class="small">${fs.map((f) => `<li><b>${esc(f.file)}</b>: ${esc(f.kind)}${f.summary ? `, ${esc(f.summary)}` : ""}${f.could_not_read ? ` <span class="down">${esc(f.could_not_read)}</span>` : ""}${f.truncated ? " (first part only)" : ""}</li>`).join("")}</ul>` : "";
function buildOut(o) {
  if (o && o.skipped && o.skipped.length && !o._sk) return `<details class="small"><summary class="warn">${o.skipped.length} file${o.skipped.length === 1 ? "" : "s"} in the upload ${o.skipped.length === 1 ? "was" : "were"} not read: open for why</summary><ul>${o.skipped.slice(0, 60).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>` + buildOut({ ...o, _sk: true });
  if (!o) return "";
  if (o.mode === "unread") return `<p class="down small">${esc(o.upload.could_not_read)}</p>`;
  if (o.mode === "tradelog") return logBox(o.check);
  if (o.mode === "many") {
    return `${o.files.length ? `<p class="small"><b>Files for this strategy:</b></p>${fileList(o.files)}` : ""}${o.notes ? `<p class="small"><b>Notes:</b> ${esc(o.notes)}</p>` : ""}
      ${o.checks.map((x) => `<h4>${esc(x.file)}</h4>${logBox(x.check)}`).join("")}
      ${o.card ? cardOut(o) : `<p class="small muted">No summary, document or notes to read into a strategy card. Add a few lines on the rule, or use "Turn it into a rule to test".</p>`}`;
  }
  return cardOut(o);
}
function cardOut(o) {
  const c = o.card, cm = o.compare;
  const up = o.upload ? `<p class="small muted">Read from ${esc(o.upload.file)} (${num(o.upload.bytes / 1000, 0)} kB)${o.upload.truncated ? ", first part only" : ""}.</p>` : "";
  const heads = ["Strategy", "Sharpe", "A year", "SPY a year", "Monthly PF", "Worst drop", "Verdict"];
  return `${up}<div class="lab-draft"><p><b>The Lab read:</b> ${esc(c.kind_words)}${c.reader ? ` <span class="muted small">(${esc(c.reader)})</span>` : ""}</p>
    <p>${esc(c.words)}</p>
    <p class="small"><b>Data:</b> ${esc(c.data)}${(c.not_in_data || []).length ? `. <span class="down">Not in data: ${c.not_in_data.map(esc).join(", ")}</span>` : ""}</p>
    ${c.why ? `<p class="small muted">${esc(c.why)}</p>` : ""}
    ${(c.notes || []).length ? `<p class="small muted">${c.notes.map(esc).join("; ")}</p>` : ""}
    ${c.buildable ? `<p class="small"><b>Check and change the numbers</b> (each value stays inside the engine's range):</p><div class="lab-build-params" style="display:flex;gap:12px;flex-wrap:wrap">${Object.entries(c.param_ranges).map(([k, rg]) => paramInput(k, c.params[k], rg)).join("")}</div>
      <p><button class="btn small quiet" type="button" id="lb-recheck">Re-check and compare</button></p>
      <p class="small"><b>Cost:</b> one trial when it runs. Fingerprint ${esc(c.fingerprint)}. Untested engine: a research thread checks the first results by hand.</p>`
      : `<p class="small down">The Lab cannot build this kind by itself yet. Queued, it waits for a new test script written by hand.</p>`}</div>
    <h4>Closest stored results (free: no trial)</h4>${cm.family.length ? table("Closest stored results", heads, cmpRows(cm.family), { numeric: [1, 2, 3, 4, 5] }) : empty("No stored result in this family yet.")}
    <h4>Current leaders</h4>${cm.leaders.length ? table("Current leaders", heads, cmpRows(cm.leaders), { numeric: [1, 2, 3, 4, 5] }) : empty("No leader in data.")}
    <p class="small muted">${esc(cm.note)} SPY's numbers are on each row.</p>
    <p><button class="btn" type="button" id="lb-queue">${c.buildable ? "Queue this build" : "Queue it for a hand-written test"}</button> <span class="small muted">${c.buildable ? "It waits for an admin's yes, then the batch runner builds and runs it on the test site." : "It waits for an admin's yes, then for a test script written and registered by hand. The files and notes stay with it."}</span></p>`;
}
// files picked for "Read it": kept here, so several picks and drops add up and a page refresh does not lose them
const PICK = { files: [], note: "" };
const MAX_FILES = 50, MAX_BYTES = 1024 * 1024 * 1024, OK_EXT = /\.(pdf|docx|txt|md|csv|tsv|zip)$/i;
function addFiles(list) {
  const skipped = [];
  for (const f of Array.from(list || [])) {
    if (!OK_EXT.test(f.name)) { skipped.push(`${f.name} (not a PDF, Word .docx, .txt, .md, .csv, .tsv or .zip)`); continue; }
    if (f.size > MAX_BYTES) { skipped.push(`${f.name} (over 1 GB)`); continue; }
    if (PICK.files.some((x) => x.name === f.name && x.size === f.size)) continue;
    if (PICK.files.length >= MAX_FILES) { skipped.push(`${f.name} (${MAX_FILES} files at most; put more in a zip)`); continue; }
    PICK.files.push(f);
  }
  PICK.note = skipped.length ? `Not added: ${skipped.join("; ")}.` : "";
}
const kb = (n) => (n >= 1024 * 1024 ? `${num(n / 1024 / 1024, 1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
function pickList() {
  return (PICK.files.length ? `<ul class="lb-picked">${PICK.files.map((f, i) => `<li><span>${esc(f.name)} <span class="muted small">${kb(f.size)}</span></span><button type="button" class="btn small quiet" data-lb-drop="${i}" aria-label="Remove ${esc(f.name)}">Remove</button></li>`).join("")}</ul>
    <p class="small muted">${PICK.files.length} file${PICK.files.length === 1 ? "" : "s"} chosen (${kb(PICK.files.reduce((a, f) => a + f.size, 0))}). They are read together for one strategy; a zip is unpacked on the server.</p>` : `<p class="small muted">No file chosen yet.</p>`)
    + (PICK.note ? `<p class="small warn">${esc(PICK.note)}</p>` : "");
}
function buildBox() {
  const admin = isAdmin();
  return `<div class="lab-ask"><h3 style="margin-top:0">Build from a summary, a document or a trade log</h3>
    <p class="small">Paste a strategy write-up (from an article, a paper, a friend), upload one (PDF, Word .docx, .txt, .md), or give a trade log or signal list (CSV: a date and a ticker column, with side and prices if you have them). The Lab reads it into a strategy card you can edit, shows how close results already did, and queues one build after a yes. A trade log gets a track record check: stock trades are replayed on our daily prices; futures and intraday calls (with times of day) are scored on the log's own prices and points, after costs. Several files and notes can go with one strategy, and more can be added to a queued one.</p>
    ${admin ? "" : `<p class="small down">Reading and uploading need the admin key on this browser.</p>`}
    <div class="stack" style="max-width:720px">
      <div><label for="lb-text">Summary, or a pasted trade log</label><textarea id="lb-text" maxlength="20000" rows="6" placeholder="Example: Buy TLT for the last four trading days of every month and sit in cash otherwise."></textarea></div>
      <div style="display:flex;gap:16px;flex-wrap:wrap"><div style="flex:2;min-width:220px"><label for="lb-title">Name this strategy</label><input id="lb-title" type="text" maxlength="80" placeholder="Example: NQ calls from a signal group"></div>
        <div style="flex:1;min-width:160px"><label for="lb-by">Your name</label><input id="lb-by" type="text" maxlength="40" value="${esc(myName())}"></div></div>
      <div><label for="lb-notes">Notes (optional): where it came from, what you know about it</label><textarea id="lb-notes" maxlength="4000" rows="3" placeholder="Example: NQ futures calls from a signal group; the bot's record says profit factor 3.5; trades last about 30 minutes."></textarea></div>
      <div class="lb-drop" id="lb-dropzone"><label for="lb-file"><b>Files:</b> drop several here, or choose them (hold Ctrl or Shift, or Cmd on a Mac, to pick more than one). Documents, trade logs and zip files of them: up to 1 GB a file and ${MAX_FILES} files (a zip can hold up to 500). Picking again adds to the list.</label>
        <input id="lb-file" type="file" multiple accept=".pdf,.docx,.txt,.md,.csv,.tsv,.zip"><div id="lb-picked">${pickList()}</div></div>
      <div style="display:flex;gap:16px;flex-wrap:wrap;align-items:end">
        <div><label for="lb-mode">The pasted text or files are</label><select id="lb-mode"><option value="summary">a strategy summary</option><option value="tradelog">a trade log or signal list</option><option value="both">both: a summary with a trade log</option></select></div>
        <div><button class="btn" type="button" id="lb-read"${admin ? "" : " disabled"}>Read it</button></div></div>
      <div id="lb-out">${buildOut(BLD.out)}</div></div>
    <p class="muted small">Untested: the reader and the general test engine are new. Excel files are not read yet: save as CSV. Files stay on the server's data folder, never in the code.</p></div>`;
}
const b64 = (file) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",").pop()); r.onerror = () => no(new Error("could not read the file")); r.readAsDataURL(file); });
function editedCard(box) {
  const c = BLD.out.card, params = { ...c.params };
  box.querySelectorAll("[data-param]").forEach((el) => { const rg = c.param_ranges[el.dataset.param]; params[el.dataset.param] = rg.choices ? (rg.choices.find((x) => String(x) === el.value) ?? el.value) : Number(el.value); });
  return { kind: c.kind, params, intraday: !!c.intraday, why: c.why || "" };
}
async function buildClick(e, box) {
  const id = e.target.id, out = $("#lb-out", box);
  if (!["lb-read", "lb-recheck", "lb-queue", "lb-rule"].includes(id) || BLD.busy) return false;
  BLD.busy = true; e.target.disabled = true;
  try {
    if (id === "lb-read") {
      const fs = PICK.files.slice(0, MAX_FILES), mode = $("#lb-mode", box).value, files = [], skipped = [];
      for (const [i, f] of fs.entries()) {                    // each file goes up on its own, streamed to disk on the server
        out.innerHTML = `<p class="small muted">Sending file ${i + 1} of ${fs.length}: ${esc(f.name)} (${kb(f.size)}).</p>`;
        const r = await api(`/api/research-bot/lab/file?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
        files.push(...r.files); skipped.push(...(r.skipped || []));
      }
      out.innerHTML = `<p class="small muted">Reading${files.length ? ` ${files.length} file${files.length === 1 ? "" : "s"}` : ""}.</p>`;
      BLD.out = await post("/api/research-bot/lab/read-many", { files, text: $("#lb-text", box).value, notes: $("#lb-notes", box).value, mode });
      BLD.out.skipped = skipped;
      PICK.files = []; PICK.note = "";
      const pk = $("#lb-picked", box); if (pk) pk.innerHTML = pickList();
    } else if (id === "lb-recheck") {
      BLD.out = { ...BLD.out, ...(await post("/api/research-bot/lab/compare", { card: editedCard(box) })) };
    } else if (id === "lb-queue") {
      const card = editedCard(box), up = BLD.out.upload, o = BLD.out;
      const source = o.mode === "many" ? { kind: o.files.length ? "files and notes" : "pasted summary", files: o.files, notes: o.notes }
        : up ? { file: up.file, sha: up.sha, kind: "upload" } : { kind: "pasted summary" };
      const idea = card.kind === "none" ? (o.notes || $("#lb-text", box).value || "").trim().slice(0, 600) : "";
      const by = keepName(($("#lb-by", box) || {}).value || ($("#li-n", box) || {}).value || "");
      await post("/api/research-bot/lab/request", { idea, by, title: ($("#lb-title", box) || {}).value || "", goals: { ...G }, variants: 1, card, source });
      toast("Queued. It waits for an admin's yes."); BLD.out = null; seen = ""; load(box); return true;
    } else if (id === "lb-rule") {
      $("#lb-mode", box).value = "summary"; $("#lb-file", box).value = "";
      $("#lb-text", box).value = "Rule from my trade log: buy (or short) ... when ..., and sell after ... sessions.";
      BLD.out = null; $("#lb-text", box).focus();
    }
    out.innerHTML = buildOut(BLD.out);
  } catch (x) { out.innerHTML = `<p class="down small">${esc(x.message)}</p>`; }
  finally { BLD.busy = false; e.target.disabled = false; }
  return true;
}
// several files and notes per strategy: what came with it, what was added later, and a form to add more
const WHO_KEY = "lab-my-name";
const myName = () => { try { return localStorage.getItem(WHO_KEY) || ""; } catch (e) { return ""; } };
const keepName = (v) => { try { if (v) localStorage.setItem(WHO_KEY, v); } catch (e) { /* private window */ } return v; };
const WHO_DOT = { you: "var(--warn)", "the Lab": "#4e9af1", "a person": "var(--warn)", nobody: "var(--muted)" };
const WHO_WORDS = { you: "Needs you", "the Lab": "Runs by itself", "a person": "Needs a person", nobody: "Nothing more to do" };
function nextLine(r) {
  const n = r.next;
  if (!n) return "";
  return `<br><span class="small"><i class="nw-sw" style="background:${WHO_DOT[n.who] || "var(--muted)"}"></i> <b>${esc(WHO_WORDS[n.who] || "")}.</b> ${esc(n.words)}</span>`;
}
function attachBox(r) {
  const src = r.source || {}, att = r.attachments || [];
  const files = (src.files || []).concat(...att.map((a) => a.files || []));
  const notes = [src.notes, ...att.map((a) => a.notes)].filter(Boolean);
  const n = files.length + notes.length;
  const form = isAdmin() ? `<div class="stack" style="margin-top:6px"><input type="file" multiple accept=".pdf,.docx,.txt,.md,.csv,.tsv,.zip" data-att-files="${esc(r.id)}">
      <textarea rows="2" maxlength="4000" data-att-notes="${esc(r.id)}" placeholder="Notes"></textarea>
      <button class="btn small" type="button" data-attach="${esc(r.id)}">Add to this strategy</button></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-top:8px"><div><label>Title</label><input type="text" maxlength="80" data-ren-title="${esc(r.id)}" value="${esc(r.title || "")}"></div>
      <div><label>Asked by</label><input type="text" maxlength="40" data-ren-by="${esc(r.id)}" value="${esc(r.by && r.by !== "not given" ? r.by : myName())}"></div>
      <button class="btn small quiet" type="button" data-rename="${esc(r.id)}">Save title and name</button></div>` : "";
  return `<details class="small"><summary>Files, notes and title (${n})</summary>${src.file ? `<p>From ${esc(src.file)}.</p>` : ""}${fileList(files)}${notes.map((x) => `<p>${esc(x)}</p>`).join("")}${form}</details>`;
}
async function attachClick(e, box) {
  const rn = e.target.closest("[data-rename]");
  if (rn) {
    const id = rn.dataset.rename, q = (a) => box.querySelector(`[${a}="${CSS.escape(id)}"]`).value.trim();
    rn.disabled = true;
    try { await post("/api/research-bot/lab/rename", { id, title: q("data-ren-title"), by: keepName(q("data-ren-by")) }); toast("Saved."); seen = ""; load(box); }
    catch (x) { toast(x.message); rn.disabled = false; }
    return true;
  }
  const el = e.target.closest("[data-attach]");
  if (!el) return false;
  const id = el.dataset.attach, inp = box.querySelector(`[data-att-files="${CSS.escape(id)}"]`), nt = box.querySelector(`[data-att-notes="${CSS.escape(id)}"]`), label = el.textContent;
  el.disabled = true;
  try {
    const files = [];
    for (const f of Array.from(inp.files).slice(0, MAX_FILES)) {          // streamed one by one, as "Read it" does; a zip is unpacked on the server
      el.textContent = `Sending ${f.name}`;
      files.push(...(await api(`/api/research-bot/lab/file?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f })).files);
    }
    await post("/api/research-bot/lab/attach", { id, files, notes: nt.value, by: ($("#li-n", box) || {}).value || myName() });
    toast("Added to the strategy. Trade logs were checked; nothing runs."); seen = ""; load(box);
  } catch (x) { toast(x.message); el.disabled = false; el.textContent = label; }
  return true;
}
function queueBox(d) {
  const qs = d.queue || [];
  const rows = qs.map((r) => [esc(String(r.at || "").slice(0, 10)), r.by && r.by !== "not given" ? esc(r.by) : `<span class="muted">no name</span>`, `<b>${esc(r.title || "Untitled idea")}</b><br>${esc(r.idea)}${r.draft ? `<br><span class="small muted">${esc(r.draft.family_words)} · ${r.draft.trials} trial${r.draft.trials === 1 ? "" : "s"} · bar after ${nd(r.draft.bar_after, (v) => num(v, 2))}</span>` : ""}`, `<b>${esc(r.status)}</b>${nextLine(r)}${r.next ? "" : `<br><span class="small muted">${esc(r.note || "")}</span>`}${r.build && r.build.summary ? `<br><span class="small">Since 2020 Sharpe ${sh(r.build.summary.recent_wf_sharpe)}, full ${sh(r.build.summary.full_wf_sharpe)}, ${nd(r.build.summary.cagr, (x) => pct(x, 1))} a year, worst drop ${nd(r.build.summary.max_dd, (x) => pct(x, 0))}</span>` : ""}`,
    (r.status === "waiting for approval" && isAdmin() ? `<button class="btn small" type="button" data-decide="approved" data-id="${esc(r.id)}">Approve</button> <button class="btn small" type="button" data-decide="denied" data-id="${esc(r.id)}">Deny</button>` : "") + attachBox(r)]);
  return `<div class="lab-ask"><h3 style="margin-top:0">Ask the Lab</h3>
    ${ASK.parent ? `<p class="small">Variant of <b>${esc(ASK.parentName)}</b> <button class="btn small quiet" type="button" id="li-unparent">not a variant</button></p>` : ""}
    <form id="lab-idea" class="stack" style="max-width:720px">
      <div><label for="li-t">Describe a strategy to test, in plain words</label><textarea id="li-t" name="idea" maxlength="600" required placeholder="Example: each month hold the three sectors with the best six-month return, and move to Treasuries when SPY is under its 200-day average.">${esc(ASK.text)}</textarea></div>
      <div style="display:flex;gap:16px;flex-wrap:wrap"><div><label for="li-v">How many variants</label><select id="li-v" name="variants">${[1, 2, 3, 4, 6, 8, 12].map((n) => `<option value="${n}">${n}</option>`).join("")}</select></div>
      <div><label for="li-n">Your name</label><input id="li-n" name="by" type="text" maxlength="40" value="${esc(myName())}"></div></div>
      <div id="li-draft">${draftBox(ASK.draft)}</div>
      <div><button class="btn">Add to the queue</button></div></form>
    <p class="muted small">The Lab reads your idea as you type: which family it looks like, the data it needs and what it costs in trials. It does not run from here. It waits for an admin's yes, is then written as a rule with its pass bars, registered with a fingerprint and a ledger row, and only then run by the batch runner. Your goals are saved with it.</p></div>
    ${buildBox()}
    <h3>Queued ideas</h3>${rows.length ? table("Test ideas and their status", ["Asked", "By", "Idea", "Status and what happens next", ""], rows) : empty("No idea is queued.")}`;
}
// how fresh the page is: when this page last read the server, the newest result file and the last paper close
const etNow = () => new Date().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
function fresh(d) {
  const ran = d.tests.map((t) => String(t.ran || "")).filter(Boolean).sort().pop();
  const paper = d.tests.map((t) => (t.card.paper || {}).as_of || (t.card.under_test || {}).as_of).filter(Boolean).sort().pop();
  return `<span class="live-dot"></span> Checked ${etNow()} ET, and again every minute while this page is open. Newest test result: ${esc(ran ? ran.slice(0, 10) : "not in data")}. Last paper close: ${esc(paper || "not in data")} (paper accounts update after the 5:15 PM ET run on weekdays).`;
}
// admin writes from cards, the full page and the tracker: one log line each, then a reload
async function act(e, after) {
  const el = e.target.closest("[data-paper], [data-hide], [data-show], [data-stop], [data-resume]");
  if (!el) return false;
  const ds = el.dataset;
  if (ds.stop && !confirmStop(el)) return true;
  el.disabled = true;
  try {
    if (ds.paper) { await post("/api/research-bot/lab/paper", { id: ds.paper }); toast("Paper account started, labelled under test. No order is placed."); }
    else if (ds.hide) { await post("/api/research-bot/lab/hide", { id: ds.hide, hide: true }); toast("Hidden from the Lab. Open Hidden to show it again."); }
    else if (ds.show) { await post("/api/research-bot/lab/hide", { id: ds.show, hide: false }); toast("Back in the Lab's lists."); }
    else if (ds.stop) { await post("/api/research-bot/lab/stop-paper", { id: ds.stop, stop: true }); toast("Paper trading stopped. Its history is kept and its value is frozen at the last close."); }
    else if (ds.resume) { await post("/api/research-bot/lab/stop-paper", { id: ds.resume, stop: false }); toast("Paper trading resumes from the next close."); }
    await after();
  } catch (x) { el.disabled = false; toast(x.message); }
  return true;
}
// a two-step stop: the first press asks, the second within 6 seconds does it (no browser dialog)
function confirmStop(el) {
  if (el.dataset.armed) return true;
  el.dataset.armed = "1"; const was = el.textContent; el.textContent = "Press again to stop";
  setTimeout(() => { if (el.isConnected) { delete el.dataset.armed; el.textContent = was; } }, 6000);
  return false;
}
// "What's new": a debrief of everything lately (batches, builds, exams, paper, reports, data), newest first, key numbers picked out
const NEW = { kind: "all", days: 14, o: null, unseen: false };
// seen = older than "Mark all as seen", or opened once on this browser (a convenience in this browser only)
const nwKey = (i) => `${i.kind}|${i.at}|${i.title}`;
const opened = () => { try { return new Set(JSON.parse(localStorage.getItem("lab-new-opened") || "[]")); } catch (e) { return new Set(); } };
const unseen = (i, seenAt, op) => (!seenAt || i.at > seenAt) && !op.has(nwKey(i));
const TONE = { pass: ["var(--up)", "Pass"], watch: ["var(--warn)", "Worth watching"], fail: ["var(--down)", "Failed"], info: ["var(--muted)", "Update"] };
const sw = (k) => `<i class="nw-sw" style="background:${TONE[k][0]}"></i>`;
const KIND = { batch: "Batch", build: "Lab build", exam: "Exam", paper: "Paper", report: "Report", data: "Data" };
const GROUPTONE = { proven: "pass", hindsight: "watch", promising: "watch", failed: "fail" };
const lastSeen = () => { try { return localStorage.getItem("lab-new-seen") || ""; } catch (e) { return ""; } };
const chip = (label, val, good) => `<span class="nw-chip${good === true ? " good" : good === false ? " bad" : ""}"><small>${label}</small><b>${val}</b></span>`;
function keyChips(r) {
  if (!r) return "";
  return chip("Sharpe", nd(r.sharpe, (v) => num(v, 2)), r.sharpe == null ? null : r.sharpe >= 1.2)
    + chip("A year", `${nd(r.cagr, (v) => pct(v, 1))} <span class="muted">vs SPY ${nd(r.spy_cagr, (v) => pct(v, 1))}</span>`, r.cagr == null || r.spy_cagr == null ? null : r.cagr > r.spy_cagr)
    + chip("Profit factor", `${nd(r.pf, (v) => num(v, 2))} <span class="muted">vs SPY ${nd(r.spy_pf, (v) => num(v, 2))}</span>`, r.pf == null ? null : r.pf >= 2 && (r.spy_pf == null || r.pf > r.spy_pf))
    + chip("Worst drop", nd(r.max_dd, (v) => pct(v, 1)), r.max_dd == null ? null : r.max_dd >= -0.2)
    + chip("Evidence", `${nd(r.t, (v) => num(v, 2))} <span class="muted">bar ${nd(r.bar, (v) => num(v, 2))}</span>`, r.t == null || r.bar == null ? null : r.t >= r.bar);
}
function sharpeBars(rows) {
  const rs = rows.filter((r) => r.sharpe != null).slice(0, 12);
  if (!rs.length) return "";
  const W = 560, rowH = 22, H = rs.length * rowH + 26, L = 170, max = Math.max(2, ...rs.map((r) => r.sharpe)), min = Math.min(0, ...rs.map((r) => r.sharpe));
  const x = (v) => L + ((v - min) / (max - min)) * (W - L - 40);
  const bars = rs.map((r, i) => { const y = 8 + i * rowH, c = TONE[GROUPTONE[r.group] || "info"][0];
    return `<text x="${L - 6}" y="${y + 13}" text-anchor="end" class="nw-svg-lbl">${esc(r.name.slice(0, 26))}</text><rect x="${Math.min(x(0), x(r.sharpe))}" y="${y}" width="${Math.abs(x(r.sharpe) - x(0)).toFixed(1)}" height="15" rx="3" fill="${c}" opacity=".85"><title>${esc(r.name)}: Sharpe ${num(r.sharpe, 2)}</title></rect><text x="${x(Math.max(r.sharpe, 0)) + 4}" y="${y + 12}" class="nw-svg-val">${num(r.sharpe, 2)}</text>`; }).join("");
  const spy = rs.find((r) => r.spy_sharpe != null)?.spy_sharpe;
  const line = (v, label, dash) => `<line x1="${x(v)}" x2="${x(v)}" y1="2" y2="${H - 16}" stroke="var(--text)" stroke-dasharray="${dash}" opacity=".55"/><text x="${x(v)}" y="${H - 4}" text-anchor="middle" class="nw-svg-lbl">${label}</text>`;
  return `<figure class="nw-fig"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Sharpe of each result against the 1.2 goal">${bars}${line(GOAL_LINE, "goal 1.2", "4 3")}${spy != null ? line(spy, `SPY ${num(spy, 2)}`, "2 4") : ""}</svg>
    <figcaption class="small muted">Sharpe since 2020 for each result. Colours as in the key above. Dashed lines: the 1.2 goal and SPY over the same years.</figcaption></figure>`;
}
const GOAL_LINE = 1.2;
function paperBars(books) {
  const W = 560, rowH = 22, H = books.length * rowH + 10, L = 190, all = books.flatMap((b) => [b.ret, b.spy ?? 0]), m = Math.max(0.01, ...all.map(Math.abs));
  const x = (v) => L + ((v + m) / (2 * m)) * (W - L - 50);
  return `<figure class="nw-fig"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Paper return against SPY">${books.map((b, i) => { const y = 4 + i * rowH, c = b.ret >= (b.spy ?? 0) ? "var(--up)" : "var(--down)";
    return `<text x="${L - 6}" y="${y + 13}" text-anchor="end" class="nw-svg-lbl">${esc(b.name.slice(0, 28))}</text><rect x="${Math.min(x(0), x(b.ret))}" y="${y}" width="${Math.abs(x(b.ret) - x(0)).toFixed(1)}" height="15" rx="3" fill="${c}" opacity=".85"><title>${esc(b.name)}: ${pct(b.ret, 2)}, SPY ${nd(b.spy, (v) => pct(v, 2))}</title></rect>${b.spy != null ? `<line x1="${x(b.spy)}" x2="${x(b.spy)}" y1="${y - 1}" y2="${y + 16}" stroke="var(--text)" stroke-width="2" opacity=".6"/>` : ""}<text x="${x(Math.max(b.ret, 0)) + 4}" y="${y + 12}" class="nw-svg-val">${pct(b.ret, 2)}</text>`; }).join("")}
    <line x1="${x(0)}" x2="${x(0)}" y1="0" y2="${H}" stroke="var(--stroke)"/></svg><figcaption class="small muted">Return since each account started. In the pass colour: ahead of SPY over the same days; in the fail colour: behind. The small tick is SPY.</figcaption></figure>`;
}
function newItem(i, seenAt, op) {
  const [col, word] = TONE[i.tone] || TONE.info, fresh = unseen(i, seenAt, op);
  const when = new Date(i.at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
  let body = `<p class="small muted">${esc(i.about || "")}</p>`;
  if (i.rows) body += (i.trials ? `<p class="small">Added ${i.trials.added} trial${i.trials.added === 1 ? "" : "s"}; the ledger then read ${i.trials.after}.</p>` : "") + sharpeBars(i.rows)
    + (i.rows.length ? `<div class="nw-rows">${i.rows.map((r) => `<div class="nw-row" style="border-left-color:${TONE[GROUPTONE[r.group] || "info"][0]}"><p><a class="lab-open" href="#/labtest/${encodeURIComponent(r.id)}"><b>${esc(r.name)}</b></a> <span class="pill">${esc(r.verdict)}</span>${r.hindsight ? ' <span class="pill">hindsight</span>' : ""}</p><div class="nw-chips">${keyChips(r)}</div>${r.why ? `<p class="small muted">${esc(r.why)}</p>` : ""}</div>`).join("")}</div>` : "");
  if (i.books) body += paperBars(i.books);
  if (i.checks) body += `<ul class="small">${Object.entries(i.checks).map(([k, v]) => `<li>${v ? "✓" : "✗"} ${esc(k.replace(/_/g, " "))}</li>`).join("")}</ul>`;
  if (i.commit) body += `<p class="small"><a class="link-caps" href="https://github.com/tolu-adeb/DAISY/commit/${esc(i.commit)}" target="_blank" rel="noopener">Read it on GitHub →</a></p>`;
  return `<details class="nw-item" data-kind="${esc(i.kind)}" data-nw-key="${esc(nwKey(i))}" style="border-left-color:${col}"><summary><span class="nw-dot" style="background:${col}"></span><span class="nw-kind">${esc(KIND[i.kind] || i.kind)}</span>${i.asset === "futures" ? '<span class="pill lab-fut">futures</span>' : ""}${fresh ? '<span class="nw-fresh">new</span>' : ""}<b class="nw-title">${esc(i.title)}</b><span class="small muted nw-when">${esc(when)} ET</span>
    ${i.headline ? `<span class="nw-head">${esc(i.headline)}</span>` : ""}${i.best ? `<span class="nw-chips">${keyChips(i.best)}</span>` : ""}<span class="small" style="color:${col}">${word}</span></summary>${body}</details>`;
}
function newBox(o) {
  const seenAt = lastSeen(), op = opened(), items = o.items.filter((i) => (NEW.kind === "all" || i.kind === NEW.kind) && (!NEW.unseen || unseen(i, seenAt, op))), g = o.now.groups || {};
  const fresh = o.items.filter((i) => unseen(i, seenAt, op)).length;
  const tiles = [["Trials in the ledger", nd(o.now.trials, String), `evidence bar ${nd(o.now.bar, (v) => num(v, 2))}${(o.now.families || []).map((f) => `; ${f.trials} on the ${esc(f.family)}`).join("")}`], ["Proven on the back-test", g.proven ?? 0, "cleared every bar, no warning"],
    ["Passed with hindsight", g.hindsight ?? 0, "not counted as a pass"], ["Worth watching", g.promising ?? 0, "short of a bar"], ["Failed", g.failed ?? 0, "closed"]];
  let day = "", list = "";
  for (const i of items) {
    const d = new Date(i.at).toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric", timeZone: "America/New_York" });
    if (d !== day) { list += `<h4 class="nw-day">${esc(d)}</h4>`; day = d; }
    list += newItem(i, seenAt, op);
  }
  return `<div class="nw-tiles">${tiles.map(([a, b, c], k) => `<div class="nw-tile"${k ? ` style="border-top-color:${[null, TONE.pass[0], TONE.watch[0], TONE.watch[0], TONE.fail[0]][k]}"` : ""}><small>${a}</small><b>${b}</b><span class="small muted">${c}</span></div>`).join("")}</div>
    <p class="small">${esc(o.now.line || "")}</p>
    <div class="nw-tools"><span class="small">${fresh ? `<b>${fresh} unseen</b>: not opened yet and newer than your last Mark all as seen.` : "You have seen everything here."}</span>
      <span class="nw-filter">${["all", "batch", "build", "exam", "paper", "report", "data"].map((k) => `<button type="button" class="lab-chip${NEW.kind === k ? " on" : ""}" data-nw-kind="${k}">${k === "all" ? "All" : KIND[k]} ${k === "all" ? o.items.length : o.kinds[k] || 0}</button>`).join("")}<button type="button" class="lab-chip${NEW.unseen ? " on" : ""}" id="nw-unseen" aria-pressed="${NEW.unseen}">Unseen ${fresh}</button></span>
      <label class="small">Last <select id="nw-days">${[7, 14, 30].map((d) => `<option${d === NEW.days ? " selected" : ""}>${d}</option>`).join("")}</select> days</label>
      <button type="button" class="btn small quiet" id="nw-seen">Mark all as seen</button></div>
    <p class="small muted">How to read it: each line is one thing that happened; click it for the detail. ${sw("pass")} passed, ${sw("watch")} worth watching, ${sw("fail")} failed, ${sw("info")} an update. A number in the pass colour beats the goal or SPY; one in the fail colour misses it.</p>
    ${list || empty("Nothing in this window.")}<p class="small muted">${esc(o.note)}</p>`;
}
async function loadNew(box, quiet = false) {
  const host = $("#lab-new", box);
  if (!host) return;
  if (!host._nwSeen) {                       // opening an item marks it seen (the newest 500 kept in this browser)
    host._nwSeen = true;
    host.addEventListener("toggle", (e) => { const k = e.target.open && e.target.dataset && e.target.dataset.nwKey; if (!k) return;
      const op = opened(); if (op.has(k)) return; op.add(k); try { localStorage.setItem("lab-new-opened", JSON.stringify([...op].slice(-500))); } catch (x) { /* a convenience only */ }
      e.target.querySelector(".nw-fresh")?.remove(); }, true);
  }
  try { NEW.o = await api(`/api/research-bot/lab/new?days=${NEW.days}`); } catch (e) { if (!quiet) host.innerHTML = empty(`not in data: ${e.message}`); return; }
  const open = [...host.querySelectorAll("details[open]")].map((d) => d.querySelector(".nw-title")?.textContent);
  host.innerHTML = newBox(NEW.o);
  host.querySelectorAll("details").forEach((d) => { if (open.includes(d.querySelector(".nw-title")?.textContent)) d.open = true; });
}
const TABS = [["new", "What's new"], ["running", "Running now"], ["", "Stock strategies"], ["lessons", "Stock lessons"], ["futures", "Futures strategies"], ["futlessons", "Futures lessons"], ["paper", "Paper trading"], ["orders", "Order log"], ["pf", "Profit factor"], ["table", "Full table"], ["ideas", "Ask the Lab"], ["ops", "Ops deck"], ["status", "Status"]];
// the hands-off status page: one light per job, the latest digest, batch grades, the policy and the ops queue's results
const DOT = { success: "var(--up)", pending: "var(--muted)", running: "#4e9af1", error: "var(--warn)", failed: "var(--down)" };
async function loadStatus(box) {
  const host = $("#lab-status", box);
  if (!host) return;
  let o;
  try { o = await api("/api/research-bot/ops"); } catch (e) { host.innerHTML = empty(/403|admin/i.test(e.message) ? "Sign in as an admin to see the status page." : `not in data: ${e.message}`); return; }
  const d = o.digest || {}, L = d.lights || {};
  const lights = Object.entries(L).map(([k, v]) => `<li class="ops-light"><i style="background:${DOT[v.light] || "var(--muted)"}"></i><b>${esc(k.replace(/_/g, " "))}</b> <span class="pill">${esc(v.light)}</span><span class="small">${esc(v.words)}</span></li>`).join("");
  const g = Object.values(o.grades || {}).sort((a, b) => String(b.graded).localeCompare(String(a.graded))).slice(0, 6);
  const grades = g.length ? g.map((x) => `<details><summary><b>${esc(x.batch)}</b> <span class="small muted">graded ${esc(String(x.graded).slice(0, 16).replace("T", " "))} ET</span></summary>`
      + (x.exam ? `<p class="small">Exam passed: <b>${esc(String(x.exam.exam_passed))}</b></p>` : table(`${x.batch} graded`, ["Strategy", "Group", "Sharpe", "Return a year", "PF by month", "Worst drop", "Why"], x.rows.map((r) => [
        `<a class="lab-open" href="#/labtest/${encodeURIComponent(r.id)}">${esc(r.name)}</a>`, esc(r.group), nd(r.sharpe, (v) => num(v, 2)), nd(r.cagr, (v) => pct(v, 1)), nd(r.pf_monthly, (v) => num(v, 2)), nd(r.max_dd, (v) => pct(v, 1)), `<span class="small">${esc(r.why)}</span>`]), { numeric: [2, 3, 4, 5] }))
      + `</details>`).join("") : `<p class="muted small">No batch has been graded on this server yet.</p>`;
  const p = o.policy || {};
  const runs = (o.results || []).slice(0, 12).map((r) => [esc(r.id), esc(r.job), `<span style="color:${DOT[r.status] || "inherit"}">${esc(r.status)}</span>`, esc(String(r.ended || "").slice(0, 16).replace("T", " ")), `<details><summary class="small">output</summary><pre>${esc(r.output || "")}</pre></details>`]);
  const ls = (o.live_sync || {}).last;
  const sync = ls ? `<p class="ops-light"><i style="background:${DOT[ls.light] || "var(--muted)"}"></i><b>Live follows the test site</b> <span class="small">${esc(ls.words)}</span> <span class="small muted">(checked ${esc(String(ls.at || "").slice(11, 16))} ET)</span></p>`
    : `<p class="muted small">Live follows the test site: not switched on on this server yet.</p>`;
  host.innerHTML = `<p><b>${esc(d.headline || "No digest yet.")}</b> <span class="small muted">${d.at ? `Digest of ${esc(d.day)}, built ${esc(String(d.at).slice(11, 16))} ET.` : ""}</span></p>
    ${sync}
    <ul class="ops-lights">${lights}</ul>
    <h3>Graded batches</h3>${grades}
    <h3>Automation policy</h3><p class="small">${esc(p.file || "")}: <b>${esc(p.state || "not in data")}</b>${p.hash ? ` (hash ${esc(p.hash)})` : ""}. ${esc(p.note || "")}</p>
    <h3>Ops queue on the test site</h3>${runs.length ? table("Latest ops jobs", ["Id", "Job", "Status", "Ended (ET)", ""], runs) : `<p class="muted small">No ops job has run yet.</p>`}
    <p class="muted small">Allowed jobs: ${Object.keys(o.jobs || {}).map(esc).join(", ")}. Nothing here places an order. Only the live sync above moves the live site, and only to what the test site already serves.</p>`;
}
let tab = "", seen = "";
function paint(box) {
  const d = data, set = (sel, html) => { const el = $(sel, box); if (el) el.innerHTML = html; };
  set("#lab-sum", summary(d));
  set("#lab-fresh", fresh(d));
  set("#lab-cards", labCards(d));
  set("#lab-pf", regrade(d));
  set("#lab-results", results(d));
  set("#lab-queue", queueBox(d));
  set("#lab-fut", futBox(d));
  const tb = $("#lab-tools", box); if (tb && !tb.contains(document.activeElement)) tb.innerHTML = toolbar(d);
}
async function load(box, quiet = false) {
  try {
    const d = await api(q()), sig = JSON.stringify(d);
    if (quiet && sig === seen) { const f = $("#lab-fresh", box); if (f) f.innerHTML = fresh(d); return; }
    seen = sig; data = split(d);
    if (quiet && box.querySelector("figure.ic:hover, input:focus, textarea:focus, select:focus")) { const f = $("#lab-fresh", box); if (f) f.innerHTML = fresh(d); return; }
    paint(box);
  } catch (e) { if (!quiet) toast(e.message); }
}
// #view is one element for every page, so each listener is added once and calls the current page's handler
function bind(box, kind, fn) {
  box._lab = box._lab || {};
  if (!box._lab[kind]) box.addEventListener(kind, (e) => { const h = box._lab[kind]; if (h && /^#\/lab/.test(location.hash)) h(e); });
  box._lab[kind] = fn;
}
let tickRun = 0;
function everyMinute(box, fn) {
  const mine = ++tickRun;
  const id = setInterval(() => { if (mine !== tickRun || !document.body.contains(box)) return clearInterval(id); if (!document.hidden) fn(); }, 60000);
}
let askT = 0;
function askLater(box) {
  clearTimeout(askT);
  askT = setTimeout(async () => {
    const t = ($("#li-t", box) || {}).value || "", v = ($("#li-v", box) || {}).value || 1, host = $("#li-draft", box);
    if (!host) return;
    if (t.trim().length < 12) { ASK.draft = null; host.innerHTML = ""; return; }
    try { ASK.draft = await api(`/api/research-bot/lab/draft?idea=${encodeURIComponent(t)}&variants=${v}`); host.innerHTML = draftBox(ASK.draft); } catch (x) { /* the draft is a reading aid; the form still works */ }
  }, 400);
}
// "Make a variant" from a card or a strategy page: open Ask the Lab with the parent named and the box started
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-variant]");
  if (!b) return;
  Object.assign(ASK, { parent: b.dataset.variant, parentName: b.dataset.variantName, text: `Variant of ${b.dataset.variantName}: `, draft: null });
  location.hash = "#/lab/ideas";
});
export async function lab([t0] = []) {
  tab = TABS.some(([k]) => k === (t0 || "")) ? (t0 || "") : "";
  data = await api(q()); seen = JSON.stringify(data); split(data); labStyles();
  after = (box) => {
    wire(box); wireIcharts(box); paint(box);
    if (tab === "paper") loadPaper(box);
    if (tab === "orders") loadOrders(box);
    if (tab === "status") loadStatus(box);
    if (tab === "new") loadNew(box);
    if (tab === "running") loadRunning(box);
    if (tab === "ops") loadOps(box);
    if (tab === "lessons" || tab === "futlessons") loadLessons(box);
    if (tab === "" || tab === "futures") loadPaperLearn(box);
    everyMinute(box, () => { load(box, true); if (tab === "paper") loadPaper(box, true); if (tab === "orders") loadOrders(box, true); if (tab === "status" && !box.querySelector("#lab-status details[open]")) loadStatus(box); if (tab === "new") loadNew(box, true); if (tab === "ops") loadOps(box, true); });
    const later = () => { clearTimeout(timer); timer = setTimeout(() => load(box), 250); };
    bind(box, "input", (e) => {
      if (e.target.id === "lg-s") { G.sharpe = Number(e.target.value); $("#lg-s-v", box).textContent = num(G.sharpe, 2); later(); }
      if (e.target.id === "lg-d") { G.max_dd = -Number(e.target.value) / 100; $("#lg-d-v", box).textContent = pct(-G.max_dd, 0); later(); }
      if (e.target.id === "lg-b") { G.beat_spy = e.target.checked; later(); }
      if (e.target.id === "lab-q") { flt().q = e.target.value.trim(); $("#lab-cards", box).innerHTML = labCards(data); }
      if (e.target.id === "lab-sort") { flt().sort = e.target.value; try { localStorage.setItem(tab === "futures" ? "lab-sort-futures" : "lab-sort", e.target.value); } catch (x) { /* a convenience only */ } $("#lab-cards", box).innerHTML = labCards(data); }
      if (e.target.id === "li-t" || e.target.id === "li-v") { ASK.text = $("#li-t", box).value; askLater(box); }
    });
    if (!box._lbDrop) {
      box._lbDrop = true;
      const zone = (e) => e.target.closest && e.target.closest("#lb-dropzone");
      box.addEventListener("dragover", (e) => { const z = zone(e); if (!z) return; e.preventDefault(); z.classList.add("on"); });
      box.addEventListener("dragleave", (e) => { const z = zone(e); if (z && !z.contains(e.relatedTarget)) z.classList.remove("on"); });
      box.addEventListener("drop", (e) => { const z = zone(e); if (!z) return; e.preventDefault(); z.classList.remove("on"); addFiles(e.dataTransfer.files); const pk = $("#lb-picked", box); if (pk) pk.innerHTML = pickList(); });
    }
    bind(box, "change", (e) => { if (e.target.id === "lb-file") { addFiles(e.target.files); e.target.value = ""; const pk = $("#lb-picked", box); if (pk) pk.innerHTML = pickList(); return; } if (e.target.id === "li-v") askLater(box); if (e.target.id === "nw-days") { NEW.days = Number(e.target.value); loadNew(box); } });
    bind(box, "click", async (e) => {
      if (await opsClick(e, box)) return;
      if (await act(e, () => load(box))) return;
      if (await buildClick(e, box)) return;
      if (await attachClick(e, box)) return;
      const lbd = e.target.closest("[data-lb-drop]");
      if (lbd) { PICK.files.splice(Number(lbd.dataset.lbDrop), 1); PICK.note = ""; $("#lb-picked", box).innerHTML = pickList(); return; }
      const fh = e.target.closest("[data-fut-hold]");
      if (fh) { FH.show = fh.dataset.futHold; $("#lab-tools", box).innerHTML = toolbar(data); $("#lab-cards", box).innerHTML = labCards(data); return; }
      const nk = e.target.closest("[data-nw-kind]");
      if (nk) { NEW.kind = nk.dataset.nwKind; $("#lab-new", box).innerHTML = newBox(NEW.o); return; }
      if (e.target.closest("#nw-unseen")) { NEW.unseen = !NEW.unseen; $("#lab-new", box).innerHTML = newBox(NEW.o); return; }
      if (e.target.id === "nw-seen") { try { localStorage.setItem("lab-new-seen", new Date().toISOString()); } catch (x) { /* a convenience only */ } $("#lab-new", box).innerHTML = newBox(NEW.o); return; }
      if (e.target.id === "li-unparent") { ASK.parent = null; ASK.parentName = ""; $("#lab-queue", box).innerHTML = queueBox(data); return; }
      const dec = e.target.closest("[data-decide]"), chip = e.target.closest("[data-show-only]");
      if (chip) { flt().show = chip.dataset.showOnly; $("#lab-tools", box).innerHTML = toolbar(data); $("#lab-cards", box).innerHTML = labCards(data); return; }
      if (e.target.id === "lg-reset") { Object.assign(G, DEF); $("#lab-goals-box", box).innerHTML = goalsBox(); load(box); }
      if (dec) { try { await post("/api/research-bot/lab/decide", { id: dec.dataset.id, decision: dec.dataset.decide }); toast(dec.dataset.decide === "approved" ? "Approved. It still has to be registered before it runs." : "Denied."); load(box); } catch (x) { toast(x.message); } }
    });
    bind(box, "submit", async (e) => {
      if (e.target.id !== "lab-idea") return;
      e.preventDefault();
      const f = new FormData(e.target);
      try { await post("/api/research-bot/lab/request", { idea: f.get("idea"), by: keepName(f.get("by")), goals: { ...G }, variants: Number(f.get("variants") || 1), parent: ASK.parent }); toast("Queued. It waits for approval."); Object.assign(ASK, { parent: null, parentName: "", text: "", draft: null }); seen = ""; load(box); } catch (x) { toast(x.message); }
    });
  };
  const tabs = `<nav class="lab-tabs" aria-label="Lab sections">${TABS.map(([k, v]) => `<a href="#/lab${k ? "/" + k : ""}"${k === tab ? ' aria-current="page"' : ""}>${v}</a>`).join("")}</nav>`;
  const body = {
    "": section("Strategies", `<div id="lab-tools"></div><details class="lab-goals-wrap"><summary><b>Your goals</b> <span class="muted small">Sharpe, worst drop and SPY: they re-rate and re-order the list</span></summary><div id="lab-goals-box">${goalsBox()}</div></details><div id="lab-cards"></div>`, { wide: true }),
    paper: section("Paper trading", paperSection() + `<p class="small"><a class="link-caps" href="#/lab/orders">Every order of every paper strategy is on the Order log tab →</a></p>`, { wide: true }),
    orders: section("Order log", orderSection(), { wide: true }),
    pf: section("Regraded by profit factor", `<div id="lab-pf"></div>`, { wide: true }),
    table: section("Full table", `<div id="lab-results"></div>`, { wide: true }),
    ideas: section("Ask the Lab", `<div id="lab-queue"></div>`, { wide: true }),
    futures: section("Futures strategies", `<div id="lab-tools"></div><details class="lab-goals-wrap"><summary><b>Your goals</b> <span class="muted small">Sharpe, worst drop and SPY: they re-rate and re-order the list</span></summary><div id="lab-goals-box">${goalsBox()}</div></details><div id="lab-cards"></div><div id="lab-fut"></div>`, { wide: true }),
    running: section("Running now", runningSection(), { wide: true }),
    lessons: section("What the stock search has learned", lessonsSection("stocks"), { wide: true }),
    futlessons: section("What the futures search has learned", lessonsSection("futures"), { wide: true }),
    new: section("What's new", `<div id="lab-new"><p class="muted small">Loading what changed lately.</p></div>`, { wide: true }),
    ops: section("Ops deck", opsSection(), { wide: true }),
    status: section("Status", `<div id="lab-status"><p class="muted small">Loading the status lights.</p></div>`, { wide: true }),
  }[tab];
  return hero("Bots", "Lab.", "Every strategy test in one place: what was tried, how it scored, why it worked or did not, and what is on paper now.", { short: true, extra: botTabs("lab") + tabs + `<p class="small muted lab-fresh" id="lab-fresh"></p>` })
    + (tab === "" || tab === "futures" ? section("At a glance", `<div id="lab-sum"></div>`, { wide: true }) : "")
    + (tab === "" || tab === "futures" ? section("What paper taught us", paperLearnSection(tab === "futures" ? "futures" : "stocks"), { wide: true }) : "")
    + body
    + `<section><div class="wrap">${data.notes.map((n) => `<p class="muted small">${esc(n)}</p>`).join("")}<p class="muted small">Research, not a signal. Research, not advice. Past results do not predict the next trade.</p></div></section>`;
}
// one strategy on its own page, like present mode: big numbers first, then why, the rating, the projection and history
let labKeys = null;
export async function labtest([id] = []) {
  const d = await api(`/api/research-bot/lab?sharpe=${G.sharpe}&max_dd=${G.max_dd}&beat_spy=${G.beat_spy}&detail=${encodeURIComponent(id || "")}`);
  data = d;
  const t = d.tests.find((x) => x.id === id);
  if (!t || !d.detail) return hero("Lab", "Strategy not found.", "It may have been renamed or its result file is not on this server.", { short: true, extra: `<a class="link-caps" href="#/lab">Back to the Lab</a>` });
  labStyles();
  const grp = t.asset === "futures" ? (d.futures || {}).groups || {} : d.groups;
  const list = ["proven", "hindsight", "promising", "failed"].flatMap((g) => grp[g] || []).concat(t.card.hidden ? [t.id] : []);
  const i = Math.max(0, list.indexOf(t.id)), by = Object.fromEntries(d.tests.map((x) => [x.id, x]));
  const prev = by[list[(i - 1 + list.length) % list.length]], next = by[list[(i + 1) % list.length]];
  const go = (x) => `#/labtest/${encodeURIComponent(x.id)}`;
  after = (box) => {
    wireIcharts(box);
    bind(box, "input", null); bind(box, "submit", null);
    bind(box, "click", (e) => act(e, async () => window.dispatchEvent(new HashChangeEvent("hashchange"))));
    if (labKeys) document.removeEventListener("keydown", labKeys);
    labKeys = (e) => { if (!location.hash.startsWith("#/labtest")) { document.removeEventListener("keydown", labKeys); labKeys = null; return; }
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "")) return;
      if (e.key === "ArrowRight") location.hash = go(next);
      if (e.key === "ArrowLeft") location.hash = go(prev);
      if (e.key === "Escape") location.hash = "#/lab"; };
    document.addEventListener("keydown", labKeys);
  };
  const c = t.card, rec = t.recent && t.recent.recent_wf_sharpe != null, spyS = rec ? t.recent.spy_recent_sharpe : t.spy_sharpe, g = t.pf_goal || {};
  const tile = (k, v, sub) => `<div class="stat"><span class="caps muted">${k}</span><span class="v num">${v}</span><span class="muted small">${sub}</span></div>`;
  const tiles = [
    tile(rec ? "Sharpe 2020-now" : "Sharpe, full history", nd(t.headline, (x) => num(x, 2)), `SPY ${nd(spyS, (x) => num(x, 2))} · goal ${num(d.goals.sharpe, 1)}`),
    tile("Sharpe 2016-now", nd(fullS(t), (x) => num(x, 2)), "whole sample, walk-forward · display only"),
    ...(t.spread ? [tile("Sharpe with real spreads", nd(t.spread.recent, (x) => num(x, 2)), `2020-now · ${nd(t.spread.full, (x) => num(x, 2))} 2016-now · per-stock spreads`)] : []),
    ...(t.requoted ? [tile("Regraded, real price filter", nd2(t.requoted.new.recent), `was ${nd2(t.requoted.old.recent)} · ${esc(t.requoted.new.grade)}, was ${esc(t.requoted.old.grade)} · return a year ${nd(t.requoted.new.cagr, (x) => pct(x, 1))}, was ${nd(t.requoted.old.cagr, (x) => pct(x, 1))}`)] : []),
    tile("Return a year", nd(t.cagr, (x) => pct(x, 1)), `SPY ${nd(t.spy_cagr, (x) => pct(x, 1))}`),
    tile("Profit factor, by month", nd(g.monthly, (x) => num(x, 2)), `SPY ${nd(g.spy_monthly, (x) => num(x, 2))} · goal 2.0`),
    tile("Profit x a month", nd(t.profit_x, (p) => xm(p.monthly)), `${nd((t.profit_x || {}).yearly, (x) => `${num(x, 2)}x a year`)} · realistic 1.10x · stretch 1.2x`),
    tile("Worst drop", nd(t.max_dd, (x) => pct(x, 1)), "limit −20%"),
    tile("Evidence bar", nd(t.t, (x) => num(x, 2)), `needs ${nd(t.t_bar, (x) => num(x, 2))}`)].join("");
  const stopLine = c.paper_stopped ? `<p class="warn small">Paper trading stopped ${esc(String(c.paper_stopped.at).slice(0, 16).replace("T", " "))} UTC by ${esc(c.paper_stopped.by || "admin")}. Its value is frozen after the ${esc(c.paper_stopped.last_session_in)} close; the history is kept.</p>` : "";
  const hidLine = c.hidden ? `<p class="muted small">Hidden from the Lab's lists by ${esc(c.hidden.by || "admin")}. The record and verdict are unchanged.</p>` : "";
  return `<section class="present lab-page"><div class="present-top"><a class="link-caps" href="#/lab">← Lab</a><span class="caps muted">${i + 1} of ${list.length} · ${esc(d.group_words[c.hidden ? "hidden" : c.group])}</span> ${pillFor(t)} ${paperBadge(c)}</div>
    <h1>${esc(c.plain_name)} ${t.asset === "futures" ? futPill : ""}</h1>
    <p class="lede">${esc(c.why_not)}</p>${futLines(t)}
    <p class="small muted">${esc(t.name)} · ${esc(t.batch)} · ran ${esc(t.ran || "not in data")}${t.fingerprint ? ` · fingerprint ${esc(t.fingerprint)}` : ""} · verdict: ${esc(t.verdict || "not in data")}</p>
    <div class="stats lab-tiles">${tiles}</div>
    <p>${light(c)}</p>${stopLine}${hidLine}${paperLine(t)}${actions(t, true)}<p>${variantBtn(t, true)}</p>
    ${explainedBox(t, true)}
    ${explainBlock(d, t)}
    <nav class="present-nav" aria-label="Move between strategies"><a class="btn" href="${go(prev)}">← ${esc(prev.card.plain_name)}</a>
      <a class="link-caps" href="#/lab">Back to the Lab</a>
      <a class="btn" href="${go(next)}">${esc(next.card.plain_name)} →</a></nav>
    <p class="muted small">Left and right arrow keys move between strategies; Esc goes back. Research, not a signal. Research, not advice.</p></section>`;
}
