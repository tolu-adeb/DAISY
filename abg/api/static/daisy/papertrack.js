// DAISY dashboard - the paper trading tracker on the Lab: which books are on paper, which are mirrored to the Alpaca
// PAPER account, Alpaca's plan, sent orders and holdings, and every account against SPY on the same days.
// Every number comes from /api/research-bot/paper/desk (computed in Python from the nightly paper files). Display only:
// nothing here decides or sends anything. Research, not a signal. Research, not advice.
import { $, api, post, esc, num, table, empty, state, toast, hero, section } from "./ui.js";
import { ichart, wireIcharts } from "./ichart.js";

const COLORS = ["#4e9af1", "#e8a33d", "#3fb68b", "#d0679d", "#8f7cf0", "#5cc4d8", "#c8b43a", "#e2725b", "#7fb24a", "#b07ad6", "#d98c5f", "#56a8a0", "#c46b6b", "#8a9bb0"];
const money = (x) => (x == null ? "not in data" : `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
const pc = (x, d = 2) => (x == null ? `<span class="muted">not in data</span>` : `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%</span>`);
const pcT = (x, d = 2) => (x == null ? "not in data" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%`);
const et = (ts) => { const d = new Date(ts); return isNaN(d) ? String(ts) : d.toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) + " ET"; };
let D = null, pick = null, L = null, seen = "";
const isAdmin = () => state.role === "admin";

const chart = (id, series, unit, label) => ichart(id, series, { unit, label, base: unit === "%" ? 0 : null });

function allChart(d) {
  const rel = (pts) => pts.map(([dd, v]) => [dd, (v / 100000 - 1) * 100]);
  const s = d.books.filter((b) => b.curve.length).map((b, i) => ({ name: b.name, color: COLORS[i % COLORS.length], pts: rel(b.curve) }));
  const spy = d.books.map((b) => b.spy_curve).filter((c) => c && c.length).sort((a, b) => b.length - a.length)[0];
  if (spy) s.push({ name: "SPY", color: "var(--muted)", dash: true, pts: rel(spy) });
  return chart("all", s, "%", "Every paper account's return since it started, with SPY");
}

function bookBox(d, b) {
  if (!b) return "";
  if (b.waiting) return `<div class="pt-book">${b.about && b.about.what ? `<p class="small">${esc([].concat(b.about.what).join(" "))}</p>` : ""}<h3>${esc(b.name)} <span class="pill">${esc(b.waiting_pill)}</span></h3><p class="small">${esc(b.waiting)}</p>${b.tier ? `<p class="small muted">${esc(b.tier)}</p>` : ""}<p class="small muted">Its account, chart and holdings show here after its first tracked session.</p></div>`;
  const s = [{ name: b.name, color: COLORS[d.books.indexOf(b) % COLORS.length], pts: b.curve }];
  if (b.nq_curve && b.nq_curve.length) s.push({ name: "NQ buy and hold, same days", color: "var(--ema200)", pts: b.nq_curve });
  if (b.spy_curve.length) s.push({ name: "SPY, same days", color: "var(--muted)", dash: true, width: b.nq_curve ? 1 : 2, pts: b.spy_curve });
  const pos = b.positions == null ? `<p class="muted small">This account follows the book's tracked daily return, so its holdings are not listed share by share.</p>`
    : b.positions.length ? table("Holding at the last close", ["Symbol", "Shares", "Price", "Value", "Share of account"], b.positions.map((p) => [esc(p.symbol), num(p.shares, 1), `$${num(p.price, 2)}`, money(p.value), `${(p.weight * 100).toFixed(0)}%`]), { numeric: [1, 2, 3, 4] })
    : `<p class="muted small">All cash at the last close.</p>`;
  const tr = b.trades || [], para = (x) => (Array.isArray(x) ? x.join(" ") : x);
  const ords = tr.length ? table(`Paper trade log (${tr.length} order${tr.length === 1 ? "" : "s"}, newest first)`, ["Day", "Side", "Symbol", "Shares or weight", "Price", "Value", "Account after", "Day's change", "Why", "Result"],
      tr.map((o) => [`${esc(o.day || "not in data")}${o.planned ? " (planned)" : ""}`, esc(o.side || ""), esc(o.symbol), o.shares != null ? num(o.shares, 1) : o.weight != null ? `${(o.weight * 100).toFixed(0)}%` : "not in data",
        o.price == null ? (o.planned ? "at that close" : "not in data") : `$${num(o.price, 2)}`, o.notional == null ? "not in data" : money(o.notional), o.planned ? "after that close" : money(o.balance), o.planned ? "" : o.balance_change == null ? "not in data" : `${o.balance_change < 0 ? "−" : "+"}$${Math.abs(o.balance_change).toLocaleString("en-US", { maximumFractionDigits: 0 })} (${pcT(o.balance_change_pct)})`, esc(o.reason || ""), esc(o.status || "")]), { numeric: [3, 4, 5, 6, 7] })
    : `<p class="muted small">${esc(b.trades_note || "Trade log: not in data.")}</p>`;
  const dl = b.decisions || [], pc = (x) => `${(x * 100).toFixed(1)}%`, names = (xs, f) => xs.length ? xs.slice(0, 8).map(f).join(", ") + (xs.length > 8 ? ` and ${xs.length - 8} more` : "") : "none";
  const decs = dl.length ? table(`Decision log (${dl.length} day${dl.length === 1 ? "" : "s"}, newest first)`, ["For session", "Decided on close", "Holds", "What changed", "Logged"],
      dl.map((r) => [esc(r.for_session), esc(r.decided_on_close || "not in data"), `${r.names} name${r.names === 1 ? "" : "s"}, ${pc(r.long)} long, ${pc(-r.short)} short`,
        r.first ? `First decision on file: ${esc(names(r.added, (a) => `${a.symbol} ${pc(a.weight)}`))}` : !r.added.length && !r.dropped.length && !r.resized.length ? "No change: kept the same holdings"
          : [r.added.length ? `Added ${esc(names(r.added, (a) => `${a.symbol} ${pc(a.weight)}`))}` : "", r.dropped.length ? `Dropped ${esc(names(r.dropped, (x) => x))}` : "",
             r.resized.length ? `Resized ${esc(names(r.resized, (x) => `${x.symbol} ${pc(x.from)} to ${pc(x.to)}`))}` : ""].filter(Boolean).join(". "),
        r.logged_at ? `${esc(et(r.logged_at))}${r.late ? " (late)" : ""}` : "not in data"]))
      + `<p class="muted small">Each night the book writes down what it will hold for the session after next, before that trade. Why a single name came in (its filing or signal) is not stored: not in data. What it does, above, gives the rule.</p>`
    : `<p class="muted small">Decision log: not in data. This book has no daily holdings file; its account follows the tracked daily return.</p>`;
  const ab = b.about || {}, what = para(ab.what), sum = para(ab.summary);
  const about = `<div class="pt-about"><h4>What it does</h4><p class="small">${what ? esc(what) : "not in data"}</p>${sum ? `<p class="small muted">${esc(sum)}</p>` : ""}</div>`;
  let alp = "";
  if (b.on_alpaca) {
    const sl = b.alpaca_slice ? Object.entries(b.alpaca_slice).map(([k, v]) => `${num(v, 0)} ${esc(k)}`).join(", ") || "none" : "none yet";
    const pl = b.alpaca_plan ? table("Its part of the plan for the next close", ["Symbol", "Target shares", "Held now", "Order"], b.alpaca_plan.rows.map((r) => [esc(r.symbol), num(r.target_shares, 0), num(r.slice_shares, 0), r.order_shares ? `${r.order_shares > 0 ? "buy" : "sell"} ${num(Math.abs(r.order_shares), 0)}` : r.left_as_drift ? "drift, left alone" : "none"]), { numeric: [1, 2] }) : "";
    alp = `<h4>On Alpaca paper</h4><p class="small">Shares this book holds in the Alpaca paper account (${esc(d.alpaca.slices_are || "none yet")}): <b>${sl}</b>.</p>${pl}`;
  }
  const st = b.stopped ? `<p class="warn small">Paper trading stopped ${esc(et(b.stopped.at))} by ${esc(b.stopped.by || "admin")}: its value is frozen after the ${esc(b.stopped.last_session_in)} close. The history is kept.</p>` : "";
  const btn = isAdmin() ? `<div class="lab-actions">${b.stopped ? `<button class="btn small" type="button" data-pt-resume="${esc(b.id)}">Resume paper trading</button>` : `<button class="btn small" type="button" data-pt-stop="${esc(b.id)}">Stop paper trading</button>`}</div>` : "";
  return `<div class="pt-book"><h3>${esc(b.name)} <span class="pill">${esc(b.stopped ? "stopped" : b.where)}</span> <a class="link-caps small" href="#/paperbook/${encodeURIComponent(b.id)}">Open its full page →</a></h3>
    <p class="small muted">On paper since ${esc(b.track_from || "not in data")}, last close ${esc(b.as_of || "not in data")}, ${b.sessions} sessions. ${b.tier ? esc(b.tier) : ""}</p>${st}${btn}
    ${about}${chart(`book-${b.id}`, s, "$", `${b.name} paper account value against ${b.nq_curve ? "NQ buy and hold" : "SPY"}`)}${b.nq_curve && !b.nq_curve.length ? `<p class="muted small">NQ buy and hold over the same days: not in data yet.</p>` : ""}
    ${ords}${pos}${decs}${alp}
    ${b.flags.length ? b.flags.map((f) => `<p class="warn small">${esc(f)}</p>`).join("") : ""}</div>`;
}

// the guardrail layer (abg/research_bot/guard.py): one kill switch for every Alpaca paper sender, the limits every order
// is checked against, and the nightly reconciliation of Alpaca's positions with the books
function guardBox(a) {
  const k = a.kill || { on: false }, n = a.nightly_reconcile, lim = a.guard_limits || {};
  const btn = isAdmin() ? (k.on ? `<button class="btn small" type="button" data-pt-kill="off">Turn the kill switch off</button>`
    : `<button class="btn small" type="button" data-pt-kill="on">Stop all Alpaca paper orders</button>`) : "";
  const acc = n && n.accounts ? Object.entries(n.accounts).map(([id, x]) => `<li><b>${esc(id === "etf" ? "ETF books account" : "blend_v25a account")}</b>: ${esc(x.status)}${(x.rows || []).filter((r) => r.ok !== true).slice(0, 8).map((r) => ` <span class="small muted">${esc(r.symbol)} Alpaca ${num(r.alpaca, 0)} vs books ${num(r.books, 0)}</span>`).join(";")}</li>`).join("") : "";
  const L = (x) => (x ? `order up to ${Math.round(x.max_order * 100)}% of the account, at most ${x.max_positions} positions, gross up to ${x.max_gross}x, price within ${Math.round(x.collar * 100)}% of the latest trade, no send after a ${Math.round(-x.day_loss * 100)}% day loss` : "not in data");
  const v = a.v25a;
  const v25 = v ? `<p class="small"><b>blend_v25a's own account:</b> ${esc(v.mode)} for the close of ${esc(v.trade_close)}, ${num((v.orders || []).length, 0)} orders, ${num(v.names, 0)} names${v.weight_left_out ? `, ${(v.weight_left_out * 100).toFixed(1)}% of its weight left out (shorts Alpaca cannot borrow)` : ""}.</p>` : "";
  return `<div class="pt-guard${k.on ? " pt-guard-on" : ""}"><h3>Guardrails <span class="pill">${k.on ? "kill switch ON" : "armed"}</span></h3>
    <p class="small">${k.on ? `<b class="down">Every Alpaca paper sender is stopped</b> (${esc(k.why || "")}${k.by ? `, by ${esc(k.by)}` : ""}${k.at ? `, ${esc(et(k.at))}` : ""}). The paper accounts inside DAISY keep tracking.`
      : "Every order to an Alpaca paper account passes one check outside the strategies first, and only one sender can send at a time."}</p>${btn}
    <p class="small muted">ETF books: ${esc(L(lim.etf))}. blend_v25a: ${esc(L(lim.blend_v25a))}.</p>
    <p class="small"><b>Nightly reconciliation</b> ${n ? `(${esc(et(n.at))})` : ""}: ${acc ? `<ul class="small">${acc}</ul>` : "not run yet. It runs each night at 11:15 PM ET on the test server."}</p>${v25}</div>`;
}
function alpacaBox(a, books) {
  const nm = (id) => (books.find((b) => b.id === id) || { name: id }).name;
  const p = a.plan;
  const plan = p && p.orders ? (p.orders.length ? table(`Net orders planned for the close of ${p.trade_close}`, ["Symbol", "Side", "Shares", "About", "Order type"], p.orders.map((o) => [esc(o.symbol), esc(o.side), num(o.qty, 0), money(o.est_notional), "at the close"]), { numeric: [2, 3] })
    : `<p class="small">No order is planned for the close of ${esc(p.trade_close)}: every book already holds what its rule wants.</p>`) : "";
  const sent = a.sent.length ? table("Orders sent to Alpaca paper (newest first)", ["When", "Symbol", "Side", "Shares", "Status"], a.sent.map((r) => [esc(String(r.at || r.submitted_at || r.trade_close || "").slice(0, 16)), esc(r.symbol || ""), esc(r.side || ""), num(r.qty || r.filled_qty || 0, 0), esc(r.status || r.result || "")]), { numeric: [3] })
    : `<p class="small muted">Nothing has been sent to Alpaca yet.</p>`;
  return `<div class="pt-alpaca pt-mode-${esc(a.mode.replace(" ", "-"))}"><h3>Alpaca paper account <span class="pill">${esc(a.mode)}</span></h3><p>${esc(a.words)}</p>
    <p class="small muted">Mirrored books: ${a.books.map((id) => esc(nm(id))).join(", ")}. One Alpaca paper account holds all three, each in its own slice, scaled to a quarter of the internal account. Paper money only; DAISY never sends to a live account.</p>
    ${(p && p.flags && p.flags.length) ? p.flags.map((f) => `<p class="warn small">${esc(f)}</p>`).join("") : ""}${plan}${sent}</div>`;
}

const PSORTS = { default: "Suggested order", ret: "Since start", px: "Profit x so far", vs: "Ahead of SPY", sessions: "Most sessions" };
const PKEY = { ret: (x) => x.total_return, px: (x) => x.profit_x, vs: (x) => x.vs_spy, sessions: (x) => (x.waiting ? null : x.sessions) };
let psort = (() => { try { return localStorage.getItem("paper-sort") || "default"; } catch (e) { return "default"; } })();
const sorted = (bs) => { const k = PKEY[psort]; return k ? [...bs].sort((a, b) => { const x = k(a), y = k(b); return x == null ? 1 : y == null ? -1 : y - x; }) : bs; };
function render(d) {
  if (!d.available) return empty(d.why || "not in data yet");
  const bs = sorted(d.books);
  const b = d.books.find((x) => x.id === pick) || null;       // nothing open until a row is tapped
  const nA = d.books.filter((x) => x.on_alpaca).length, nW = d.books.filter((x) => x.waiting).length;
  const tiles = `<div class="pt-tiles"><div><span class="small muted">Alpaca paper</span><b>${esc(d.alpaca.mode)}</b></div>
    <div><span class="small muted">Books on paper</span><b>${d.books.length}</b><span class="small muted">${nA} also on Alpaca${nW ? `, ${nW} not started yet` : ""}</span></div>
    <div><span class="small muted">Best since start</span><b>${esc(d.books[0] ? [...d.books].sort((x, y) => (y.total_return ?? -9) - (x.total_return ?? -9))[0].name : "none")}</b></div>
    <div><span class="small muted">Last paper close</span><b>${esc(d.books.map((x) => x.as_of).filter(Boolean).sort().pop() || "not in data")}</b></div></div>`;
  const lv = (x) => { const m = L && L.available && (L.books || {})[x.id]; if (x.stopped) return `<span class="muted small">stopped</span>`; if (x.waiting) return `<span class="muted small">not started</span>`;
    return m && m.available && m.today_pct != null && x.equity != null ? `${money(x.equity * (1 + m.today_pct))} <span class="small">${pc(m.today_pct)}</span>${(m.why_partial || m.delayed) ? ` <span class="muted small" title="${esc([m.why_partial, m.delayed ? `${pc(m.delayed, 0)} of holdings priced from SIP bars 16 minutes delayed` : ""].filter(Boolean).join(" · "))}">ⓘ</span>` : ""}` : `<span class="muted small" title="${esc((m && m.why) || "")}">${L && L.available ? "no live price" : "not in data"}</span>`; };
  const usd = (v) => v == null ? `<span class="muted small">not in data</span>` : `${v < 0 ? "−" : "+"}${money(Math.abs(v))}`;
  const pnl = (x) => { const m = L && L.available && (L.books || {})[x.id];       // net of the tracked costs: value minus the $100,000 start
    if (x.waiting || x.pnl == null || x.equity == null) return usd(null);
    return m && m.available && m.today_pct != null && !x.stopped ? `${usd(x.pnl + x.equity * m.today_pct)} <span class="small muted">live</span>` : `${usd(x.pnl)} <span class="small muted">at close</span>`; };
  const rows = bs.map((x) => [`<button type="button" class="lab-pick${x.id === pick ? " on" : ""}" data-pt="${esc(x.id)}">${esc(x.name)}</button>`,
    x.waiting ? `<span class="pt-where pt-wait">${esc(x.waiting_pill)}</span>` : x.stopped ? `<span class="pt-where">Stopped</span>` : x.on_alpaca ? `<span class="pt-where pt-al">${esc(x.where)}</span>` : `<span class="pt-where">${esc(x.where)}</span>`,
    money(x.equity), lv(x), pnl(x), pc(x.total_return), x.profit_x == null ? `<span class="muted small">not in data</span>` : `${num(x.profit_x, 3)}x`, pc(x.spy_return), pc(x.vs_spy), String(x.sessions), String(x.n_orders)]);
  const heads = ["Book", "Where it trades", "Value at last close", "Value now (live)", "Net P&amp;L", "Since start", "Profit x so far", "SPY, same days", "Ahead of SPY", "Sessions", "Orders"];
  const body = rows.map((r, i) => `<tr class="pt-row${bs[i].id === pick ? " on" : ""}" data-pt="${esc(bs[i].id)}">${r.map((c, j) => `<td${j >= 2 ? ' class="n"' : ""}>${c}</td>`).join("")}</tr>`
    + (bs[i].id === pick ? `<tr class="pt-open"><td colspan="${heads.length}">${bookBox(d, b)}</td></tr>` : "")).join("");
  return `<p class="small">${esc(d.note)}</p>${tiles}
    <h3>Every paper account against SPY</h3>${allChart(d)}
    <label class="lab-sort small">Sort <select id="pt-sort">${Object.entries(PSORTS).map(([k, v]) => `<option value="${k}"${psort === k ? " selected" : ""}>${v}</option>`).join("")}</select></label>${psort !== "default" ? ` <span class="small muted">Books without that number go last.</span>` : ""}
    <div class="table-wrap"><table><caption>Paper accounts</caption><thead><tr>${heads.map((h) => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
    <p class="small muted">Tap a book's row to open what it does, its chart, holdings and trade log; tap again to close. "Value now" marks each account's holdings to live prices (${esc(L && L.source ? L.source : "Alpaca IEX")}${L && L.as_of ? `, ${esc(L.as_of)} ET` : ""}), refreshed every minute; the accounts themselves trade only at the close. "Net P&amp;L" is the account's value minus its $100,000 start, after the costs each book's record already takes off: live in market hours, else at the last paper close.</p>
    ${guardBox(d.alpaca)}${alpacaBox(d.alpaca, d.books)}<p class="small muted">${esc(d.label)}</p>`;
}

export function paperSection() { return `<div id="pt-box"><p class="muted small">Loading the paper accounts.</p></div>`; }
export async function loadPaper(box, quiet = false) {
  const host = $("#pt-box", box);
  if (!host) return;
  try {
    const [d, l] = await Promise.all([api("/api/research-bot/paper/desk"), api("/api/research-bot/paper/live").catch(() => null)]);
    const sig = JSON.stringify([d, l]);
    if (quiet && (sig === seen || host.querySelector("figure.ic:hover"))) return;      // nothing new, or someone is reading a chart
    D = d; L = l; seen = sig; host.innerHTML = render(D);
  } catch (e) { if (!quiet) host.innerHTML = empty(`not in data: ${e.message}`); return; }
  if (host._wired) return;
  host._wired = true;
  wireIcharts(host);
  host.addEventListener("change", (e) => { if (e.target.id !== "pt-sort") return; psort = e.target.value; try { localStorage.setItem("paper-sort", psort); } catch (x) { /* a convenience only */ } host.innerHTML = render(D); });
  host.addEventListener("click", async (e) => {
    const p = e.target.closest("[data-pt]"), s = e.target.closest("[data-pt-stop], [data-pt-resume]");
    if (p && !e.target.closest(".pt-open")) { pick = pick === p.dataset.pt ? null : p.dataset.pt; host.innerHTML = render(D); return; }
    const kb = e.target.closest("[data-pt-kill]");
    if (kb) {
      const on = kb.dataset.ptKill === "on";
      if (on && !kb.dataset.armed) { kb.dataset.armed = "1"; kb.textContent = "Press again to stop every Alpaca paper order"; setTimeout(() => { if (kb.isConnected) { delete kb.dataset.armed; kb.textContent = "Stop all Alpaca paper orders"; } }, 6000); return; }
      kb.disabled = true;
      try { await post("/api/research-bot/paper/kill", { on, why: on ? "stopped from the site" : "" }); toast(on ? "Kill switch on: no Alpaca paper order goes until it is turned off." : "Kill switch off: Alpaca paper sending can resume at the next close."); seen = ""; await loadPaper(box); }
      catch (x) { kb.disabled = false; toast(x.message); }
      return;
    }
    if (s) {
      const stop = !!s.dataset.ptStop, book = s.dataset.ptStop || s.dataset.ptResume;
      if (stop && !s.dataset.armed) { s.dataset.armed = "1"; s.textContent = "Press again to stop"; setTimeout(() => { if (s.isConnected) { delete s.dataset.armed; s.textContent = "Stop paper trading"; } }, 6000); return; }
      s.disabled = true;
      try { await post("/api/research-bot/paper/stop", { book, stop }); toast(stop ? "Paper trading stopped. Its history is kept and its value is frozen at the last close." : "Paper trading resumes from the next close."); seen = ""; await loadPaper(box); }
      catch (x) { s.disabled = false; toast(x.message); }
    }
  });
}

// one paper book on its own page (#/paperbook/<id>): a summary from its stored numbers, what was done (the research
// records that name it, as written there), then the same account, trades, holdings and decisions as the tap panel
export async function paperbook([id] = [], box) {
  let o;
  try { o = await api(`/api/research-bot/paper/page/${encodeURIComponent(id || "")}`); }
  catch (e) { return hero("Paper trading", "Book not found.", `not in data: ${e.message}`, { short: true, extra: `<a class="link-caps" href="#/lab/paper">Back to paper trading</a>` }); }
  const b = o.book, sp = o.sparkle, r = o.records, ap = o.approval;
  const spark = `<div class="pt-sparkle"><p><span class="pill">${esc(sp.chip)}</span> <b>✨ Summary</b></p><p>${esc(sp.text)}</p><p class="muted small">Made by ${esc(sp.made_by)}.</p></div>`;
  const appr = ap ? `<p class="small">Put on paper from the Lab by <b>${esc(ap.by || "not given")}</b> on ${esc(et(ap.at))}${ap.label ? ` (${esc(ap.label)})` : ""}${ap.from_live ? ", on the live site" : ""}.</p>`
    : `<p class="small muted">No Lab approval line: it is on paper through the nightly tracker's own list (a kept book, or by owner veto).</p>`;
  const st = o.stored || {};
  const facts = [["Tier", st.tier], ["Sharpe so far", st.sharpe_so_far == null ? null : `${num(st.sharpe_so_far, 2)} (± ${num(st.sharpe_std_error, 2)})`], ["Worst drop so far", st.max_drawdown == null ? null : `${(st.max_drawdown * 100).toFixed(1)}%`],
    ["Back-test Sharpe (10 years)", st.backtest_10y_sharpe == null ? null : num(st.backtest_10y_sharpe, 2)], ["Status", st.status || st.error]].filter(([, v]) => v != null && v !== "");
  const done = r.sections.length
    ? r.sections.map((x, i) => `<details class="pt-rec"${i === 0 ? " open" : ""}><summary><b>${esc(x.title)}</b></summary><div class="small pt-rec-text">${esc(x.text)}</div></details>`).join("")
      + (r.sections_total > r.sections.length ? `<p class="muted small">${r.sections_total} write-ups name this book; the first 3 and the latest are shown.</p>` : "")
    : empty("not in data: no research write-up names this book.");
  const led = r.ledger.length ? table("Trials counted for it (the ledger)", ["Batch", "Trials added", "Ledger after", "Ran", "Note"], r.ledger.map((x) => [esc(x.name), esc(x.trials_added), esc(x.trials_after), esc(String(x.ran_at || "").slice(0, 10)), esc(x.note || "")]), { numeric: [1, 2] }) : "";
  box.innerHTML = hero("Paper trading", esc(b.name), esc(st.words ? [].concat(st.words).join(" ") : "One paper book in full: what it is, what was done, and every trade."), { short: true, extra: `<a class="link-caps" href="#/lab/paper">← All paper books</a>` })
    + section("Summary", spark + appr + (facts.length ? `<dl class="pt-facts">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(String(v))}</dd>`).join("")}</dl>` : ""), { wide: true })
    + section("What was done", `<p class="small muted">Every research write-up that names this book, oldest first, as written in ${esc(r.source)}. Tap one to read it.</p>${done}${led}`, { wide: true })
    + section("The paper account", bookBox({ books: [b], alpaca: o.alpaca || {} }, b), { wide: true })
    + `<section><div class="wrap"><p class="muted small">${esc(o.label)}</p></div></section>`;
  if (!document.getElementById("pt-page-css")) {
    const css = document.createElement("style"); css.id = "pt-page-css";
    css.textContent = ".pt-sparkle{border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin-bottom:12px}.pt-rec{border-top:1px solid var(--line);padding:8px 0}.pt-rec-text{white-space:pre-wrap;margin-top:6px}.pt-facts{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px}.pt-facts dt{color:var(--muted)}";
    document.head.appendChild(css);
  }
  wireIcharts(box);
}
