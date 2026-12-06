// DAISY dashboard - the Lab (test site): every stored test with a rating against goals the reader sets, a plain-words
// explanation, projections, and a queue of test ideas that wait for an admin's yes. The goals change the view only.
// Every number comes from /api/research-bot/lab (computed in Python). Research, not a signal. Research, not advice.
import { $, api, post, esc, state, toast, num, pct, hero, section, table, empty, pill } from "./ui.js";
import { growthLines, fanChart, wire, botTabs } from "./bots.js";
import { paperSection, loadPaper } from "./papertrack.js";
import { ichart, wireIcharts } from "./ichart.js";

let after = null;
export function afterRender(view, box) { const f = after; after = null; if (f) f(box); }
const isAdmin = () => state.role === "admin";
const nd = (x, f) => (x == null ? "not in data" : f(x));
const G = { sharpe: 1.2, max_dd: -0.2, beat_spy: true }, DEF = { ...G };
let picked = null, data = null, timer = 0;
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
  const p = d.plain, b = p && p.best;
  if (!p) return "";
  const top = Math.max(p.goal, b && b.sharpe != null ? b.sharpe : 0, b && b.spy != null ? b.spy : 0) * 1.1 || 1;
  const row = (label, v, note) => `<li><span>${label}</span><span class="lab-meter"><i style="width:${v == null ? 0 : Math.max(0, Math.round((v / top) * 100))}%"></i></span><span class="num">${v == null ? "not in data" : num(v, 2)}${note ? ` <span class="muted small">${esc(note)}</span>` : ""}</span></li>`;
  return `<p style="font-size:1.05rem"><b>${esc(p.line)}</b></p>`
    + (b ? `<ul class="lab-parts" style="max-width:720px">${row(`Best candidate: ${esc(b.name)}`, b.sharpe, b.basis)}${row(`The ${term("sharpe", "Sharpe")} goal`, p.goal, "")}${row("SPY, same period", b.spy, "")}</ul>
      <p class="small"><b>Two goal lines:</b> ${term("sharpe", "Sharpe")} of ${num(p.goal, 1)}, and the ${term("pf", "profit factor")} goal (${esc(p.pf_goal_words || "")}).${p.reach_both_goals && p.reach_both_goals.length ? ` Reaching both on the back-test: ${p.reach_both_goals.map(esc).join(", ")}.` : ""}</p>
      <p class="muted small">The best candidate is not a pass: see its card for why. A back-test Sharpe is an estimate, not a promise.</p>` : "");
}
function summary(d) {
  const s = d.summary, st = (k, v, sub) => `<div class="stat"><span class="caps muted">${k}</span><span class="v num">${v}</span><span class="muted small">${sub}</span></div>`;
  return plainBox(d) + `<div class="stats">${st("Results listed", String(s.tests), s.ledger_trials ? `of at least ${s.ledger_trials} trials counted; see the note below` : "each registered before it ran")}${st("Passed their own bars", String(s.passed_registered), "the registered verdict")}
    ${st("Meet your goals", String(s.meet_goals), `Sharpe ${num(d.goals.sharpe, 2)}, drop within ${pct(-d.goals.max_dd, 0)}${d.goals.beat_spy ? ", beats SPY" : ""}`)}
    ${st("Close", String(s.close), "Sharpe 0.8 or better, short of your goals")}</div>`;
}
// protocol v3.1: the walk-forward Sharpe since 2020, with its give-or-take and SPY over the same days; never computed here
const recentCell = (r) => (r && r.recent_wf_sharpe != null ? `<b>${num(r.recent_wf_sharpe, 2)}</b>${r.recent_wf_se != null ? ` <span class="muted small">±${num(r.recent_wf_se, 2)}</span>` : ""}<br><span class="muted small">SPY ${r.spy_recent_sharpe != null ? num(r.spy_recent_sharpe, 2) : "not in data"}</span>` : `<span class="muted small">not in data</span>`);
const BADGE = { pass: ["Pass", "var(--up)"], candidate: ["Candidate", "var(--warn)"], closed: ["Closed", "var(--muted)"] };
const money = (x) => `$${Number(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
function paperLine(t) {
  const c = t.card, u = c.under_test, r = c.paper;
  let out = "";
  if (u) out += `<p class="small"><b>Under test on paper</b> since ${esc(u.since)}, from ${money(u.start_equity)}: ${u.value != null ? `<b>${money(u.value)}</b> (${pct(u.total_return, 2)}) after ${u.sessions} session${u.sessions === 1 ? "" : "s"}, as of ${esc(u.as_of)}` : u.tracked ? "no session yet. The first one arrives with the next nightly paper run" : "not in data. The nightly paper tracker does not follow this book yet, so it has to be added before a record starts"}. Paper only: no order is placed.</p>`;
  else if (r) out += `<p class="small muted">Paper record since ${esc(r.track_from || "not in data")}: ${r.sessions == null ? "not in data" : `${r.sessions} sessions`}, ${r.total_return == null ? "return not in data" : pct(r.total_return, 2)}. A few sessions say almost nothing.</p>`;
  if (c.can_approve && isAdmin()) out += `<div><button class="btn small" type="button" data-paper="${esc(t.id)}">Approve for paper</button><p class="muted small" style="margin:6px 0 0">Starts a ${money(d0().paper_log.start_equity)} paper account labelled under test. Never an order.</p></div>`;
  return out;
}
const d0 = () => data;
const line = (k, v) => `<div style="display:flex;justify-content:space-between;gap:12px;padding:3px 0;border-top:var(--hair) solid var(--stroke)"><span class="muted">${k}</span><span class="num" style="text-align:right;white-space:nowrap">${v}</span></div>`;
// profit factor from the stored daily returns (computed on the server): since 2020 first, whole history beside it
const pfDay = (p) => (p ? (p.recent != null ? p.recent : p.full) : null);
const pfCell = (t) => { const g = t.pf_goal || {}; return g.monthly == null ? "not in data" : `<b>${num(g.monthly, 2)}</b> <span class="muted">SPY ${nd(g.spy_monthly, (x) => num(x, 2))}</span> ${g.meets ? `<span class="pill desk-ok">goal met</span>` : ""}`; };
const PFW = { monthly_at_least_2: "under 2.0", above_spy_profit_factor: "not above SPY's", return_above_spy: "return under SPY's", drop_within_20: "drop deeper than 20%" };
const goalCell = (g) => (g.meets ? `<span class="pill desk-ok">meets</span>` : esc([...g.fails.map((k) => PFW[k]), ...(g.not_in_data.length ? ["SPY comparison not in data"] : [])].join(", ")));
function regrade(d) {
  const g = d.pf_regrade, by = Object.fromEntries(d.tests.map((t) => [t.id, t]));
  if (!g || !g.order.length) return empty("No stored daily series on this server, so profit factor is not in data.");
  const row = (id) => { const t = by[id], p = t.pf, q = t.pf_goal, mv = t.sharpe_rank - t.pf_rank; return [`${t.pf_rank}`, `<b>${esc(t.card.plain_name)}</b><br><span class="small muted">${esc(t.batch)}</span>`, `<b>${num(q.monthly, 2)}</b>`, nd(q.spy_monthly, (x) => num(x, 2)), nd(pfDay(p), (x) => num(x, 2)),
    nd(t.headline, (x) => num(x, 2)), `${nd(t.cagr, (x) => pct(x, 1))} <span class="muted small">SPY ${nd(t.spy_cagr, (x) => pct(x, 1))}</span>`, nd(t.max_dd, (x) => pct(x, 1)), goalCell(q), `${t.sharpe_rank}${mv ? ` <span class="muted small">${mv > 0 ? "up" : "down"} ${Math.abs(mv)}</span>` : ""}`, esc(t.verdict)]; };
  const head = ["Rank", "Strategy", "Profit factor, by month", "SPY, same days", "By day", "Sharpe", "Return a year", "Worst drop", "Profit factor goal", "Rank by Sharpe", "Verdict"];
  const opt = { numeric: [0, 2, 3, 4, 5, 6, 7, 9] };
  const top = g.order.slice(0, 12).map(row), rest = g.order.slice(12).map(row), both = g.meets_with_sharpe_goal.map((id) => esc(by[id].card.plain_name));
  return `<p><b>The profit factor goal, beside Sharpe ${num(d.goals.sharpe, 1)}:</b> ${esc(g.rule_words)}. ${g.meets.length} of ${g.with_series} results with a stored series meet it, and ${both.length} of those also reach Sharpe ${num(d.goals.sharpe, 1)}${both.length ? `: ${both.join(", ")}` : ""}. Reaching both goal lines is not a pass: the evidence bar, the cost and regime checks and paper trading still apply.</p>`
    + table("Strategies ranked by profit factor", head, top, opt)
    + (rest.length ? `<details><summary><b>The other ${rest.length}</b></summary>${table("The rest, ranked by profit factor", head, rest, opt)}</details>` : "")
    + `<p class="small muted">${esc(g.note)} "By month" is the same sum over calendar months, since 2020 where the series reaches back. ${g.without_series ? `${g.without_series} older results have no stored series and read "not in data". ` : ""}A book can rank high here with a tiny return, which is why the goal also asks for a return above SPY's. "Up" or "down" is how far the rank moves against the rank by Sharpe.</p>`;
}
function card(t) {
  const c = t.card, b = BADGE[c.badge] || BADGE.closed, rec = t.recent && t.recent.recent_wf_sharpe != null;
  const spyS = rec ? t.recent.spy_recent_sharpe : t.spy_sharpe;
  return `<article class="card sm" style="border-left:3px solid ${b[1]}">
    <div class="card-top"><h3 style="margin:0"><button type="button" class="lab-pick${t.id === picked ? " on" : ""}" data-id="${esc(t.id)}">${esc(c.plain_name)}</button></h3><span class="pill" style="border-color:${b[1]};color:${b[1]}">${t.verdict === "passes" && c.badge === "candidate" ? "Passed, under goal" : b[0]}</span></div>
    <p class="small muted" style="margin:0">${esc(t.name)} · ${esc(t.batch)}</p>
    <div class="small">
      ${line(`${term("sharpe", "Sharpe")} ${rec ? `(${term("wf", "since 2020")})` : "(full history)"}`, `<b>${nd(t.headline, (x) => num(x, 2))}</b> <span class="muted">SPY ${nd(spyS, (x) => num(x, 2))}</span>`)}
      ${line("Return a year", `${nd(t.cagr, (x) => pct(x, 1))} <span class="muted">SPY ${nd(t.spy_cagr, (x) => pct(x, 1))}</span>`)}
      ${line(`${term("pf", "Profit factor")} (by month)`, pfCell(t))}
      ${line(term("dd", "Worst drop"), nd(t.max_dd, (x) => pct(x, 1)))}
      ${line(term("bar", "Evidence bar"), `${nd(t.t, (x) => num(x, 2))} <span class="muted">needs ${nd(t.t_bar, (x) => num(x, 2))}</span>`)}
    </div>
    <p class="small" style="margin:0">${esc(c.why_not)}</p>${paperLine(t)}</article>`;
}
function labCards(d) {
  if (!d.tests.length) return empty("No test result file is on this server yet.");
  if (!d.groups) return "";
  const by = Object.fromEntries(d.tests.map((t) => [t.id, t]));
  const grp = (g) => (d.groups[g] || []).map((id) => by[id]).filter(Boolean);
  const block = (g, note) => { const xs = grp(g); return `<section class="lab-group lab-group-${g}"><header class="lab-group-head"><h3>${esc(d.group_words[g])} <span class="lab-count">${xs.length}</span></h3><p class="muted small">${note}</p></header>${xs.length ? `<div class="cards">${xs.map(card).join("")}</div>` : `<p class="muted">None.</p>`}</section>`; };
  const shut = grp("closed");
  return block("close", "A Sharpe of 1.0 or better and not marked down by a final exam. None of these is proven: each card says what is missing.")
    + block("kept", "On the nightly paper tracker, started from here, or passed its own bars without reaching the goal.")
    + `<details class="lab-group lab-group-closed"><summary class="lab-group-head"><h3>${esc(d.group_words.closed)} <span class="lab-count">${shut.length}</span></h3><p class="muted small">Failed its own bars, fell short of the keeping floor, or was marked down by a final exam. Open to see them.</p></summary><div class="cards">${shut.map(card).join("")}</div></details>`
    + `<p class="muted small">Click a name to open its full explanation below. Move over an underlined word for what it means.${d.paper_log && !d.paper_log.chain_ok ? ` <span class="warn">The under-test paper log failed its integrity check.</span>` : ""}</p>`;
}
function results(d) {
  if (!d.tests.length) return empty("No test result file is on this server yet.");
  const rows = d.tests.map((t) => [String(t.rank), grade(t.rating), `<button type="button" class="lab-pick${t.id === picked ? " on" : ""}" data-id="${esc(t.id)}">${esc(t.name)}</button><br><span class="small muted">${esc(t.batch)} · ran ${esc(t.ran)}</span>`,
    recentCell(t.recent), nd(t.sharpe, (x) => num(x, 2)), nd(t.spy_sharpe, (x) => num(x, 2)), nd(t.cagr, (x) => pct(x, 1)), nd(t.max_dd, (x) => pct(x, 1)),
    t.odds ? pct(t.odds.p_goal, 0) : "not in data", esc(t.verdict || "not in data"), t.rating.meets_all ? `<span class="pill desk-ok">meets your goals</span>` : `<span class="pill">short</span>`,
    t.holdout === "spent" ? pill("final exam spent") : t.holdout === "parts spent" ? pill(t.rating.weak_parts.length ? "parts failed the final exam" : "parts in the final exam") : t.twin_caveat ? `<span class="small" title="${esc(t.twin_caveat)}">sealed, kin failed</span>` : `<span class="muted small">sealed</span>`]);
  return table("Every stored test, best rating first", ["#", "Rating", "Test", "Since 2020, walk-forward", "Full-history Sharpe", "SPY, same years", "Return a year", "Worst drop", "Odds of the goal", "Registered verdict", "Your goals", "Final exam"], rows, { numeric: [0, 3, 4, 5, 6, 7, 8] })
    + `<p class="muted small">Click a test's name to open it. The rating (A to F) is a reading aid, untested as a predictor.</p>`;
}
function detail(d) {
  const o = d.detail, t = o && d.tests.find((x) => x.id === o.id);
  if (!t) return `<p class="muted">Pick a test from the list to see why it worked or did not, its rating in detail and its projection.</p>`;
  const r = t.rating, od = t.odds;
  const bars = r.parts.map((p) => `<li><span>${esc(p.what)}</span><span class="lab-meter"><i style="width:${Math.round((p.points / p.of) * 100)}%"></i></span><span class="num">${num(p.points, 0)} of ${p.of}</span></li>`).join("");
  return `<h3>${grade(r)} ${esc(t.name)} <span class="muted small">${esc(t.batch)}${t.fingerprint ? ` · fingerprint ${esc(t.fingerprint)}` : ""}</span></h3>
    <div class="two"><div><h3>Why it worked, or did not</h3><ul class="feed">${o.why.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
      <div><h3>Rating: ${num(r.score, 0)} of 100</h3><p class="small muted">Rated on its Sharpe ${esc(r.basis || "full history")}${t.tier ? `. Tier from its own test: <b>${esc(t.tier)}</b>` : ""}.</p><ul class="lab-parts">${bars}</ul>
        ${r.missing.length ? `<p class="muted small">Not in data, so scored 0: ${esc(r.missing.join(", "))}.</p>` : ""}${r.capped_by_holdout ? `<p class="warn small">Capped at D: ${r.weak_parts.length ? `its part${r.weak_parts.length > 1 ? "s" : ""} ${esc(r.weak_parts.join(", "))} did badly in the final exam on unseen data` : "its final exam on unseen data failed"}.</p>` : ""}${r.capped_by_goals ? `<p class="muted small">Held at B: an A is only for a test that meets every goal you set.</p>` : ""}
        <p class="small">Against your goals: Sharpe ${yes(r.meets.sharpe)}, worst drop ${yes(r.meets.max_dd)}, beats SPY ${yes(r.meets.beat_spy)}.</p></div></div>
    <h3>Projection</h3>${od ? `<p>Measured Sharpe ${num(t.sharpe, 2)}, give or take ${num(od.std_error, 2)}: the true figure is probably between ${num(od.range_95[0], 2)} and ${num(od.range_95[1], 2)}. Rough odds that it is really at least ${num(d.goals.sharpe, 2)}: <b>${pct(od.p_goal, 0)}</b>. Odds that it is above zero: ${pct(od.p_positive, 0)}. <span class="muted small">These use this one back-test and ignore how many ideas were tried, so they read too high for the best ones.</span></p>` : `<p class="muted">Odds: not in data (the test stores no length of history).</p>`}
    ${projection(t, o)}
    ${o.curve ? `<h3>Back-test history</h3><p class="small muted">Growth of $1 by month after costs, with SPY over the same months. Zoom with the buttons; a zoomed stretch restarts at $1.</p>`
      + ichart(`hist-${t.id}`, [{ name: t.name.replace(/_/g, " "), color: "#4e9af1", pts: o.curve }].concat(o.spy_curve ? [{ name: "SPY", color: "var(--muted)", dash: true, pts: o.spy_curve }] : []),
        { unit: "x", base: 1, rebase: true, label: `${t.name} back-test growth with SPY`, ranges: [{ label: "Since 2020", from: "2020-01" }, { label: "Since 2023", from: "2023-01" }] })
      + (o.spy_curve ? "" : `<p class="muted small">SPY over the same months: not in data on this server.</p>`) : ""}`;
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
function queueBox(d) {
  const qs = d.queue || [];
  const rows = qs.map((r) => [esc(String(r.at || "").slice(0, 10)), esc(r.by || ""), esc(r.idea), `<b>${esc(r.status)}</b><br><span class="small muted">${esc(r.note || "")}</span>`,
    r.status === "waiting for approval" && isAdmin() ? `<button class="btn small" type="button" data-decide="approved" data-id="${esc(r.id)}">Approve</button> <button class="btn small" type="button" data-decide="denied" data-id="${esc(r.id)}">Deny</button>` : ""]);
  return `<form id="lab-idea" class="stack" style="max-width:640px">
      <div><label for="li-t">Describe a strategy to test, in plain words</label><textarea id="li-t" name="idea" maxlength="600" required placeholder="Example: each month hold the three sectors with the best six-month return, and move to Treasuries when SPY is under its 200-day average."></textarea></div>
      <div><label for="li-n">Your name</label><input id="li-n" name="by" type="text" maxlength="40"></div>
      <div><button class="btn">Add to the queue</button></div></form>
    <p class="muted small">An idea does not run from here. It waits for an admin's yes, is then written as a rule with its pass bars, registered with a fingerprint and counted as a trial, and only then run. Your goals above are saved with it.</p>
    <h3>Waiting on your approval</h3>${rows.length ? table("Test ideas and their status", ["Asked", "By", "Idea", "Status", ""], rows) : empty("No idea is queued.")}`;
}
function paint(box) {
  const d = data;
  $("#lab-sum", box).innerHTML = summary(d);
  $("#lab-cards", box).innerHTML = labCards(d);
  $("#lab-pf", box).innerHTML = regrade(d);
  $("#lab-results", box).innerHTML = results(d);
  $("#lab-detail", box).innerHTML = detail(d);
  $("#lab-queue", box).innerHTML = queueBox(d);
}
async function load(box) {
  try { data = await api(q()); paint(box); } catch (e) { toast(e.message); }
}
export async function lab() {
  data = await api(q());
  after = (box) => {
    wire(box); wireIcharts(box); paint(box); loadPaper(box);
    const later = () => { clearTimeout(timer); timer = setTimeout(() => load(box), 250); };
    box.addEventListener("input", (e) => {
      if (e.target.id === "lg-s") { G.sharpe = Number(e.target.value); $("#lg-s-v", box).textContent = num(G.sharpe, 2); later(); }
      if (e.target.id === "lg-d") { G.max_dd = -Number(e.target.value) / 100; $("#lg-d-v", box).textContent = pct(-G.max_dd, 0); later(); }
      if (e.target.id === "lg-b") { G.beat_spy = e.target.checked; later(); }
    });
    box.addEventListener("click", async (e) => {
      const pick = e.target.closest(".lab-pick"), dec = e.target.closest("[data-decide]"), pap = e.target.closest("[data-paper]");
      if (pap) { pap.disabled = true; try { await post("/api/research-bot/lab/paper", { id: pap.dataset.paper }); toast("Paper account started, labelled under test. No order is placed."); load(box); } catch (x) { pap.disabled = false; toast(x.message); } return; }
      if (e.target.id === "lg-reset") { Object.assign(G, DEF); $("#lab-goals-box", box).innerHTML = goalsBox(); load(box); }
      if (pick) { picked = pick.dataset.id; await load(box); $("#lab-detail", box).scrollIntoView({ behavior: "smooth", block: "start" }); }
      if (dec) { try { await post("/api/research-bot/lab/decide", { id: dec.dataset.id, decision: dec.dataset.decide }); toast(dec.dataset.decide === "approved" ? "Approved. It still has to be registered before it runs." : "Denied."); load(box); } catch (x) { toast(x.message); } }
    });
    box.addEventListener("submit", async (e) => {
      if (e.target.id !== "lab-idea") return;
      e.preventDefault();
      const f = new FormData(e.target);
      try { await post("/api/research-bot/lab/request", { idea: f.get("idea"), by: f.get("by"), goals: { ...G } }); toast("Queued. It waits for approval."); load(box); } catch (x) { toast(x.message); }
    });
  };
  return hero("Bots", "Lab.", "Every strategy test in one place: what was tried, how it scored, why it worked or did not, and what to try next. Set your own goals and the list re-rates itself.", { short: true, extra: botTabs("lab") })
    + section("At a glance", `<div id="lab-sum"></div>`, { wide: true })
    + section("Paper trading", paperSection(), { wide: true })
    + section("Your goals", `<div id="lab-goals-box">${goalsBox()}</div>`, { wide: true })
    + section("Strategies", `<div id="lab-cards"></div>`, { wide: true })
    + section("Regraded by profit factor", `<div id="lab-pf"></div>`, { wide: true })
    + section("Full table", `<details><summary><b>Every stored test in one table</b> <span class="muted small">open for the ratings and every column</span></summary><div id="lab-results"></div></details>`, { wide: true })
    + section("The test you picked", `<div id="lab-detail"></div>`, { wide: true })
    + section("Try an idea", `<div id="lab-queue"></div>`, { wide: true })
    + `<section><div class="wrap">${data.notes.map((n) => `<p class="muted small">${esc(n)}</p>`).join("")}<p class="muted small">Research, not a signal. Research, not advice. Past results do not predict the next trade.</p></div></section>`;
}
